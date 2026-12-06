"""Engineering successor for a closed M2 terminal-publication failure.

All allocated outcomes, model charges, resets and missing audit evidence remain
historical. A new matrix requires a complete fresh handoff and its original
cooldown; the saved failed capture is never a successful audit or admission.
"""
import json,pathlib,time
from m12_plan import ROOT,bound,digest,load,need
from m12_successor import batch_state
from terminal_publication import VERSION as OLD_POLICY,PARENT_VERSION as POLICY

VERSION='m2-terminal-parent-successor-v1'
CLASSIFICATION='trusted_terminal_parent_publication_defect'
ERROR='new managed evidence lacks regraded lifecycle start'
CORRECTION={'policy':POLICY,'audit_slots':[300,1200],'audit_deadline_seconds':1500,
            'reads_per_round':10,'audit_reads_total':20,'command_seconds':30,'pass_seconds':170,
            'additional_application_writes':0,'additional_model_calls':0,'additional_polling_reads':0,
            'historical_audit_recertified':False}


def references(record):
    reproduction=json.loads(bound(record['reproduction']).read_bytes())
    return [record[k] for k in ('authority','plan','inventory','power','qualification','original_reader','reproduction')]+[
        record['correction']['program'],record['correction']['dispatcher'],reproduction['program']]


def terminal_replay(record):
    from prospective_io import read,checked,transition,credential_evidence
    old=json.loads(bound(record['plan']).read_bytes());campaign=pathlib.Path(record['campaign']);root=campaign/'prospective-terminal'
    original=load('original_failed_m2_terminal_reader',bound(record['original_reader']))
    need(record['original_reader']['sha256']==old['closure'][str(ROOT/'scripts/p5/managed_lifecycle.py')]['sha256'],
         'original M2 terminal reader differs')
    kwargs={'transitions':[transition(old,campaign,'stop')],
            'prior':checked(campaign/'prospective-startup','phase.json')['activity']['event_hashes'],
            'allow_pending':True,'credential':credential_evidence(old,campaign)}
    now=read(root,'evaluation-time')['epoch'];reader=lambda n:read(root,n)
    try:original.activity(old,reader,now,**kwargs)
    except ValueError as exc:need(str(exc)==ERROR,'original M2 terminal failure differs')
    else:raise ValueError('original failed M2 terminal reader unexpectedly passed')
    import managed_lifecycle
    result=managed_lifecycle.activity(dict(old,terminal_publication_policy=POLICY),reader,now,**kwargs)
    pending=[x for x in result['managed_operations'] if x.get('pending_policy')==POLICY]
    need(not result['audit_complete'] and len(pending)==1 and pending[0]['native_event_ids']==[] and
         pending[0]['parent_lifecycle_join']=='not_captured' and
         pending[0]['effect_attributed_to_owned_stop'] is False,'M2 correction invents attribution')
    return result


