"""Read-only P7 pre-setup defect closure and fresh prospective handoff.

No failed audit is promoted to success. The next complete capture must account
for both recorded lifecycle requests and retain every earlier activity byte.
"""
import importlib.util,json,pathlib
import readiness_policy as p
import prospective as v
from operational_handoff import bound
from prospective_io import checked,read,transition,credential_evidence
from prospective_stop import verify_power_only


def failed(record):
    plan_path=bound(record,'plan');plan=json.loads(plan_path.read_bytes())
    p.need(record['version']=='p7-pre-setup-defect-v1' and 'p7' in plan,'P7 failed predecessor version')
    campaign=pathlib.Path(record['campaign'])
    p.need(str(campaign)==plan['campaign_paths'][0],'P7 predecessor campaign identity')
    inventory=json.loads(bound(record,'inventory').read_bytes())
    roots=[campaign,pathlib.Path(plan['batch_root'])]
    actual={str(f):p.sha(f.read_bytes()) for root in roots for f in root.rglob('*') if f.is_file()}
    ledger=pathlib.Path(plan['shared_a']['task_ledger']);actual[str(ledger)]=p.sha(ledger.read_bytes())
    p.need(not any(f.is_symlink() for root in roots for f in root.rglob('*')) and actual==inventory,
           'P7 failed evidence inventory changed')
    spec=importlib.util.spec_from_file_location('p7_failed_replay',p.ROOT/'scripts/p7/campaign_audit.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    state=module.initial(plan['candidate'],plan['owner'],True);previous='0'*64
    for i,path in enumerate(sorted(pathlib.Path(plan['batch_root']).glob('event-*.json')),1):
        e=json.loads(path.read_bytes());body={k:x for k,x in e.items() if k!='sha256'}
        p.need(e['sequence']==i and e['previous']==previous and p.digest(body)==e['sha256'],'P7 failed journal chain')
        state=module.advance(state,e['action'],clock=e['clock'],**e['data'])
        p.need(state==e['state'],'P7 failed journal replay');previous=e['sha256']
    p.need(state['closed'] and len(state['campaigns'])==1 and not state['attempts'] and
           not state['witnesses'] and not state['pending_reset'],'P7 successor requires pre-setup failure')
    p.need((campaign/'startup.exit.json').read_text().strip()=='1' and
           (campaign/'startup.stderr').read_text().rstrip().endswith('ValueError: shared incident/witness slot count'),
           'P7 demonstrated startup defect differs')
    from reliops.agent.p7_accounting import P7Ledger
    model=P7Ledger(ledger)
    try:
        p.need(any(e['event']=='shared_stop' for e in model.events) and not model.pending() and
               not any(e['event']=='direct_attempt_intent' for e in model.events),'P7 predecessor model dispatch unresolved')
        model_commitment=str(model.committed())
    finally:model.close()
    # A frozen task prefix remains replayable while a later campaign is active.
    snapshot=json.loads(bound(record,'task_prefix').read_bytes())
    paths=sorted(pathlib.Path(plan['task_budget']['root']).glob('event-*.json'))
    p.need(snapshot['files']=={str(f):p.sha(f.read_bytes()) for f in paths[:len(snapshot['files'])]},'P7 task prefix changed')
    last=json.loads(paths[len(snapshot['files'])-1].read_bytes())
    p.need(last['action']=='settle' and last['data']['campaign']==str(campaign) and
           snapshot['through_epoch']==last['epoch'],'P7 prefix missing original settlement')
    from task_budget import audit
    counts=audit(plan,at=snapshot['through_epoch']);power=verify_power_only(campaign)
    p.need(power['candidate']==plan['candidate'] and
           p.resource_projection(read(campaign/'power-proof','retained-resources'),plan)==
           p.resource_projection(plan['resource_inventory']['node-resources'],plan),'P7 predecessor power/resource mismatch')
    return plan,campaign,counts,power,model_commitment


def handoff(manifest,*,allow_pending=False):
    from operational_handoff import verify
    previous=verify(json.loads(bound(manifest,'previous').read_bytes()))
    p.need(previous['eligible'],'P7 earlier baseline incomplete')
    record=json.loads(bound(manifest,'failed_predecessor').read_bytes())
    old,campaign,counts,power,_=failed(record)
    rule=manifest['operational_rule']
    p.need(rule['version']=='p7-managed-lifecycle-v1' and rule['prior_startups']==counts['cumulative_startups'] and
           rule['authority']==old['managed_lifecycle']['authority'],'P7 successor consumption/authority')
    plan=dict(old,managed_lifecycle=rule,startup_inputs=manifest['startup_inputs'],
              retained_namespace_uids=manifest['retained_namespace_uids'],
              closure=old['closure']|manifest['startup_input_files'])
    from startup_inputs import validate
    validate(plan);root=bound(manifest,'collection_receipt').parent;capture=checked(root,'capture.json')
    p.need(capture.get('full') is True or allow_pending,'P7 full successor capture required')
    reader=lambda n:read(root,n);state=v.current_state(plan,reader,'Stopped')
    activity=v.activity(plan,reader,capture['evaluated'],prior=previous['activity']['event_hashes'],
                        transitions=[transition(old,campaign,'start'),transition(old,campaign,'stop')],
                        credential=credential_evidence(old,campaign),allow_pending=allow_pending)
    # Preserve even the incomplete terminal stream; no substitution or omission.
    for label in ('activity','node-activity'):
        for page in read(campaign/'prospective-terminal',label)['pages']:
            for event in page['body']['value']:
                p.need(activity['event_hashes'].get(event['eventDataId'])==p.digest(event),'P7 lost/changed failed terminal activity')
    reference=max(power['completed_local'],reader('activity')['finished'],reader('node-activity')['finished'],reader('collection')['finished'])
    return {'version':manifest['version'],'eligible':activity['audit_complete'],'state_valid':True,'state':state,
            'activity_complete':activity['audit_complete'],'errors':[],'activity':activity,
            'prior_startups':counts['cumulative_startups'],'prior_running_seconds':counts['running_seconds'],
            'power_verified_at':power['completed_local'],'cooldown_reference':reference,'earliest_successor_entry':reference+1800,
            'failed_batch_remains_closed':True,'failed_audit_remains_failed':True,'experimental_admission':False,
            'historical_uncertainty_unchanged':True}
