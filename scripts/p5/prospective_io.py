"""Trusted P5 prospective collection and receipts. Importing performs no I/O.

Only the approved v6 runtime may invoke these paths. Evaluated roles never load
this module. All requests use Collector's explicit context and command deadline.
"""
import json
import pathlib
import time
from urllib.parse import urlsplit,parse_qs
import readiness_policy as p
import prospective as v
from collect_readiness import Collector,save


def read(root,name):return json.loads((root/(name+'.json')).read_text())


def seal(root,name,value):
    files={str(x.relative_to(root)):p.sha(x.read_bytes()) for x in root.rglob('*') if x.is_file() and not x.is_symlink()}
    save(root/name,value|{'files':files})


def checked(root,name):
    value=json.loads((root/name).read_text())
    for rel,h in value['files'].items():
        path=root/rel
        p.need(not pathlib.Path(rel).is_absolute() and '..' not in pathlib.Path(rel).parts and not path.is_symlink() and p.sha(path.read_bytes())==h,'changed prospective evidence')
    return value


def normalize_arm_resource(item,label):
    """Unwrap only consumed ARM resource/IP-configuration envelopes.

    Extension resources retain outer type and properties.type independently.
    Unknown nested state is preserved, not overwritten or discarded.
    """
    def envelope(value):
        p.need(isinstance(value,dict),'ARM resource shape')
        props=value.get('properties',{})
        p.need(isinstance(props,dict),'ARM properties shape')
        base={k:v for k,v in value.items() if k!='properties'}
        p.need(not set(props)&set(base),'ambiguous ARM properties')
        return base|props
    result=envelope(item)
    if label=='nics':
        configs=result.get('ipConfigurations',[])
        p.need(isinstance(configs,list),'ARM IP configurations shape')
        result=result|{'ipConfigurations':[envelope(x) for x in configs]}
    else:p.need(label=='children','unknown ARM resource normalization')
    return result


def list_children(c,label,resource,suffix,api):
    first='https://management.azure.com'+resource+'/'+suffix+'?api-version='+api
    url=first;rows=[];seen=set();pages=[]
    for index in range(2):
        p.need(url not in seen,'child list pagination cycle');seen.add(url)
        body=c.read(label+'-page-'+str(index),['az','rest','--method','get','--url',url])
        p.need(isinstance(body['value'],list) and len(body['value'])<=1000,'child list shape')
        pages.append(body)
        for item in body['value']:rows.append(normalize_arm_resource(item,label))
        url=body.get('nextLink')
        if not url:break
        a,b=urlsplit(url),urlsplit(first);q=parse_qs(a.query)
        p.need(a.scheme=='https' and a.netloc==b.netloc and a.path==b.path and not a.fragment and
               q.get('api-version')==[api] and set(q)<= {'api-version','$skiptoken','$skipToken'} and len(q)==2,'child list nextLink escaped')
    else:raise ValueError('child list page ceiling')
    save(c.root/(label+'.json'),rows)


def extras(c):
    v.contract(c.plan)
    rows=c.plan['resource_inventory']['node-resources']
    vm,=[x['id'] for x in rows if x['type'].lower()=='microsoft.compute/virtualmachinescalesets']
    list_children(c,'children',vm,'virtualMachines','2025-04-01')
    list_children(c,'nics',vm,'networkInterfaces','2018-10-01')
    nsgs=sorted(x['id'] for values in c.plan['resource_inventory'].values() for x in values if x['type'].lower()=='microsoft.network/networksecuritygroups')
    p.need(len(nsgs)==2,'NSG scope')
    for i,rid in enumerate(nsgs):c.read('nsg-'+str(i),['az','network','nsg','show','--ids',rid])


def intent(plan,root,action):
    p.need(action in ('start','stop'),'lifecycle action')
    value={'version':'p5-owner-intent-v1','action':action,'candidate':plan['candidate'],'owner':plan['owner'],
           'cluster_id':p.activity_module().target(plan),'observed_local':time.time()}
    save(root/(action+'-intent.json'),value)
    return value


def transition(plan,root,action,state_verified=True):
    i=read(root,action+'-intent')
    p.need(i['candidate']==plan['candidate'] and i['owner']==plan['owner'],'intent binding')
    return {'intent':i,'state_verified':state_verified}


def credential_evidence(plan,campaign):
    if plan['version']!='p5-execution-plan-v7':return None
    from startup_accounting import evidence
    return evidence(plan,campaign)


