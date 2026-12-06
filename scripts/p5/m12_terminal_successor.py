"""Successor after complete cycles but failed terminal-publication closeout.

The predecessor remains failed. Fresh complete history and present state are
required; neither a pending report nor a later handoff certifies its old audit.
"""
import json,pathlib,time
from m12_plan import ROOT,bound,digest,load,need
from m12_successor import batch_state,sealed_inventory
from terminal_publication import VERSION as POLICY
VERSION='m12-terminal-publication-successor-v1'
CLASSIFICATION='trusted_terminal_publication_dispatch_defect'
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
    original=load('original_failed_terminal_reader',bound(record['original_reader']))
    kwargs={'transitions':[transition(old,campaign,'stop')],
            'prior':checked(campaign/'prospective-startup','phase.json')['activity']['event_hashes'],
            'allow_pending':True,'credential':credential_evidence(old,campaign)}
    now=read(root,'evaluation-time')['epoch'];reader=lambda n:read(root,n)
    try:original.activity(old,reader,now,**kwargs)
    except ValueError as exc:need(str(exc)=='managed operation lacks native start evidence','original terminal failure differs')
    else:raise ValueError('original failed terminal reader unexpectedly passed')
    import managed_lifecycle
    result=managed_lifecycle.activity(dict(old,terminal_publication_policy=POLICY),reader,now,**kwargs)
    pending=[x for x in result['managed_operations'] if x.get('pending_policy')==POLICY]
    need(not result['audit_complete'] and len(pending)==1 and pending[0]['native_event_ids']==[] and
         pending[0]['native_operation_id'] is None and pending[0]['publication_pending']=='native_request_missing',
         'correction must preserve incomplete attribution')
    return result


