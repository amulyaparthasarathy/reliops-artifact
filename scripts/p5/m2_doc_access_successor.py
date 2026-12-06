"""Preserved zero-cell API-entry failure and prospective last-candidate binding."""
import json
from pathlib import Path
from m12_plan import bound,need,digest

VERSION='m2-doc-api-access-successor-v1'
CLASSIFICATION='host_egress_api_allowlist_mismatch'


def replay_failed_entry(plan,campaign,state):
    """Replay the actual failed-startup closeout without inventing startup admission."""
    import prospective as v
    from managed_lifecycle import handoff
    from prospective_io import checked,read,transition,credential_evidence
    from prospective_stop import verify_power
    from m12_audit import entry_capacity,verify_commands,contract as audit_contract
    need(state['shutdown_verified'] and state['audit_status']=='finalized'
         and not (campaign/'prospective-startup/phase.json').exists()
         and not (campaign/'gate-b.json').exists(),'failed entry advanced beyond API gate')
    verify_power(campaign)
    capacity=entry_capacity(plan,lambda name:read(campaign,name))
    need(capacity==read(campaign,'gate-a')['audit_capacity']==read(campaign,'audit-capacity-before-start'),
         'failed entry audit capacity changed')
    baseline=checked(campaign,'prospective-baseline.json');reader=lambda n:read(campaign,n)
    prior=handoff(plan)[1]['activity']['event_hashes']
    need(v.current_state(plan,reader,'Stopped')==baseline['state'] and
         v.activity(plan,reader,baseline['evaluated'],prior=prior)==baseline['activity'],'failed entry baseline replay')
    prior=baseline['activity']['event_hashes'];terminal=campaign/'prospective-terminal'
    r=checked(terminal,'phase.json');reader=lambda n:read(terminal,n)
    transitions=[transition(plan,campaign,a) for a in ('start','stop')]
    credentials=credential_evidence(plan,campaign)
    need(v.current_state(plan,reader,'Stopped')==r['state'],'failed entry terminal state')
    expected=v.activity(plan,reader,r['evaluated'],transitions=transitions,prior=prior,
                        allow_pending=True,credential=credentials)
    need(expected==r['activity'],'failed entry terminal activity')
    rule=audit_contract(plan)
    calls=0
    for row in state['audit_rounds']:
        root=Path(row['output']);need(root.parent==campaign,'failed entry audit escaped campaign')
        receipt=checked(root,'audit.json');calls+=verify_commands(plan,root,receipt,state['power_anchor'],row['clock'])
        need(calls<=rule['maximum_cli_invocations'],'failed entry audit finite reads')
        reader=lambda n:read(root if n in ('activity','node-activity','aks-before','vmss') else terminal,n)
        result=v.activity(plan,reader,receipt['evaluated'],transitions=transitions,prior=prior,
                          allow_pending=True,page_cap=rule['pages_per_stream'],credential=credentials)
        need(result==receipt['activity'] and receipt['candidate']==plan['candidate']
             and all(result['event_hashes'].get(k)==h for k,h in expected['event_hashes'].items()),
             'failed entry audit recomputation')
        aks=read(root,'aks-before');vm=read(root,'vmss')
        need(aks['powerState']['code']=='Stopped' and aks['provisioningState']=='Succeeded'
             and len(vm)==1 and vm[0]['sku']['capacity']==0,'failed entry audit power')
        expected=result
    need(expected['audit_complete'],'failed entry audit incomplete')
    return expected


