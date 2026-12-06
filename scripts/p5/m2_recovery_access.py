"""One immutable /32 repair intent per typed lifecycle campaign.

The command and static delta are separate from effect admission. A successful
readback never exempts associated activity. Uncertain dispatch consumes the intent.
"""
import copy
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import time
from m12_plan import bound,need,digest
from m2_recovery_contract import enabled,lifecycle,all_campaigns,candidate_ordinal
from reliops.experiments.m12_stage import Stage
from production_preactivation import save,ref
import readiness_policy as p

VERSION='m2-doc-recovery-access-v1'


def lb_effect(plan,reader,event,key):
    """Compare named NIC members without treating API list order as a delta.

    Preserve the historical body validator, including every child link and
    static field. Only reorder the independent observation to the event's
    named-member order after proving a unique, identical name set.
    """
    import managed_lifecycle as m
    from m2_doc_update import lb_body
    rows=copy.deepcopy(reader('lb'))
    current,=[x for x in rows if x['id'].lower()==event['resourceId'].lower()]
    body=m.network(m.body(event,key))
    actual={x['name']:x for x in body.get('backendAddressPools',[])}
    need(len(actual)==len(body.get('backendAddressPools',[])), 'duplicate event backend pool')
    for pool in current.get('backendAddressPools',[]):
        need(pool['name'] in actual,'repair backend pool differs')
        order=[x['name'] for x in actual[pool['name']].get('loadBalancerBackendAddresses',[])]
        members={x['name']:x for x in pool.get('loadBalancerBackendAddresses',[])}
        need(len(order)==len(set(order)) and len(members)==len(pool.get('loadBalancerBackendAddresses',[]))
             and set(order)==set(members),'repair backend member set differs')
        if 'loadBalancerBackendAddresses' in pool:
            pool['loadBalancerBackendAddresses']=[members[name] for name in order]
    lb_body(plan,lambda name:rows if name=='lb' else reader(name),event,key)


def contract(plan):
    need(enabled(plan),'recovery access requires new authority')
    from m2_recovery_contract import task_contract
    task_contract(plan)
    r=plan['m2_recovery']['access']
    need(r['version']==VERSION and r['maximum_dispatches']==1 and r['maximum_polls']==30
         and r['proof_reserve_seconds']==600 and r['authority']==plan['task_budget']['authority']
         and Path(r['root']).is_absolute(), 'recovery access limits/binding')
    bound(r['curl'])
    need(not plan.get('m2_doc',{}).get('api_access_rebind'),'old repair route cannot be reused')
    return r


def command(plan,new_cidr):
    network=ipaddress.ip_network(new_cidr)
    need(network.version==4 and network.prefixlen==32 and network.network_address.is_global,
         'repair must select one global IPv4 host')
    return ['az','aks','update','--subscription',plan['subscription_id'],'--resource-group',p.GROUPS[0],
            '--name',p.CLUSTER,'--api-server-authorized-ip-ranges',new_cidr,'--no-wait','--output','json','--debug']


def carried_plan(plan):
    from reliops.experiments import m2_completion_policy as completion
    task = plan['task_budget']
    owner = completion.authority(task['authority'])
    history = completion.history(completion.read(task['predecessor']))
    prior = completion.read(completion.read(owner['retirement'])['plan'])
    need(owner['retirement'] == history['anchors']['retirement'] and
         all(plan[k] == prior[k] for k in ('owner','subscription_id','tenant_id','user_object_id_sha256',
                                           'resource_inventory','group_inventory','azure_context')),
         'carried repair operation scope differs')
    return prior