def predecessor(record):
    need(record['version']==VERSION and record['classification']==CLASSIFICATION,'terminal successor version/classification')
    old=json.loads(bound(record['plan']).read_bytes());authority=json.loads(bound(record['authority']).read_bytes())
    need(authority['version']=='m12-nov22-continuation-transcription-v1' and
         authority['source']=='current user submission' and authority['exact_original_bytes_claimed'] is False and
         authority['lifecycle_route']=='ordinary' and authority['policy']==old['m12']['policy'] and
         authority['calendar']==old['m12']['calendar'],'terminal successor authority continuity')
    need(old['m12']['write_contract']['version']=='m12-delayed-write-v1' and
         'terminal_publication_policy' not in old,'predecessor contract/policy differs')
    seal=sealed_inventory(record['inventory']);campaign=pathlib.Path(record['campaign']);state=batch_state(old)
    need(str(campaign) in old['campaign_paths'] and len(state['campaigns'])==1 and state['closed'] and
         not state['pending_reset'] and len(state['attempts'])==6 and len(state['witnesses'])==1 and
         state['witnesses'][0]['cleaned'] and state['witnesses'][0]['root']==record['retired_witness'],
         'failed terminal campaign accounting differs')
    need([e['mechanism'] for e in state['attempts']]==['selector']*3+['numeric']*3 and
         all(e['disposition']=='passed' for e in state['attempts']), 'saved M1 cycle dispositions differ')
    need(not state['campaigns'][0]['shutdown_verified'] and not list(campaign.glob('audit-round-*')) and
         not (campaign/'shutdown-prospective.json').exists() and not (campaign/'prospective-terminal/phase.json').exists(),
         'failed terminal/audit evidence changed')
    q=json.loads(bound(record['qualification']).read_bytes())
    need(q['passed'] is True and q['candidate']==old['candidate'] and q['plan']==record['plan'] and
         q['program']['sha256']==old['closure'][q['program']['path']]['sha256'],'predecessor qualification differs')
    for test in q['tests']:bound(test['log']);need(test['exit_code']==0,'predecessor qualification failed')
    for ref in (record['plan'],record['power'],record['qualification'],record['original_reader']):
        path=bound(ref);need(seal['files'][str(path.relative_to(seal['root']))]['sha256']==ref['sha256'],'predecessor outside seal')
    need(record['original_reader']['sha256']==old['closure'][str(ROOT/'scripts/p5/managed_lifecycle.py')]['sha256'],
         'original terminal reader differs')
    attempt=load('terminal_failed_cycle_grader',ROOT/'scripts/m12/attempt.py');outcomes=[]
    for entry in state['attempts']+state['witnesses']:
        root=pathlib.Path(entry['root']);witness='cleaned' in entry
        need(root.parent==campaign,'predecessor cycle/campaign differs')
        result=attempt.classify(root,0,witness)
        need(result['classification']==('witness' if witness else 'passed'),'predecessor individual grade differs')
        if not witness:
            r=json.loads((root/'recovery.json').read_bytes());s=json.loads((root/'support.json').read_bytes())
            need(r['verified_recovery'] and r['measurements_complete'] and s['classification']=='supported','predecessor outcome differs')
            outcomes.append({'recovery':r,'support':s['classification'],'trace_sha256':digest((root/'SHA256.json').read_bytes())})
    # Recheck each actual successor proof, without invoking full failed admission.
    from reliops.environment.p4_reset import verify_reset
    for previous,following in zip(state['attempts'],state['attempts'][1:]+state['witnesses']):
        root=pathlib.Path(previous['root']);next_root=pathlib.Path(following['root'])
        identity=json.loads((root/'identity.json').read_bytes());receipt=json.loads((next_root/'pre-injection-reset.json').read_bytes())
        need(receipt['previous_episode']==identity['episode_id'] and receipt['result']['passed'] is True and
             receipt['old_token_http_status'] in (401,403),'predecessor actual successor reset differs')
        for key in ('clock_boot_id','reset_started_monotonic','reset_started_boottime'):
            need(receipt['proof'][key]==json.loads((root/'reset-local.json').read_bytes())[key],'predecessor reset clock differs')
        need(verify_reset(receipt['proof'])==receipt['result'],'predecessor reset independent replay differs')
        read=lambda name:json.loads((next_root/name).read_bytes())
        empty=read('empty.json');seed=read('seed-snapshot.json');pre=read('healthy_preflight-response.json')
        recomputed=receipt['proof']|read('cross-episode.json')|{
            'next_collections_empty':empty['complete'] and empty['counts']=={'users':0,'posts':0},
            'next_seed_healthy':seed['complete'] and seed['counts']=={'users':3,'posts':3},
            'next_preflight_healthy':pre['http_success'] and pre['user_post'] is not None and pre['user_post']==pre['home_post']}
        need(verify_reset(recomputed)['passed'],'predecessor native reset observations differ')
    try:load('failed_terminal_admission',ROOT/'scripts/p5/admit.py').aggregate(old['batch_root'],old['candidate'],old['owner'],old)
    except ValueError as exc:need(str(exc)=='failed/incomplete attempt accounting','original admission failure differs')
    else:raise ValueError('failed terminal campaign unexpectedly admitted')
    need(record['correction']['bounds']==CORRECTION,'terminal correction changes clocks/budgets')
    reproduction=json.loads(bound(record['reproduction']).read_bytes())
    need(reproduction['original_reader']==record['original_reader'] and reproduction['correction']==record['correction'] and
         reproduction['old_error']=='managed operation lacks native start evidence' and
         reproduction['corrected_audit_complete'] is False and reproduction['external_dispatches']==0,
         'terminal correction reproduction binding')
    for reference in references(record):bound(reference)
    result=terminal_replay(record)
    need(digest(result)==reproduction['corrected_result_sha256'],'terminal pending reproduction differs')
    from prospective_stop import verify_power_only
    from task_budget import audit,state as task_state
    power=verify_power_only(campaign);counts=audit(old);task,_=task_state(old)
    need(record['power']['path']==str(campaign/'power-proof/power.json') and power['candidate']==old['candidate'],
         'terminal predecessor power binding')
    return {'version':VERSION,'classification':CLASSIFICATION,'previous_candidate':old['candidate'],
            'predecessor_admitted':False,'prior_reset_completed':True,'prior_final_witness_completed':True,
            'failed_audit_recertified':False,'failed_closeout_audit_verified':False,'audit_reads':0,
            'power_verified_at':power['completed_local'],'accounting':counts,
            'settlement':task['settlements'][str(campaign)],'saved_individual_outcomes':outcomes,
            'terminal_event_hashes':result['event_hashes'],'original_admission_failure_reproduced':True}