def collect_phase(plan,root,campaign,phase,seconds=120):
    """One bounded management collection. No retries or lifecycle dispatch."""
    from collect_readiness import collect_common
    root.mkdir(mode=0o700)
    c=Collector(plan,root);c.deadline=time.monotonic()+min(170,seconds)
    from m12_audit import completion
    if completion(plan):
        from m2_completion_capture import prepare
        prepare(plan, root, 'campaign', time.time() + max(0,c.deadline-time.monotonic()))
    collect_common(c,plan['activity_anchor_epoch'])
    if completion(plan):
        from m2_completion_capture import finish
        finish(plan,root,lambda n:read(root,n))
    elif plan.get('task_budget',{}).get('version')=='m2-doc-recovery-task-budget-v1':
        from m2_recovery_policy_capture import collect as collect_policy
        collect_policy(plan,campaign,root,lambda n:read(root,n),time.time()+max(0,c.deadline-time.monotonic()))
    now=time.time();save(root/'evaluation-time.json',{'epoch':now,'version':'p5-evaluation-time-v1'})
    power='Stopped' if phase=='terminal' else read(root,'aks-before')['powerState']['code'] if phase=='ownership' else 'Running'
    if phase=='ownership' and power=='Stopped':p.need((campaign/'stop-intent.json').exists(),'unowned stopped transition')
    state=v.current_state(plan,lambda n:read(root,n),power)
    baseline=checked(campaign,'prospective-baseline.json')
    p.need(baseline['candidate']==plan['candidate'],'baseline candidate mismatch')
    prior=baseline['activity']['event_hashes'];transitions=[]
    startup=campaign/'prospective-startup'
    if phase!='startup' and (startup/'phase.json').exists():
        start=checked(startup,'phase.json');prior=start['activity']['event_hashes']
        p.need(power=='Stopped' or (start['state']['children']==state['children'] and start['state']['network_sha256']==state['network_sha256']),'changed current membership/network')
    else:transitions.append(transition(plan,campaign,'start'))
    if phase=='terminal':transitions.append(transition(plan,campaign,'stop'))
    try:
        result=v.activity(plan,lambda n:read(root,n),now,transitions=transitions,prior=prior,allow_pending=phase in ('ownership','terminal'),credential=credential_evidence(plan,campaign),credential_required=plan['version']=='p5-execution-plan-v7' and phase=='startup')
    except ValueError as exc:
        if 'attribution_containment' not in plan:raise
        from m2_doc_update import ActivityAttributionError
        raise ActivityAttributionError(str(exc)) from exc
    if 'startup_publication' in plan:
        from publication_wait import observed_hashes
        p.need(all(result['event_hashes'].get(k)==h for k,h in observed_hashes(campaign).items()),
               'closeout lost/changed startup publication evidence')
    seal(root,'phase.json',{'candidate':plan['candidate'],'phase':phase,'state':state,'activity':result,'evaluated':now})
    return result


def verified_batch_state(plan):
    from campaign_audit import for_plan
    initial,advance=for_plan(plan)
    state=initial(plan['candidate'],plan['owner'],True);previous='0'*64
    for index,path in enumerate(sorted(pathlib.Path(plan['batch_root']).glob('event-*.json')),1):
        event=json.loads(path.read_text());body={k:val for k,val in event.items() if k!='sha256'}
        p.need(event['sequence']==index and event['previous']==previous and p.digest(body)==event['sha256'],'batch integrity')
        state=advance(state,event['action'],clock=event['clock'],**event['data'])
        p.need(state==event['state'],'batch replay differs');previous=event['sha256']
    p.need(not state['closed'] and not state['pending_reset'],'closed batch/active reset')
    return state


def previous_audit(plan, *, verified_handoff=None):
    """Read-only replay of this new batch. Never opens a writable ledger."""
    state = verified_batch_state(plan)
    initial_handoff=None
    if 'managed_lifecycle' in plan:
        from managed_lifecycle import handoff
        reference,result=verified_handoff.use(plan) if verified_handoff is not None else handoff(plan);initial_handoff=(reference,result['activity']['event_hashes'])
    if plan.get('task_budget',{}).get('version') in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_entry import prior_lifecycle
        reference,hashes,_=prior_lifecycle(plan)
        initial_handoff=(reference,hashes)
    return finalized_activity(plan, state, initial_handoff)


def finalized_activity(plan, state, initial_handoff):
    if not state['campaigns']:return initial_handoff
    last=state['campaigns'][-1];p.need(last['audit_status']=='finalized','audit incomplete')
    prior=initial_handoff[1] if initial_handoff else None
    for campaign_state in state['campaigns']:
        paths=[pathlib.Path(n) for n in campaign_state['shutdown_evidence'] if n.endswith('/shutdown-prospective.json')]
        p.need(len(paths)==1,'ambiguous prior campaign root')
        prior=regrade_campaign(plan,paths[0].parent,campaign_state,prior=prior)['event_hashes']
    proof=last['audit_evidence']
    for name,h in proof.items():p.need(p.sha(pathlib.Path(name).read_bytes())==h,'changed finalized audit')
    audit=[pathlib.Path(n) for n in proof if n.endswith('/audit.json')]
    if audit:
        p.need(len(audit)==1,'ambiguous audit receipt');root=audit[0].parent;r=checked(root,'audit.json')
    else:
        paths=[pathlib.Path(n) for n in proof if n.endswith('/shutdown-prospective.json')]
        p.need(len(paths)==1,'missing prospective shutdown')
        from prospective_stop import verify_power
        verify_power(paths[0].parent);root=paths[0].parent/'prospective-terminal';r=checked(root,'phase.json')
    p.need(r['candidate']==plan['candidate'] and r['activity']['audit_complete'],'audit not finalized')
    return read(root,'activity'),r['activity']['event_hashes']