def operations(plan):
    contract(plan)
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        stage.policy(historical=True)
        result=[e for e in stage.events if e['event']=='m2_recovery_access_intent']
        need(len(result)<=8,'repair intent ceiling')
        for e in result:
            intent=json.loads(bound(e['intent']).read_bytes())
            need(intent['campaign']==e['campaign'] and intent['candidate']==e['candidate']
                 and intent['authority']==plan['task_budget']['authority']
                 and intent['command']==command(plan,intent['new_cidr']), 'access intent chain binding')
            readbacks=[x for x in stage.events if x['event']=='m2_recovery_access_readback' and x['intent']==e['intent']]
            need(len(readbacks)<=1,'duplicate repair readback')
            if readbacks:
                receipt=json.loads(bound(readbacks[0]['receipt']).read_bytes())
                for reference in receipt['files'].values():bound(reference)
            if bool(readbacks)!=(Path(e['intent']['path']).parent/'READBACK.json').exists():
                from m2_doc_update import ActivityAttributionError
                raise ActivityAttributionError('interrupted access readback publication; independent recovery required')
        if plan['task_budget']['version'] == 'm2-doc-completion-task-budget-v1':
            return operations(carried_plan(plan)) + result
        return result
    finally:stage.close()


def current_static(plan,expected,*,at=None):
    """Apply only verified immutable /32 deltas at the observation's time."""
    from m2_doc_access import canonical_aks
    value=copy.deepcopy(expected);chain=copy.deepcopy(expected)
    for event in operations(plan):
        intent=json.loads(bound(event['intent']).read_bytes())
        root=Path(event['intent']['path']).parent
        receipt=root/'READBACK.json'
        if not receipt.exists():
            # An issued update may not be treated as settled static state.
            if at is None or at>=intent['reserved_at']:
                from m2_doc_update import ActivityAttributionError
                raise ActivityAttributionError('unsettled access operation')
            continue
        r=json.loads(receipt.read_bytes())
        need(r['intent']==event['intent'] and r['version']==VERSION,'access readback binding')
        before=json.loads(bound(intent['before']).read_bytes());after=json.loads(bound(r['after']).read_bytes())
        need(canonical_aks(before)==chain['aks-before'],'access chain before-state differs')
        changed=copy.deepcopy(chain['aks-before'])
        need(changed['apiServerAccessProfile']['authorizedIpRanges']==[intent['old_cidr']], 'access chain range differs')
        changed['apiServerAccessProfile']['authorizedIpRanges']=[intent['new_cidr']]
        need(canonical_aks(after)==changed and after['powerState']['code']=='Running'
             and after['provisioningState']=='Succeeded','access readback unrelated static delta')
        chain['aks-before']=changed
        if at is None or at>=r['verified_at']:value['aks-before']=changed
        elif at>=intent['reserved_at']:raise ValueError('observation during unsettled access operation')
    return value


def egress(plan,campaign,label,deadline):
    """Meter both sources in the supplemental window frozen for this campaign."""
    from m2_doc_access import SOURCES
    from reliops.experiments.m2_recovery_policy import reserve_read
    from trusted_env import build
    r=contract(plan);root=Path(campaign)/label;root.mkdir(mode=0o700)
    env=build(plan,os.environ['P5_PLAN'],campaign)
    from m12_audit import completion
    from reliops.experiments import m2_completion_reads as meter
    values=[];stage=Stage(plan['m12']['stage_ledger'])
    try:
        if completion(plan):
            meter.open_parent(stage,ordinal=candidate_ordinal(plan,stage),phase='egress',root=root,
                              deadline=deadline,primary=2,intents=[])
        for i,url in enumerate(SOURCES,1):
            need(deadline-time.time()>15,'egress original deadline')
            cmd=[str(bound(r['curl'])),'-q','-4','--fail','--silent','--show-error','--max-time','10',url]
            if completion(plan):
                meter.debit(stage,str(root),cmd,kind='primary')
            else:
                reserve_read(stage,None,cmd,now=time.time(),ordinal=candidate_ordinal(plan,stage))
            save(root/f'{i}.intent.json',{'command':cmd,'reserved_at':time.time()})
            result=subprocess.run(cmd,env=env,capture_output=True,timeout=12)
            need(len(result.stdout)<=128 and len(result.stderr)<=4096,'egress response bound')
            save(root/f'{i}.json',{'command':cmd,'exit_code':result.returncode,'stdout':result.stdout.decode(),
                                 'stderr':result.stderr.decode(),'finished':time.time()})
            need(result.returncode==0,'egress source failed')
            address=ipaddress.ip_address(result.stdout.decode().strip())
            need(address.version==4 and address.is_global,'egress is not global IPv4')
            values.append(str(address)+'/32')
        need(values[0]==values[1],'egress sources disagree')
        save(root/'RESULT.json',{'cidr':values[0],'sources':list(SOURCES),'verified_at':time.time()})
        if completion(plan):
            meter.close_parent(stage,str(root),ref(root/'RESULT.json'))
        return values[0],ref(root/'RESULT.json')
    finally:stage.close()


