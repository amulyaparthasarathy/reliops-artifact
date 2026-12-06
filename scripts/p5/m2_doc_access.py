"""Prospective single-host API access repair, outside the evaluated actor.

One exact /32 replaces one obsolete /32. No additive ranges, credential changes,
node changes or retries. Unknown static changes and Azure effects still fail.
"""
import copy
import ast
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import re
import time
from m12_plan import bound, need, digest

VERSION='m2-doc-api-access-rebind-v1'
ACTION='microsoft.containerservice/managedclusters/write'
SOURCES=('https://api.ipify.org','https://checkip.amazonaws.com')


def contract(plan):
    rule=plan.get('m2_doc',{}).get('api_access_rebind')
    if rule is None:return None
    from m2_doc_contract import task_contract
    task_contract(plan)
    successor=json.loads(bound(plan['m2_doc']['engineering_successor']).read_bytes())
    need(successor['version']=='m2-doc-api-access-successor-v1' and plan['task_activation']==4
         and successor['egress_evidence']==rule['egress_evidence'],'API access exact failed predecessor')
    need(rule['version']==VERSION and rule['authority']==plan['task_budget']['authority']
         and rule['maximum_dispatches']==1 and rule['maximum_polls']==30
         and rule['proof_reserve_seconds']==600,'API access repair authority/limits')
    old=ipaddress.ip_network(rule['old_cidr']);new=ipaddress.ip_network(rule['new_cidr'])
    need(old.version==new.version==4 and old.prefixlen==new.prefixlen==32
         and old!=new and new.network_address.is_global,'API access must replace one global host')
    need(plan['prospective']['expected_static']['aks-before']['apiServerAccessProfile']['authorizedIpRanges']==[rule['old_cidr']],
         'API access original range differs')
    checks=[json.loads(bound(r).read_bytes()) for r in rule['egress_evidence']]
    bound(rule['curl'])
    need(len(checks)==2 and all(c['exit_code']==0 and c['stdout'].strip()==str(new.network_address)
         for c in checks) and checks[0]['within_saved_allowlist'] is False and checks[1]['matches_first_source'] is True,
         'API access defect/current host not verified')
    return rule


def command(plan):
    import readiness_policy as p
    r=contract(plan)
    return ['az','aks','update','--subscription',plan['subscription_id'],'--resource-group',p.GROUPS[0],
            '--name',p.CLUSTER,'--api-server-authorized-ip-ranges',r['new_cidr'],'--no-wait','--output','json','--debug']


def native_trace(plan,raw):
    """Retain only PUT URL/method/client UUID; discard all other debug text."""
    from urllib.parse import urlsplit
    from recovery_stop import target
    blocks=[];current=None
    for line in raw.decode('utf-8',errors='replace').splitlines():
        if 'Request URL: ' in line:
            if current is not None:blocks.append(current)
            current={'url':ast.literal_eval(line.split('Request URL: ',1)[1])}
        elif current is not None and 'Request method: ' in line:
            current['method']=ast.literal_eval(line.split('Request method: ',1)[1])
        elif current is not None:
            match=re.search(r"'x-ms-client-request-id': '([0-9a-fA-F-]{36})'",line)
            if match:current['client_request_id']=match.group(1).lower()
    if current is not None:blocks.append(current)
    puts=[]
    for block in blocks:
        if block.get('method')!='PUT':continue
        u=urlsplit(block['url'])
        need(u.scheme=='https' and u.netloc in ('management.azure.com','withheld-location.invalid.management.azure.com')
             and u.path.lower()==target(plan).lower() and not u.fragment and not u.username,
             'API access unexpected PUT target')
        need(re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',block.get('client_request_id','')),
             'API access native client request ID missing')
        puts.append(block)
    need(len(puts)==1,'API access native PUT count differs')
    return puts[0]


