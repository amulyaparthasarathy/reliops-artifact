"""Exact engineering successor; failed observations and reset proofs stay failed."""
import json,pathlib
from m12_plan import ROOT,bound,need,digest,load
from m12_successor import batch_state
VERSION='m2-doc-observation-successor-v1'
CLASSIFICATION='trusted_common_observation_profile_omission'


def verify_record(reference):
    r=json.loads(bound(reference).read_bytes())
    if r.get('version')=='m2-doc-api-access-successor-v1':
        from m2_doc_access_successor import verify_record as access
        return access(reference)
    if r.get('version')=='m2-doc-pause-successor-v1':
        from m2_doc_pause import verify_record as paused
        return paused(reference)
    need(r['version']==VERSION and r['classification']==CLASSIFICATION,'M2-DOC engineering classification')
    old=json.loads(bound(r['plan']).read_bytes());seal=json.loads(bound(r['inventory']).read_bytes())
    need(seal['version']=='m2-doc-failed-candidate-inventory-v1' and seal['candidate']==old['candidate']
         and seal['candidate_retired'] and not seal['stage_retired'],'M2-DOC failed candidate seal')
    for name,item in seal['files'].items():
        f=pathlib.Path(name)
        need(not f.is_symlink() and f.stat().st_size==item['bytes'] and digest(f.read_bytes())==item['sha256'],'M2-DOC failed evidence changed')
    state=batch_state(old);campaign=pathlib.Path(r['campaign']);last=state['campaigns'][-1]
    need(state['closed'] and len(state['campaigns'])==1 and len(state['attempts'])==5 and not state['witnesses']
         and last['shutdown_verified'] and last['audit_status']=='finalized' and str(campaign)==old['campaign_paths'][0],
         'M2-DOC failed closeout differs')
    from prospective_io import regrade_campaign
    audit=regrade_campaign(old,campaign,last)
    from prospective_stop import verify_power_only
    power=verify_power_only(campaign)
    need(r['power']['path']==str(campaign/'power-proof/power.json') and bound(r['power'])
         and power['candidate']==old['candidate'],'M2-DOC shutdown identity')
    from task_budget import state as task_state,audit as task_audit
    prefix=json.loads(bound(r['task_prefix']).read_bytes())
    need(prefix['root']==old['task_budget']['root'] and len(prefix['events'])==3,'M2-DOC predecessor task prefix')
    for reference in prefix['events']:bound(reference)
    last_event=json.loads(bound(prefix['events'][-1]).read_bytes())
    need(last_event['action']=='settle' and last_event['epoch']==prefix['through_epoch'],'M2-DOC settled prefix cutoff')
    task,_=task_state(old,at=prefix['through_epoch']);settlement=task['settlements'][str(campaign)]
    from reliops.agent.m2_accounting import M2Ledger
    ledger=M2Ledger(old['shared_a']['task_ledger'])
    try:
        approval=json.loads(pathlib.Path(old['shared_a']['readiness']).read_bytes())
        need(digest(approval)==old['shared_a']['approval_sha256'] and ledger.events[0]['approval']==approval,'M2-DOC failed authorization changed')
        need(ledger.events[-1]['event']=='shared_stop' and not ledger.pending(),'M2-DOC failed native holds/retirement')
        calls=[e for e in ledger.events if e['event']=='direct_dispatch_intent']
        need(len(calls)==41 and sum(e['purpose']=='preflight' for e in calls)==2,'M2-DOC failed dispatch membership')
    finally:ledger.close()
    q=json.loads(bound(r['qualification']).read_bytes())
    need(q['passed'] and q['candidate']==old['candidate'] and q['plan']==r['plan'],'M2-DOC original qualification')
    repro=json.loads(bound(r['reproduction']).read_bytes())
    need(repro['mismatch_reproduced'] and repro['external_dispatches']==0 and
         repro['program_sha256']==r['reproduction_program']['sha256'],'M2-DOC concrete defect reproduction')
    bound(r['reproduction_program']);trace=json.loads(bound(r['trace_evidence']).read_bytes())
    need(trace['candidate']==old['candidate'] and any(x['tool']=='list_workloads' and 'pods' not in x['data_keys']
         for x in trace['observations']),'M2-DOC delivered mismatch absent')
    fifth=pathlib.Path(state['attempts'][-1]['root']);phases=[json.loads(x) for x in (fifth/'lifecycle.jsonl').read_bytes().splitlines()]
    from reliops.environment.p4_ledger import validate_chain
    phases=validate_chain(phases)
    need(not any(e['event'] in ('app_intent','fault_intent','client_start','binding_created') for e in phases)
         and not any((fifth/name).exists() for name in ('runtime','binding.json','model-transcript.jsonl','reset-local.json')),
         'M2-DOC interrupted installation advanced into evaluation or has active credentials')
    identity=json.loads((fifth/'identity.json').read_bytes());namespace=json.loads((fifth/'namespace.json').read_bytes())
    from reliops.environment.p4_binding import owned_namespace
    need(owned_namespace(namespace,old['owner'],old['session'])==identity['namespace'],'M2-DOC interrupted namespace owner')
    need(r['cleanup']=={'root':str(fifth),'namespace':identity['namespace'],'uid':namespace['metadata']['uid'],
                       'owner':identity['owner'],'session':identity['session'],'no_application_intents':True},'M2-DOC cleanup binding')
    fourth=pathlib.Path(state['attempts'][-2]['root'])
    need(r['retired_actor']==str(fourth) and not (fourth/'runtime').exists()
         and json.loads((fourth/'reset-local.json').read_bytes())['credential_roots_removed'],'M2-DOC previous actor not retired')
    # Existing independent per-episode grades remain reproducible, but no matrix admission.
    attempt=load('m2_doc_failed_attempts',ROOT/'scripts/m2/attempt.py')
    outcomes=[]
    for e in state['attempts'][:-1]:
        result=attempt.classify_for_plan(old,pathlib.Path(e['root']),0)
        need(result['classification']=='valid','M2-DOC retained local result changed');outcomes.append(result)
    need(all(e['disposition']=='valid' for e in state['attempts'][:-1]),'M2-DOC earlier dispositions changed')
    return {'version':VERSION,'classification':CLASSIFICATION,'previous_candidate':old['candidate'],
            'predecessor_admitted':False,'historical_reset_completed':False,'historical_final_witness_completed':False,
            'failed_audit_recertified':False,'power_verified_at':power['completed_local'],'settlement':settlement,
            'accounting':task_audit(old,at=prefix['through_epoch']),'cleanup_required':r['cleanup'],'retained_local_outcomes':outcomes,'allocated_cells':5,'native_requests':41,'audit_event_hashes':audit['event_hashes']}


def bind_plan(plan):
    reference=plan['m2_doc']['engineering_successor'];r=json.loads(bound(reference).read_bytes())
    old=json.loads(bound(r['plan']).read_bytes())
    need(plan['task_activation']==old['task_activation']+1 and plan['task_budget']==old['task_budget']
         and plan['m12']==old['m12'] and plan['shared_a']['retired_witness']==r['retired_actor']
         and all(plan['m2'][k]==old['m2'][k] for k in ('m1','assignments','sources','order','lifecycle_route'))
         and plan['shared_a']['policy']==old['shared_a']['policy'],'M2-DOC successor controls/counters differ')
    for ref in [reference,*[v for v in r.values() if isinstance(v,dict) and set(v)=={'path','sha256'}]]:
        bound(ref);need(plan['closure'].get(ref['path'],{}).get('sha256')==ref['sha256'],'M2-DOC successor outside closure')
    return r