def verify_record(reference):
    r=json.loads(bound(reference).read_bytes())
    need(r['version']==VERSION and r['classification']==CLASSIFICATION,'API access successor classification')
    old=json.loads(bound(r['plan']).read_bytes());seal=json.loads(bound(r['inventory']).read_bytes())
    need(seal['version']=='m2-doc-failed-entry-inventory-v1' and seal['candidate']==old['candidate']
         and seal['candidate_retired'] and not seal['stage_retired'] and seal['evaluated_cells']==0,
         'API failed candidate seal')
    for name,item in seal['files'].items():
        path=Path(name);need(not path.is_symlink() and path.stat().st_size==item['bytes']
                            and digest(path.read_bytes())==item['sha256'],'API failed evidence changed')
    from m12_successor import batch_state
    state=batch_state(old);campaign=Path(r['campaign'])
    need(state['closed'] and not state['attempts'] and not state['pending_reset'] and not state['witnesses']
         and len(state['campaigns'])==1 and str(campaign)==old['campaign_paths'][0], 'API failed zero-cell batch')
    audit=replay_failed_entry(old,campaign,state['campaigns'][0])
    from prospective_stop import verify_power_only
    power=verify_power_only(campaign)
    need(r['power']=={'path':str(campaign/'power-proof/power.json'),'sha256':digest((campaign/'power-proof/power.json').read_bytes())},
         'API failed original power binding')
    q=json.loads(bound(r['qualification']).read_bytes())
    need(q['passed'] and q['candidate']==old['candidate'] and q['plan']==r['plan'],'API failed qualification binding')
    checks=[json.loads(bound(ref).read_bytes()) for ref in r['egress_evidence']]
    ranges=old['prospective']['expected_static']['aks-before']['apiServerAccessProfile']['authorizedIpRanges']
    need(len(checks)==2 and all(c['exit_code']==0 for c in checks)
         and checks[0]['within_saved_allowlist'] is False and checks[0]['authorized_ranges']==ranges
         and checks[0]['saved_aks_sha256']==digest((campaign/'aks-running.json').read_bytes())
         and checks[1]['matches_first_source'] is True and checks[0]['stdout'].strip()==checks[1]['stdout'].strip(),
         'API source mismatch not independently verified')
    failures=list((campaign/'commands').glob('readyz-*.exit'))
    need(failures and all(int(path.read_text())!=0 for path in failures),'API readyz failure not preserved')
    from reliops.agent.m2_accounting import M2Ledger
    ledger=M2Ledger(old['shared_a']['task_ledger'])
    try:
        calls=[e for e in ledger.events if e['event']=='direct_dispatch_intent']
        need(len(calls)==2 and all(e['purpose']=='preflight' for e in calls)
             and not ledger.pending() and ledger.events[-1]['event']=='shared_stop','API failed native history')
    finally:ledger.close()
    prefix=json.loads(bound(r['task_prefix']).read_bytes())
    need(prefix['root']==old['task_budget']['root'] and len(prefix['events'])==9,'API failed task prefix')
    for ref in prefix['events']:bound(ref)
    last=json.loads(bound(prefix['events'][-1]).read_bytes())
    need(last['action']=='settle' and last['epoch']==prefix['through_epoch'],'API settled prefix')
    from task_budget import state as task_state,audit as task_audit
    task,_=task_state(old,at=prefix['through_epoch']);settlement=task['settlements'][str(campaign)]
    need(settlement['kind']=='normal' and settlement['proof_sha256']==r['power']['sha256']
         and settlement['stopped_at']==power['completed_local'],'API original settlement')
    from m2_doc_successor import verify_record as previous_verify
    need(r['previous_successor']==old['m2_doc']['engineering_successor'],'API predecessor chain changed')
    previous_record=json.loads(bound(r['previous_successor']).read_bytes());previous=previous_verify(r['previous_successor'])
    need(previous['version']=='m2-doc-pause-successor-v1'
         and r['cleanup']==previous_record['cleanup'] and r['retired_actor']==previous_record['retired_actor'],
         'API earlier cleanup/history differs')
    predecessors=[{'campaign':r['campaign'],'power':r['power'],'settlement':settlement,'candidate':old['candidate']},
        {'campaign':previous_record['campaign'],'power':previous_record['power'],
         'settlement':previous['settlement'],'candidate':previous['previous_candidate']},
        {'campaign':previous['original_campaign'],'power':previous['original_power'],
         'settlement':previous['retained_predecessor']['settlement'],
         'candidate':previous['retained_predecessor']['previous_candidate']}]
    return {'version':VERSION,'classification':CLASSIFICATION,'previous_candidate':old['candidate'],
        'predecessor_admitted':False,'historical_reset_completed':False,'historical_final_witness_completed':False,
        'failed_audit_recertified':False,'power_verified_at':power['completed_local'],'settlement':settlement,
        'accounting':task_audit(old,at=prefix['through_epoch']),'cleanup_required':r['cleanup'],
        'allocated_cells':0,'native_requests':2,'audit_event_hashes':audit['event_hashes'],'predecessors':predecessors}