def historical_static(plan):
    """Use the same reviewed LB projection as the complete state reader."""
    from m2_doc_update import expected_static
    expected=copy.deepcopy(plan['prospective']['expected_static'])
    if 'startup_inputs' in plan:
        from startup_inputs import static_lb
        expected['lb']=[static_lb(plan,lb) for lb in expected['lb']]
    historical=json.loads(bound(plan['recovery_effects']['historical_plan']).read_bytes())
    return expected_static(historical,expected)


def preflight(plan,campaign):
    from prospective_io import read
    campaign=Path(campaign)
    cidr,evidence=egress(plan,campaign,'recovery-egress-entry',read(campaign,'clock-anchor')['wall']+180)
    original=historical_static(plan)
    current=current_static(plan,original)
    saved=current['aks-before']['apiServerAccessProfile']['authorizedIpRanges']
    need(len(saved)==1 and ipaddress.ip_network(saved[0]).prefixlen==32,'current binding not a single /32')
    need(cidr==saved[0] or lifecycle(plan,campaign),'research egress drift requires lifecycle recovery')
    save(campaign/'RECOVERY_ACCESS_ENTRY.json',{'current_cidr':saved[0],'observed_cidr':cidr,
         'repair_required':cidr!=saved[0],'egress':evidence,'candidate':plan['candidate']})


def reserve_intent(plan,campaign,before,new_cidr,egress_ref):
    from m2_doc_access import canonical_aks
    r=contract(plan);campaign=Path(campaign)
    need(lifecycle(plan,campaign),'repair outside lifecycle campaign')
    old=before['apiServerAccessProfile']['authorizedIpRanges']
    need(len(old)==1 and ipaddress.ip_network(old[0]).version==4
         and ipaddress.ip_network(old[0]).prefixlen==32 and old[0]!=new_cidr,
         'repair is not exact single-host replacement')
    need(before['powerState']['code']=='Running' and before['provisioningState']=='Succeeded',
         'repair requires Succeeded/Running')
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        stage.policy();stage.active(plan['candidate'],'M2')
        entries=[e for e in stage.events if e['event']=='m2_recovery_access_intent']
        need(len(entries)<8 and not any(e['campaign']==str(campaign) for e in entries), 'repair intent ceiling/reuse')
        allocations=[e for e in stage.events if e['event']=='m12_campaign']
        need(allocations and allocations[-1]['campaign']==str(campaign) and allocations[-1]['kind']=='lifecycle',
             'repair does not own latest lifecycle allocation')
        need(any(e['event']=='m12_start' and e['campaign']==str(campaign) for e in stage.events)
             and not any(e['event']=='m12_running_settled' and e['campaign']==str(campaign) for e in stage.events),
             'repair campaign not running')
        root=Path(r['root'])/('operation-%02d'%(len(entries)+1));root.mkdir(mode=0o700,parents=True)
        save(root/'BEFORE.json',before)
        intent={'version':VERSION,'candidate':plan['candidate'],'authority':plan['task_budget']['authority'],
                'campaign':str(campaign),'old_cidr':old[0],'new_cidr':new_cidr,'before':ref(root/'BEFORE.json'),
                'egress':egress_ref,'command':command(plan,new_cidr),'reserved_at':time.time(),
                'plan_sha256':digest(Path(os.environ['P5_PLAN']).read_bytes()),'maximum_dispatches':1,
                'clock_anchor':ref(campaign/'clock-anchor.json'),'effect_uncertain':True}
        save(root/'INTENT.json',intent)
        stage.append('m2_recovery_access_intent',candidate=plan['candidate'],campaign=str(campaign),intent=ref(root/'INTENT.json'))
        return root,intent
    finally:stage.close()