def regrade_campaign(plan,campaign,state,prior=None):
    """Independent pure recomputation. No trust in a recorded audit boolean."""
    from m12_audit import enabled,entry_capacity
    if enabled(plan):
        capacity=entry_capacity(plan,lambda name:read(campaign,name))
        p.need(read(campaign,'gate-a')['audit_capacity']==capacity==read(campaign,'audit-capacity-before-start'),
               'fresh startup audit capacity substituted')
    if prior is None and 'managed_lifecycle' in plan:
        from managed_lifecycle import handoff
        prior=handoff(plan)[1]['activity']['event_hashes']
    if 'startup_publication' in plan:
        from publication_wait import verify
        verify(plan,campaign)
        ready=campaign/'startup-publication/ready.json'
        p.need(state.get('publication_status')=='ready' and state.get('publication_evidence')=={str(ready):p.sha(ready.read_bytes())},
               'batch startup-publication admission differs')
    from m12_audit import completion
    if completion(plan):
        from m2_completion_capture import verify as verify_supplement
        for root in [campaign, campaign/'prospective-terminal', *sorted(campaign.glob('ownership-*')),
                     *sorted(campaign.glob('incident-*/management-gate-b')), *sorted(campaign.glob('witness-*/management-gate-b'))]:
            verify_supplement(plan, root)
    baseline=checked(campaign,'prospective-baseline.json')
    p.need(baseline['candidate']==plan['candidate'],'baseline candidate')
    p.need(v.current_state(plan,lambda n:read(campaign,n),'Stopped')==baseline['state'],'baseline state substituted')
    actual=v.activity(plan,lambda n:read(campaign,n),baseline['evaluated'],prior=prior)
    p.need(actual==baseline['activity'],'baseline activity result substituted')
    prior=actual['event_hashes']
    start=campaign/'prospective-startup';r=checked(start,'phase.json')
    p.need(v.current_state(plan,lambda n:read(start,n),'Running')==r['state'],'startup state substituted')
    expected=v.activity(plan,lambda n:read(start,n),r['evaluated'],transitions=[transition(plan,campaign,'start')],prior=prior,credential=credential_evidence(plan,campaign),credential_required=plan['version']=='p5-execution-plan-v7')
    p.need(expected==r['activity'],'startup activity result substituted')
    terminal=campaign/'prospective-terminal';r=checked(terminal,'phase.json')
    p.need(v.current_state(plan,lambda n:read(terminal,n),'Stopped')==r['state'],'terminal state substituted')
    prior=expected['event_hashes']
    expected=v.activity(plan,lambda n:read(terminal,n),r['evaluated'],transitions=[transition(plan,campaign,'stop')],prior=prior,allow_pending=True,credential=credential_evidence(plan,campaign))
    p.need(expected==r['activity'],'terminal activity result substituted')
    from m12_audit import enabled,verify_commands,contract as audit_contract
    amended=enabled(plan);native_calls=0
    rule=audit_contract(plan) if amended else None
    for row in state['audit_rounds']:
        root=pathlib.Path(row['output']);p.need(root.parent==campaign,'audit output escaped campaign')
        a=checked(root,'audit.json')
        reader=lambda n:read(root if n in ('activity','node-activity','aks-before','vmss') else terminal,n)
        if amended:
            native_calls+=verify_commands(plan,root,a,state['power_anchor'],row['clock'])
            p.need(native_calls<=rule['maximum_cli_invocations'],'audit total native dispatch ceiling')
        actual=v.activity(plan,reader,a['evaluated'],transitions=[transition(plan,campaign,'stop')],prior=prior,allow_pending=True,page_cap=rule['pages_per_stream'] if amended else 2,credential=credential_evidence(plan,campaign))
        p.need(actual==a['activity'] and a['candidate']==plan['candidate'] and a['calls']<=(rule['reads_per_round'] if amended else 6),'audit result substituted')
        p.need(all(actual['event_hashes'].get(k)==h for k,h in expected['event_hashes'].items()),'audit event continuity')
        aks=read(root,'aks-before');vm=read(root,'vmss')
        p.need(aks['id'].lower()==p.activity_module().target(plan) and aks['powerState']['code']=='Stopped' and aks['provisioningState']=='Succeeded' and
               len(vm)==1 and vm[0]['sku']['capacity']==0 and vm[0]['id']==read(terminal,'vmss')[0]['id'],'audit power contradiction')
        expected=actual
    p.need(expected['audit_complete'] and state['audit_status']=='finalized','audit incomplete')
    return expected