def predecessor(record):
    need(record['version']==VERSION and record['classification']==CLASSIFICATION,'M2 successor classification/version')
    need(record['correction']['bounds']==CORRECTION,'M2 correction changes clocks/budgets')
    old=json.loads(bound(record['plan']).read_bytes());campaign=pathlib.Path(record['campaign'])
    authority=json.loads(bound(record['authority']).read_bytes())
    need(authority['version']=='m12-nov22-continuation-transcription-v1' and
         authority['source']=='current user submission' and authority['exact_original_bytes_claimed'] is False and
         authority['lifecycle_route']=='ordinary' and authority['policy']==old['m12']['policy'] and
         authority['calendar']==old['m12']['calendar'],'M2 successor authority differs')
    need('m2' in old and old['terminal_publication_policy']==OLD_POLICY and
         old['m12']['write_contract']['version']=='m12-delayed-write-v1','M2 predecessor contract differs')
    from m12_successor import predecessor as base_predecessor
    _,_,state,counts,power,prior=base_predecessor({'failed_plan':record['plan'],
        'failed_inventory':record['inventory'],'failed_campaign':record['campaign']})
    seal=json.loads(bound(record['inventory']).read_bytes())
    need(len(state['campaigns'])==1 and 1<=len(state['attempts'])<=12 and
         len(state['witnesses'])==1 and state['witnesses'][0]['cleaned'] and
         state['witnesses'][0]['root']==record['retired_witness'] and
         all(e['disposition']=='valid' for e in state['attempts']),'failed M2 allocations/reset differ')
    need(not state['campaigns'][0]['shutdown_verified'] and not list(campaign.glob('audit-round-*')) and
         not (campaign/'shutdown-prospective.json').exists() and not (campaign/'prospective-terminal/phase.json').exists(),
         'failed M2 terminal/audit evidence changed')
    q=json.loads(bound(record['qualification']).read_bytes())
    need(q['passed'] is True and q['candidate']==old['candidate'] and q['plan']==record['plan'],'M2 qualification differs')
    need(q['version']=='m2-production-preactivation-v1' and q['test_modules'] and
         q['source_runtime_closure_verified'] is True,'M2 production qualification incomplete')
    bound(q['test_log']);bound(q['test_selection'])
    for ref in (record['plan'],record['power'],record['qualification']):
        path=bound(ref);need(seal['files'][str(path.relative_to(seal['root']))]['sha256']==ref['sha256'],'M2 predecessor outside seal')
    attempt=load('failed_m2_individual_grade',ROOT/'scripts/m2/attempt.py')
    from m2_plan import cells
    from reliops.evaluation.m2_trace import grade
    from reliops.environment.p6_reset import verify_reset
    outcomes=[];expected=cells(old)
    for index,entry in enumerate(state['attempts']+state['witnesses']):
        root=pathlib.Path(entry['root']);witness='cleaned' in entry
        need(root.parent==campaign,'M2 evidence outside campaign')
        result=attempt.classify(root,0,witness)
        need(result['classification']==('witness' if witness else 'valid'),'M2 saved disposition differs')
        if witness:continue
        read=lambda n:json.loads((root/n).read_bytes())
        treatment=grade(read('binding.json'),[json.loads(x) for x in (root/'model-transcript.jsonl').read_bytes().splitlines()],
                        expected[index]['evidence_on'],expected[index]['memory_utf8'].encode())
        following=state['attempts'][index+1] if index+1<len(state['attempts']) else state['witnesses'][0]
        successor=pathlib.Path(following['root']);next_read=lambda n:json.loads((successor/n).read_bytes())
        receipt=next_read('pre-injection-reset.json');original=read('reset-local.json')
        need(receipt['previous_episode']==read('identity.json')['episode_id'] and
             receipt['old_token_http_status'] in (401,403),'M2 successor access denial differs')
        for key in ('clock_boot_id','reset_started_monotonic','reset_started_boottime'):
            need(original[key]==receipt['proof'][key],'M2 reset clock changed')
        empty=next_read('empty.json');seed=next_read('seed-snapshot.json');pre=next_read('healthy_preflight-response.json')
        reset=verify_reset(receipt['proof']|next_read('cross-episode.json')|{
            'next_collections_empty':empty['complete'] and empty['counts']=={'users':0,'posts':0},
            'next_seed_healthy':seed['complete'] and seed['counts']=={'users':3,'posts':3},
            'next_preflight_healthy':pre['http_success'] and pre['user_post'] is not None and pre['user_post']==pre['home_post']})
        need(reset['passed'] and receipt['result']==verify_reset(receipt['proof']),'M2 native reset replay differs')
        outcomes.append({'condition':entry['condition'],'mechanism':entry['mechanism'],
            'recovery':result['recovery'],'support':result['support'],'treatment':treatment,'reset':reset,
            'trace_sha256':digest((root/'SHA256.json').read_bytes())})
    try:load('failed_m2_admission',ROOT/'scripts/m2/admit.py').aggregate(old['batch_root'],old['candidate'],old['owner'],old,partial=True)
    except ValueError as exc:need(str(exc)=='failed/incomplete attempt accounting','original M2 admission failure differs')
    else:raise ValueError('failed M2 campaign unexpectedly admitted')
    from reliops.agent.m2_accounting import M2Ledger
    model=M2Ledger(old['shared_a']['task_ledger'])
    try:
        # The live reader correctly rejects shared_stop. Historical verification
        # checks its immutable policy/settlements without reopening that ledger.
        from reliops.agent.m2_policy import authorization,price,charge
        policy=model.events[0];authorization(policy['approval'],live=False);price(policy['prices'],live=False)
        need(policy['event']=='m2_policy' and policy['policy']==policy['approval']['policy']==old['shared_a']['policy'] and
             policy['approval']['candidate']==old['candidate'] and
             policy['approval']['price_sha256']==digest(policy['prices'])==old['shared_a']['price_sha256'],
             'failed M2 model policy differs')
        stops=[e for e in model.events if e['event']=='shared_stop']
        need(len(stops)==1 and stops[0]==model.events[-1] and
             stops[0]['reason']=='closeout failure: ValueError' and not model.pending() and
             not any(e['event'] in ('shared_complete','direct_policy_amendment','reservation') for e in model.events),
             'failed M2 model retirement/exposure differs')
        from decimal import Decimal
        calls=[e for e in model.events if e['event']=='direct_dispatch_intent']
        need(all(Decimal(e['reserved_usd'])>=charge(policy['prices']) for e in calls) and
             sum(e['purpose']=='preflight' for e in calls)==2 and
             all(sum(e['purpose']=='episode' and e['attempt']==i for e in calls)<=32 for i in range(1,13)),
             'failed M2 financial/native allowances differ')
        closed=[e for e in model.events if e['event']=='shared_episode_closed']
        need(len(closed)==len(outcomes) and all(e['disposition']=='valid' and e['reset_complete'] for e in closed),'M2 model reset accounting')
        model_commitment=str(model.committed())
        native_requests=len([e for e in model.events if e['event']=='direct_dispatch_intent'])
    finally:model.close()
    need(record['correction']['bounds']==CORRECTION,'M2 correction changes clocks/budgets')
    reproduction=json.loads(bound(record['reproduction']).read_bytes())
    need(reproduction['original_reader']==record['original_reader'] and reproduction['correction']==record['correction'] and
         reproduction['old_error']==ERROR and reproduction['corrected_audit_complete'] is False and
         reproduction['external_dispatches']==0,'M2 correction reproduction differs')
    for reference in references(record):bound(reference)
    terminal=terminal_replay(record)
    need(digest(terminal)==reproduction['corrected_result_sha256'],'M2 terminal reproduction changed')
    from task_budget import state as task_state
    task,_=task_state(old)
    need(record['power']['path']==str(campaign/'power-proof/power.json'),'M2 power binding')
    return {'version':VERSION,'classification':CLASSIFICATION,'previous_candidate':old['candidate'],
            'predecessor_admitted':False,'prior_reset_completed':True,'prior_final_witness_completed':True,
            'failed_audit_recertified':False,'audit_reads':0,'power_verified_at':power['completed_local'],
            'accounting':counts,'settlement':task['settlements'][str(campaign)],'saved_individual_outcomes':outcomes,
            'native_requests':native_requests,'model_commitment_upper_usd':model_commitment,
            'terminal_event_hashes':terminal['event_hashes'],'baseline_event_hashes':prior,
            'original_admission_failure_reproduced':True}