def dispatch(plan,collector):
    """Use the pinned CLI; never persist or print unfiltered debug output."""
    from collect_readiness import save
    cmd=command(plan);root=collector.commands
    save(root/'update.command.json',cmd);save(root/'update.start.json',time.time())
    started=time.monotonic();code=124;out=b'';err=b''
    try:
        result=subprocess.run(cmd,env=collector.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
        code,out,err=result.returncode,result.stdout,result.stderr
    except subprocess.TimeoutExpired as exc:out,err=exc.stdout or b'',exc.stderr or b''
    save(root/'update.exit.json',code)
    save(root/'update.stream-hashes.json',{'stdout_sha256':digest(out),'stderr_sha256':digest(err),
         'elapsed_seconds':time.monotonic()-started,'unfiltered_streams_saved':False})
    need(len(out)<=16*1024*1024 and len(err)<=16*1024*1024,'API access native stream bound')
    # Even an uncertain return must have one exact native identity before it can
    # explain a write in admission. Failure here still leaves the stop path active.
    save(root/'update.native-request.json',native_trace(plan,err))


def location(plan):return Path(plan['campaign_paths'][0])/'api-access-rebind'


def canonical_aks(value):
    from prospective import canonical
    value=copy.deepcopy(value);value.pop('powerState',None)
    for pool in value['agentPoolProfiles']:pool.pop('powerState',None)
    return canonical(value)


def expected_aks(plan,new=False):
    r=contract(plan);expected=copy.deepcopy(plan['prospective']['expected_static']['aks-before'])
    if new:expected['apiServerAccessProfile']['authorizedIpRanges']=[r['new_cidr']]
    return expected


def read_evidence(plan):
    r=contract(plan)
    if r is None:return None
    root=location(plan);path=root/'intent.json'
    if not path.exists():return None
    from prospective_io import read,checked
    i=read(root,'intent');campaign=root.parent
    need(i['version']==VERSION and i['candidate']==plan['candidate'] and i['owner']==plan['owner']
         and i['command']==command(plan) and i['maximum_dispatches']==1
         and i['clock_anchor_sha256']==digest((campaign/'clock-anchor.json').read_bytes())
         and i['baseline_sha256']==digest(checked(campaign,'prospective-baseline.json'))
         and i['before_sha256']==digest((campaign/'aks-running.json').read_bytes())
         and canonical_aks(read(campaign,'aks-running'))==expected_aks(plan),'API access intent binding')
    commands=root/'readiness-commands';cp=commands/'update.command.json'
    need(not cp.exists() or json.loads(cp.read_bytes())==command(plan),'API access command changed')
    need(len(list(commands.glob('update*.command.json')))<=1,'API access duplicate dispatch')
    native=None
    if (commands/'update.native-request.json').exists():
        native=read(commands,'update.native-request')
        from urllib.parse import urlsplit
        from recovery_stop import target
        u=urlsplit(native['url'])
        need(native['method']=='PUT' and re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',native['client_request_id']),
             'API access recorded native identity')
        need(u.scheme=='https' and u.netloc in ('management.azure.com','withheld-location.invalid.management.azure.com')
             and u.path.lower()==target(plan).lower() and not u.fragment and not u.username,
             'API access recorded native target')
    complete=root/'complete.json';result=checked(root,'complete.json') if complete.exists() else None
    if result:
        after=read(root,'independent-after')
        need(result['version']==VERSION and result['candidate']==plan['candidate']
             and result['intent_sha256']==digest(i) and result['new_cidr']==r['new_cidr']
             and canonical_aks(after)==expected_aks(plan,True)
             and after['powerState']['code']=='Running' and after['provisioningState']=='Succeeded'
             and result['completed_clock']<result['startup_deadline_clock']-r['proof_reserve_seconds'],
             'API access independent readback')
    return {'intent':i,'complete':result,'native_request':native,'root':str(root)}


def expected_static(plan,observed,expected):
    """Both before/after snapshots remain reconstructible; no other delta allowed."""
    r=contract(plan)
    if r is None:return expected
    ranges=observed['aks-before']['apiServerAccessProfile']['authorizedIpRanges']
    if ranges==[r['old_cidr']]:return expected
    need(ranges==[r['new_cidr']],'API access unexpected range')
    evidence=read_evidence(plan)
    need(evidence is not None and (location(plan)/'readiness-commands/update.command.json').exists(),
         'API access changed without own exact dispatch')
    result=copy.deepcopy(expected)
    result['aks-before']['apiServerAccessProfile']['authorizedIpRanges']=[r['new_cidr']]
    return result


def closeout_states(plan):
    evidence=read_evidence(plan)
    return ('Starting','Updating') if evidence is not None and (location(plan)/'readiness-commands/update.command.json').exists() else ('Starting',)


def evaluate(plan,rows,now):
    """Join the exact native command to one operator and bounded service window."""
    r=contract(plan)
    if r is None:return set(),[],None
    e=read_evidence(plan)
    if e is None or now<e['intent']['recorded_local']:return set(),[],None
    import readiness_policy as p
    from prospective_io import checked
    from managed_lifecycle import grouped
    v=p.activity_module();baseline=checked(location(plan).parent,'prospective-baseline.json')['activity']['event_hashes']
    current=[x for eid,x in rows.items() if eid not in baseline and v.field(x,'operationName').lower()==ACTION]
    for x in current:
        oid,tid,_,kind=v.principal(x);auth=x.get('authorization') or {}
        need(x['resourceId'].lower()==v.target(plan) and x['subscriptionId']==plan['subscription_id']
             and x['resourceGroupName'].lower()==p.GROUPS[0] and v.field(x,'resourceType').lower()=='microsoft.containerservice/managedclusters'
             and v.field(x,'resourceProviderName').lower()=='microsoft.containerservice'
             and v.field(x,'category')=='Administrative' and kind=='user' and tid==plan['tenant_id']
             and p.sha((oid or '').encode())==plan['user_object_id_sha256']
             and auth.get('action','').lower()==ACTION and auth.get('scope','').lower()==v.target(plan),
             'API access foreign operation/actor/scope')
    need(len({x['correlationId'] for x in current})<=1,'API access multiple update operations')
    pending=[];report=None
    if current:
        need(e.get('native_request') is not None and all(
             not x.get('httpRequest') or x['httpRequest'].get('clientRequestId','').lower()==e['native_request']['client_request_id']
             for x in current),'API access native client request join differs')
        report=grouped(current,'PUT',provider_terminal=True,allow_pending=True)
        starts=[p.epoch(x['eventTimestamp']) for eid,x in rows.items() if eid not in baseline
                and x['resourceId'].lower()==v.target(plan) and v.field(x,'operationName').lower()==v.START
                and v.field(x,'status')=='Started']
        stops=[p.epoch(x['eventTimestamp']) for eid,x in rows.items() if eid not in baseline
               and x['resourceId'].lower()==v.target(plan) and v.field(x,'operationName').lower()==v.STOP
               and v.field(x,'status')=='Started']
        from publication_policy import seconds
        need(starts and all(0<=p.epoch(x['eventTimestamp'])-min(starts)<=seconds(plan) for x in current)
             and (not stops or all(p.epoch(x['eventTimestamp'])<min(stops) for x in current)),
             'API access update outside first startup service window')
    if not report or not report['complete']:pending.append(['api-access-terminal-publication-pending'])
    if e['complete'] is None:pending.append(['api-access-independent-readback-missing'])
    return {x['eventDataId'] for x in current},pending,{'version':VERSION,'maximum_dispatches':1,
        'native_request_join':'client_request_id','association':'exact-command-native-ID-and-bounded-service-window',
        'event_count':len(current),'complete':not pending,'receipt_sha256':digest(e),'native_operation':report}


def current_egress(plan,root,deadline):
    from collect_readiness import save
    from stop_v2 import clock
    r=contract(plan);root=Path(root);root.mkdir(mode=0o700)
    values=[]
    for index,url in enumerate(SOURCES,1):
        need(deadline-clock(root.parent)>15,'API egress check original deadline')
        cmd=[str(bound(r['curl'])),'-4','--fail','--silent','--show-error','--max-time','10',url]
        result=subprocess.run(cmd,capture_output=True,timeout=12)
        need(len(result.stdout)<=128 and len(result.stderr)<=4096,'API egress response bound')
        save(root/f'check-{index}.json',{'command':cmd,'exit_code':result.returncode,
             'stdout':result.stdout.decode(),'stderr':result.stderr.decode(),'recorded_local':time.time()})
        need(result.returncode==0,'API egress verification unavailable')
        address=ipaddress.ip_address(result.stdout.decode().strip());values.append(str(address)+'/32')
    need(values==[r['new_cidr']]*2,'API egress changed again; no mutation')


def run(plan,campaign):
    r=contract(plan)
    if r is None:return
    campaign=Path(campaign)
    from publication_policy import seconds
    from prospective_io import read,checked,seal
    from stop_v2 import clock
    from collect_readiness import Collector,save
    deadline=read(campaign,'clock-anchor')['wall']+seconds(plan)
    current_egress(plan,campaign/'api-egress-before-access',deadline)
    if campaign!=location(plan).parent:
        need(read_evidence(plan)['complete'] is not None,'API access first campaign proof absent')
        need(canonical_aks(read(campaign,'aks-running'))==expected_aks(plan,True),'API access no longer matches verified repair')
        return
    root=location(plan);root.mkdir(mode=0o700)
    before=read(campaign,'aks-running')
    need(before['powerState']['code']=='Running' and before['provisioningState']=='Succeeded'
         and canonical_aks(before)==expected_aks(plan),'API access original running configuration')
    need(deadline-clock(campaign)>r['proof_reserve_seconds']+90,'API access startup reserve')
    save(root/'intent.json',{'version':VERSION,'candidate':plan['candidate'],'owner':plan['owner'],
         'command':command(plan),'maximum_dispatches':1,'recorded_local':time.time(),
         'clock_anchor_sha256':digest((campaign/'clock-anchor.json').read_bytes()),
         'baseline_sha256':digest(checked(campaign,'prospective-baseline.json')),
         'before_sha256':digest((campaign/'aks-running.json').read_bytes())})
    c=Collector(plan,root);c.deadline=time.monotonic()+30
    dispatch(plan,c)  # any uncertain acceptance is never retried
    save(root/'dispatch-result.json',{'native_exit':read(root/'readiness-commands','update.exit'),
         'effect_uncertain':True,'redispatch_allowed':False})
    import readiness_policy as p
    args=['az','aks','show','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER]
    for index in range(r['maximum_polls']):
        remaining=deadline-clock(campaign)-r['proof_reserve_seconds'];need(remaining>30,'API access proof reserve')
        c.deadline=time.monotonic()+min(30,remaining);value=c.read('poll-'+str(index),args)
        need(value['id'].lower()==before['id'].lower(),'API access wrong cluster')
        if value['provisioningState']=='Succeeded' and value['apiServerAccessProfile']['authorizedIpRanges']==[r['new_cidr']]:break
        need(value['provisioningState'] in ('Succeeded','Updating'),'API access unknown transition')
        need(deadline-clock(campaign)>r['proof_reserve_seconds']+45,'API access no extended wait');time.sleep(15)
    else:raise ValueError('API access bounded polls exhausted')
    c.deadline=time.monotonic()+min(30,deadline-clock(campaign)-r['proof_reserve_seconds'])
    after=c.read('independent-after',args)
    need(canonical_aks(after)==expected_aks(plan,True) and after['powerState']['code']=='Running'
         and after['provisioningState']=='Succeeded','API access changed other static configuration')
    seal(root,'complete.json',{'version':VERSION,'candidate':plan['candidate'],'new_cidr':r['new_cidr'],
         'intent_sha256':digest(read(root,'intent')),'completed_clock':clock(campaign),'startup_deadline_clock':deadline})
    need(read_evidence(plan)['complete'] is not None,'API access readback replay')


def preflight(plan,campaign):
    if contract(plan) is None:return
    from prospective_io import read
    from publication_policy import seconds
    campaign=Path(campaign)
    current_egress(plan,campaign/'api-egress-before-entry',read(campaign,'clock-anchor')['wall']+seconds(plan))


if __name__=='__main__':
    import sys
    (preflight if sys.argv[3:]==['--preflight'] else run)(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]))