def run(plan,campaign):
    from prospective_io import read
    from m2_doc_access import canonical_aks,native_trace
    from collect_readiness import Collector
    campaign=Path(campaign);r=contract(plan)
    entry=read(campaign,'RECOVERY_ACCESS_ENTRY')
    deadline=read(campaign,'clock-anchor')['wall']+2700
    current,egress_ref=egress(plan,campaign,'recovery-egress-before-repair',deadline)
    need(current==entry['observed_cidr'],'egress changed before dispatch')
    before=read(campaign,'aks-running')
    if not entry['repair_required']:
        need(before['apiServerAccessProfile']['authorizedIpRanges']==[current],'current access binding differs')
        return
    need(deadline-time.time()>690,'repair proof reserve unavailable')
    # All required stop predicates and lease possession are checked before PUT.
    from attribution_containment import contract as containment,inherited_leases
    containment(plan);inherited_leases(plan)
    root,intent=reserve_intent(plan,campaign,before,current,egress_ref)
    c=Collector(plan,root)
    from m12_audit import completion
    from reliops.experiments import m2_completion_reads as meter
    if completion(plan):
        stage=Stage(plan['m12']['stage_ledger'])
        try:
            meter.open_parent(stage,ordinal=candidate_ordinal(plan,stage),phase='access-readback',root=root,
                              deadline=deadline,primary=63,intents=[])
        finally:stage.close()
    original_request=c.request
    def metered(label,args,optional=False):
        from reliops.experiments.m2_recovery_policy import reserve_read
        stage=Stage(plan['m12']['stage_ledger'])
        try:
            if completion(plan):
                actual = args + ['--debug'] if args[:3]==['az','aks','show'] else args
                meter.debit(stage,str(root),actual,kind='primary')
            else:
                reserve_read(stage,None,args,now=time.time(),ordinal=candidate_ordinal(plan,stage))
        finally:stage.close()
        if args[:3]==['az','aks','show']:
            from m2_recovery_native import capture
            cmd=args+['--debug'];started=time.time()
            save(c.commands/(label+'.command.json'),cmd);save(c.commands/(label+'.start.json'),started)
            result=subprocess.run(cmd,env=c.env,capture_output=True,timeout=min(30,c.deadline-time.monotonic()))
            save(c.commands/(label+'.exit.json'),result.returncode)
            save(c.commands/(label+'.native.json'),capture(plan,result.stderr))
            save(c.commands/(label+'.stream-hashes.json'),{'stdout_sha256':digest(result.stdout),'stderr_sha256':digest(result.stderr),'finished':time.time()})
            need(result.returncode==0 and len(result.stdout)<=16*1024*1024,'native read failed')
            return json.loads(result.stdout),0
        return original_request(label,args,optional)
    c.request=metered
    pip_args=['az','network','public-ip','list','--subscription',plan['subscription_id'],'-g',p.GROUPS[1]]
    c.read('public-ip-before',pip_args)
    save(root/'DISPATCH.json',{'intent':ref(root/'INTENT.json'),'issued_or_uncertain':True,'started':time.time()})
    try:
        result=subprocess.run(intent['command'],env=c.env,capture_output=True,timeout=30)
        code,out,err=result.returncode,result.stdout,result.stderr
    except subprocess.TimeoutExpired as exc:
        code,out,err=124,exc.stdout or b'',exc.stderr or b''
    from m2_recovery_native import capture
    save(root/'RESULT.json',{'exit_code':code,'stdout_sha256':digest(out),
                           'stderr_sha256':digest(err),'raw_debug_retained':False})
    save(root/'NATIVE_RESPONSES.json',capture(plan,err))
    save(root/'NATIVE.json',native_trace(plan,err))
    need(code==0,'issued update did not return success; never redispatch')
    args=['az','aks','show','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER]
    for i in range(30):
        need(deadline-time.time()>630,'repair original proof reserve')
        c.deadline=time.monotonic()+30
        value=c.read('poll-'+str(i),args)
        c.deadline=time.monotonic()+min(30,deadline-time.time()-600)
        c.read('public-ip-during-'+str(i),pip_args)
        need(value['id'].lower()==before['id'].lower(),'repair wrong target')
        if value['provisioningState']=='Succeeded' and value['apiServerAccessProfile']['authorizedIpRanges']==[current]:break
        need(value['provisioningState'] in ('Succeeded','Updating'),'unknown update state')
        time.sleep(15)
    else:raise ValueError('repair poll ceiling')
    c.deadline=time.monotonic()+30;after=c.read('independent-after',args)
    expected=canonical_aks(before);expected['apiServerAccessProfile']['authorizedIpRanges']=[current]
    need(canonical_aks(after)==expected and after['powerState']['code']=='Running'
         and after['provisioningState']=='Succeeded','repair unrelated static change')
    c.deadline=time.monotonic()+30
    c.read('effect-lb',['az','network','lb','list','--subscription',plan['subscription_id'],'-g',p.GROUPS[1]])
    save(root/'READBACK.json',{'version':VERSION,'intent':ref(root/'INTENT.json'),
         'after':ref(root/'independent-after.json'),'verified_at':time.time(),'effects_admitted':False,
         'files':{str(f.relative_to(root)):ref(f) for f in root.rglob('*') if f.is_file()}})
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        if completion(plan):
            meter.close_parent(stage,str(root),ref(root/'READBACK.json'))
        stage.append('m2_recovery_access_readback',intent=ref(root/'INTENT.json'),receipt=ref(root/'READBACK.json'))
    finally:stage.close()


def evaluate(plan,rows,reader,now,*,allow_pending=False):
    if plan.get('seven_record_acceptance'):
        from m2_seven_effects import evaluate as accepted
        return accepted(plan,rows,reader,now,allow_pending=allow_pending)
    return evaluate_original(plan,rows,reader,now,allow_pending=allow_pending)


def evaluate_original(plan,rows,reader,now,*,allow_pending=False):
    """Every new operation gets its own proof; old dispositions never apply."""
    import managed_lifecycle as m
    from m2_doc_access import ACTION
    a=p.activity_module();accepted=set();pending=[];reports=[]
    for event in operations(plan):
        intent=json.loads(bound(event['intent']).read_bytes());root=Path(event['intent']['path']).parent
        if now<intent['reserved_at']:continue
        need((root/'NATIVE.json').exists(),'repair native request identity missing')
        native=json.loads((root/'NATIVE.json').read_bytes())
        writes=[e for e in rows.values() if (e.get('httpRequest') or {}).get('clientRequestId')==native['client_request_id']]
        correlations={e['correlationId'] for e in writes}
        if not correlations:
            need(allow_pending,'repair activity unpublished');pending.append(['repair-unpublished',event['intent']['sha256']]);continue
        need(len(correlations)==1,'repair ambiguous native correlation')
        correlation=next(iter(correlations));group={k:e for k,e in rows.items() if e.get('correlationId')==correlation}
        main=[e for e in group.values() if e['resourceId'].lower()==a.target(plan) and a.field(e,'operationName').lower()==ACTION]
        anchor=json.loads(bound(intent['clock_anchor']).read_bytes())['wall']
        need(all(anchor<=p.epoch(e['eventTimestamp'])<=anchor+2700
                 and p.epoch(e['eventTimestamp'])<=p.epoch(e['submissionTimestamp'])<=now
                 for e in group.values()),'repair effect outside original startup/publication bounds')
        need(all(e['subscriptionId']==plan['subscription_id'] and e['resourceGroupName'].lower()==p.GROUPS[0]
                 and a.field(e,'resourceType').lower()=='microsoft.containerservice/managedclusters'
                 and a.field(e,'resourceProviderName').lower()=='microsoft.containerservice'
                 and a.field(e,'category')=='Administrative'
                 and (e.get('authorization') or {}).get('action','').lower()==ACTION
                 and (e.get('authorization') or {}).get('scope','').lower()==a.target(plan)
                 and (not e.get('httpRequest') or e['httpRequest'].get('clientRequestId')==native['client_request_id'])
                 for e in main),'repair main request/resource scope differs')
        report=m.grouped(main,'PUT',provider_terminal=True,allow_pending=allow_pending)
        need(all(a.principal(e)[3]=='user' and p.sha((a.principal(e)[0] or '').encode())==plan['user_object_id_sha256']
                 and a.principal(e)[1]==plan['tenant_id'] for e in main),'repair main operator differs')
        need(any((e.get('httpRequest') or {}).get('clientRequestId')==native['client_request_id'] for e in main),
             'repair main native identity differs')
        if not report['complete']:pending.append(['repair-terminal-publication',event['intent']['sha256']])
        main_ids={e['eventDataId'] for e in main};unresolved=[];pairs={}
        parent_ids={e['operationId'] for e in main}
        from m2_recovery_policy_capture import selected,proof
        from m2_recovery_effects import delayed_policies
        policy_records=selected(group);policy_ids=set()
        if policy_records:
            for policy_event in policy_records.values():
                oid,tenant,app,kind=a.principal(policy_event)
                props=policy_event.get('properties') or {};auth=policy_event.get('authorization') or {}
                need(kind=='user' and tenant==plan['tenant_id'] and p.sha((oid or '').encode())==plan['user_object_id_sha256']
                     and policy_event['subscriptionId']==plan['subscription_id']
                     and policy_event['resourceId'].lower()==a.target(plan)
                     and auth.get('scope','').lower()==a.target(plan)
                     and auth.get('action','').lower()==ACTION and a.field(policy_event,'status')=='Succeeded'
                     and not policy_event.get('httpRequest') and props.get('isComplianceCheck')=='False',
                     'repair Policy foreign actor/resource or nonterminal effect')
            try:policy_ids=delayed_policies(plan,policy_records,proof(plan,event['intent'],now))
            except ValueError:
                if allow_pending:
                    pending.append(['repair-policy-proof',event['intent']['sha256']])
                    policy_ids=set(policy_records)  # pending only, never admission
                else:
                    unresolved.extend({'event_sha256':digest(x),'reason':'Policy independent terminal proof missing'}
                                      for x in policy_records.values())
        # Full retained-state equality is mandatory independently of activity.
        need((root/'READBACK.json').exists(),'repair independent static readback missing')
        for eid,e in group.items():
            if eid in main_ids or eid in policy_ids:continue
            op=a.field(e,'operationName').lower();props=e.get('properties') or {}
            oid,tenant,app,kind=a.principal(e)
            user=kind=='user' and p.sha((oid or '').encode())==plan['user_object_id_sha256']
            service=kind=='app' and {'oid':oid,'tid':tenant,'appid':app}==plan['prospective']['service_actor']
            need(tenant==plan['tenant_id'] and e['subscriptionId']==plan['subscription_id'] and (user or service),
                 'repair effect foreign actor')
            auth=e.get('authorization') or {};rid=e['resourceId'].lower()
            need(auth.get('scope','').lower()==rid and a.field(e,'status') in ('Started','Accepted','Running','Succeeded'),
                 'repair effect scope/status')
            # Association alone is insufficient, even for familiar operation types.
            linked=(props.get('parentRequestId')==native['client_request_id'] or
                    props.get('parentOperationId') in parent_ids)
            if op=='microsoft.containerservice/managedclusters/read':
                from m2_recovery_native import read_proved
                captures=[json.loads(path.read_bytes()) for path in [root/'NATIVE_RESPONSES.json',*root.glob('readiness-commands/*.native.json')]]
                if not (user and read_proved(plan,e,captures)):
                    unresolved.append({'event_sha256':digest(e),'reason':'native read response/parent proof missing'})
            elif op==m.PIP_DELETE:
                transient=plan['group_inventory']['node-rg']['id'].lower()+'/providers/microsoft.network/publicipaddresses/'+plan['managed_lifecycle']['transient_public_ip_name']
                need(rid==transient and a.field(e,'resourceType').lower()=='microsoft.network/publicipaddresses',
                     'repair deletion outside exact transient resource')
                before=[]
                for path in root.glob('public-ip-*.json'):
                    if path.name.endswith(('.command.json','.exit.json','.start.json')):continue
                    started=root/'readiness-commands'/(path.stem+'.start.json')
                    if json.loads(started.read_bytes())>=p.epoch(e['eventTimestamp']):continue
                    before.extend(x for x in json.loads(path.read_bytes()) if x.get('id','').lower()==rid
                                  and x.get('provisioningState')=='Succeeded' and not x.get('ipConfiguration'))
                if not (service and linked and before):
                    unresolved.append({'event_sha256':digest(e),'reason':'pre-delete configuration/parent proof missing'})
                else:
                    need(e['resourceId'].lower() not in {x['id'].lower() for x in reader('public-ip')}
                         and all((x.get('publicIPAddress') or {}).get('id','').lower()!=e['resourceId'].lower()
                                 for lb in reader('lb') for x in lb['frontendIPConfigurations']), 'protected deletion')
            elif op==a.LB_WRITE:
                need(service,'repair LB actor differs')
                effect_reader=lambda name:json.loads((root/'effect-lb.json').read_bytes()) if name=='lb' else reader(name)
                lb_effect(plan,effect_reader,e,'requestbody' if a.field(e,'status')=='Started' else 'responseBody')
            elif op==m.GROUP+'/write':
                group_expected=plan['group_inventory']['node-rg']
                need(service and rid==group_expected['id'].lower(),'repair foreign group effect')
                body=m.body(e,'requestbody' if a.field(e,'status')=='Started' else 'responseBody')
                need(body.get('location')==group_expected['location'] and body.get('tags')==group_expected['tags']
                     and body.get('managedBy','').lower()==a.target(plan)
                     and set(body)<= {'id','name','type','location','managedBy','tags','properties'}
                     and set(body.get('properties',{}))<= {'provisioningState'},'repair group static delta')
            elif op==m.VALIDATE:
                import re
                need(service and re.fullmatch(re.escape(plan['group_inventory']['node-rg']['id'].lower())+
                     r'/providers/microsoft.resources/deployments/[a-z0-9_.()-]+',rid), 'repair foreign deployment validation')
                m.request(e,'POST','/validate')
            elif a.field(e,'category')=='Policy':
                policies=props.get('policies',[])
                if isinstance(policies,str):policies=json.loads(policies)
                exact_trigger=e['operationId'] in parent_ids
                if not (user and rid==a.target(plan) and exact_trigger and op==m.AUDIT
                        and a.field(e,'status')=='Succeeded' and props.get('isComplianceCheck')=='False'
                        and policies and all(x.get('policyDefinitionEffect') in ('Audit','audit') for x in policies)):
                    unresolved.append({'event_sha256':digest(e),'reason':'Policy terminal/trigger/effect proof missing'})
            else:
                # A different future effect requires its actual captured proof and
                # an independently qualified predicate, never a broad exemption.
                unresolved.append({'event_sha256':digest(e),'reason':'effect predicate/proof not established','operation':op})
            if service:pairs.setdefault((rid,op),[]).append(e)
        for (rid,op),grouped in pairs.items():
            method='DELETE' if op==m.PIP_DELETE else 'POST' if op==m.VALIDATE else 'PUT'
            joined=m.grouped(grouped,method,'/validate' if op==m.VALIDATE else '',allow_pending=allow_pending)
            if not joined['complete']:pending.append(['repair-child-terminal',rid,op])
        reports.append({'intent':event['intent'],'records':{k:digest(e) for k,e in group.items()},'unresolved':unresolved})
        if unresolved:
            from m2_doc_update import ActivityAttributionError
            raise ActivityAttributionError('new repair effects require independent proof: '+','.join(x['event_sha256'] for x in unresolved))
        accepted.update(group)
    return accepted,pending,{'version':VERSION,'operations':reports,'pending':pending,'old_acceptance_extended':False}


if __name__=='__main__':
    import sys
    plan=json.loads(Path(sys.argv[1]).read_bytes())
    if enabled(plan):(preflight if sys.argv[3:] == ['--preflight'] else run)(plan,Path(sys.argv[2]))