def bind_plan(plan):
    reference=plan['engineering_successor'];record=json.loads(bound(reference).read_bytes())
    need(record['version']==VERSION and record['classification']==CLASSIFICATION and record['correction']['bounds']==CORRECTION,
         'M2 successor plan binding')
    old=json.loads(bound(record['plan']).read_bytes())
    need('m2' in plan and old['m12']['write_contract']==plan['m12']['write_contract'] and
         plan['terminal_publication_policy']==POLICY and
         all(old['m2'][k]==plan['m2'][k] for k in ('m1','assignments','sources','order','lifecycle_route')) and
         old['shared_a']['policy']==plan['shared_a']['policy'] and
         plan['shared_a']['retired_witness']==record['retired_witness'],'M2 successor changes science/reset binding')
    for ref in [reference,*references(record)]:
        bound(ref);need(plan['closure'].get(ref['path'],{}).get('sha256')==ref['sha256'],'M2 successor outside closure')
    for key,name in [('program','terminal_publication.py'),('dispatcher','managed_lifecycle.py')]:
        need(plan['closure'][str(ROOT/'scripts/p5'/name)]['sha256']==record['correction'][key]['sha256'],'M2 corrected source differs')
    return record['retired_witness']


def handoff(manifest,*,allow_pending=False):
    record=json.loads(bound(manifest['engineering_successor']).read_bytes())
    need(manifest['version']==VERSION and manifest['failed_plan']==record['plan'] and
         manifest['failed_inventory']==record['inventory'] and manifest['failed_campaign']==record['campaign'],'M2 handoff binding')
    verified=predecessor(record);old=json.loads(bound(record['plan']).read_bytes());campaign=pathlib.Path(record['campaign'])
    from prospective_io import checked,read,transition,credential_evidence
    import prospective as v
    plan=dict(old);plan.update({k:manifest[k] for k in ('managed_lifecycle','task_budget','m12','handoff_history_calendar')})
    plan['prospective']=dict(old['prospective'],audit=manifest['audit_policy'])
    from m12_plan import managed_contract
    managed_contract(plan)
    root=bound(manifest['collection_receipt']).parent;capture=checked(root,'capture.json')
    need(capture['full'] is True or allow_pending,'fresh complete M2 successor pass required')
    reader=lambda n:read(root,n);current=v.current_state(plan,reader,'Stopped')
    activity=v.activity(plan,reader,capture['evaluated'],prior=verified['baseline_event_hashes'],
        transitions=[transition(old,campaign,'start'),transition(old,campaign,'stop')],
        credential=credential_evidence(old,campaign),allow_pending=allow_pending)
    need(all(activity['event_hashes'].get(k)==h for k,h in verified['terminal_event_hashes'].items()),'M2 handoff lost terminal bytes')
    reference=max(verified['power_verified_at'],reader('activity')['finished'],reader('node-activity')['finished'],reader('collection')['finished'])
    return {'version':VERSION,'eligible':activity['audit_complete'],'state_valid':True,'activity_complete':activity['audit_complete'],
            'errors':[],'state':current,'activity':activity,'prior_startups':verified['accounting']['cumulative_startups'],
            'prior_running_seconds':verified['accounting']['running_seconds'],'power_verified_at':verified['power_verified_at'],
            'cooldown_reference':reference,'earliest_successor_entry':reference+1800,'predecessor_admitted':False,
            'prior_reset_completed':True,'prior_final_witness_completed':True,'failed_audit_recertified':False,
            'historical_uncertainty_unchanged':True,'predecessor_verification_sha256':digest(verified)}


def verify(plan,previous,record):
    need(record==json.loads(bound(plan['engineering_successor']).read_bytes()),'M2 activation successor differs')
    bind_plan(plan);result=predecessor(record);old=bound(record['plan'])
    need(str(old)==previous['plan'] and digest(old.read_bytes())==previous['plan_sha256'] and
         result['previous_candidate']!=plan['candidate'],'M2 successor ordinal/candidate differs')
    from managed_lifecycle import handoff as current_handoff
    fresh=current_handoff(plan)[1]
    need(fresh['version']==VERSION and fresh['eligible'] and fresh['predecessor_verification_sha256']==digest(result) and
         not fresh['failed_audit_recertified'] and time.time()>=fresh['earliest_successor_entry'],'M2 successor fresh handoff/cooldown')
    return result|{'fresh_handoff_verified':True}