def bind_plan(plan):
    reference=plan['engineering_successor'];record=json.loads(bound(reference).read_bytes())
    need(record['version']==VERSION and record['classification']==CLASSIFICATION and record['correction']['bounds']==CORRECTION,
         'terminal successor plan binding')
    old=json.loads(bound(record['plan']).read_bytes())
    need(old['m12']['write_contract']==plan['m12']['write_contract'] and plan['terminal_publication_policy']==POLICY,
         'terminal successor common contract/policy differs')
    for ref in [reference,*references(record)]:
        bound(ref);need(plan['closure'].get(ref['path'],{}).get('sha256')==ref['sha256'],'terminal successor input outside closure')
    for key,name in [('program','terminal_publication.py'),('dispatcher','managed_lifecycle.py')]:
        need(plan['closure'][str(ROOT/'scripts/p5'/name)]['sha256']==record['correction'][key]['sha256'],
             'terminal corrected source differs')
    return record['retired_witness']


def handoff(manifest,*,allow_pending=False):
    record=json.loads(bound(manifest['engineering_successor']).read_bytes())
    need(manifest['version']==VERSION and manifest['failed_plan']==record['plan'] and
         manifest['failed_inventory']==record['inventory'] and manifest['failed_campaign']==record['campaign'],
         'terminal successor handoff binding')
    verified=predecessor(record)
    from m12_successor import predecessor as base_predecessor
    old,campaign,state,counts,power,prior=base_predecessor(manifest)
    from prospective_io import checked,read,transition,credential_evidence
    import prospective as v
    plan=dict(old,terminal_publication_policy=POLICY)
    plan.update({k:manifest[k] for k in ('managed_lifecycle','task_budget','m12','handoff_history_calendar')})
    plan['prospective']=dict(old['prospective'],audit=manifest['audit_policy'])
    from m12_plan import managed_contract
    managed_contract(plan)
    root=bound(manifest['collection_receipt']).parent;capture=checked(root,'capture.json')
    need(capture['full'] is True or allow_pending,'fresh full terminal successor pass required')
    reader=lambda n:read(root,n);current=v.current_state(plan,reader,'Stopped')
    activity=v.activity(plan,reader,capture['evaluated'],prior=prior,
        transitions=[transition(old,campaign,'start'),transition(old,campaign,'stop')],
        credential=credential_evidence(old,campaign),allow_pending=allow_pending)
    need(all(activity['event_hashes'].get(k)==h for k,h in verified['terminal_event_hashes'].items()),
         'fresh successor lost failed terminal evidence')
    reference=max(power['completed_local'],reader('activity')['finished'],reader('node-activity')['finished'],reader('collection')['finished'])
    return {'version':VERSION,'eligible':activity['audit_complete'],'state_valid':True,'activity_complete':activity['audit_complete'],
            'errors':[],'state':current,'activity':activity,'prior_startups':counts['cumulative_startups'],
            'prior_running_seconds':counts['running_seconds'],'power_verified_at':power['completed_local'],
            'cooldown_reference':reference,'earliest_successor_entry':reference+1800,'predecessor_admitted':False,
            'prior_reset_completed':True,'prior_final_witness_completed':True,'failed_audit_recertified':False,
            'historical_uncertainty_unchanged':True,'predecessor_verification_sha256':digest(verified)}


def verify(plan,previous,record):
    need(record==json.loads(bound(plan['engineering_successor']).read_bytes()),'terminal activation record differs')
    result=predecessor(record);old=bound(record['plan'])
    need(str(old)==previous['plan'] and digest(old.read_bytes())==previous['plan_sha256'] and
         result['previous_candidate']!=plan['candidate'],'terminal successor candidate/ordinal')
    from managed_lifecycle import handoff as current_handoff
    fresh=current_handoff(plan)[1]
    need(fresh['version']==VERSION and fresh['eligible'] and fresh['predecessor_verification_sha256']==digest(result) and
         not fresh['failed_audit_recertified'] and time.time()>=fresh['earliest_successor_entry'],
         'terminal successor fresh history/original cooldown')
    return result|{'fresh_handoff_verified':True}
