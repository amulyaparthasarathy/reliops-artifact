"""Prospective failed-closeout re-entry; never recertifies an old campaign."""
import json
import time
from pathlib import Path
from m12_plan import bound,need,digest


def stopped_transition(old,campaign,settlement):
    """Bind the original stop separately from a timely or late power proof."""
    from prospective_io import read,transition
    from recovery_stop import verify_power,target
    from m2_recovery_late import KIND,verify as verify_late
    campaign=Path(campaign)
    if settlement['kind']==KIND:
        late=verify_late(old,{'path':settlement['proof_path'],'sha256':settlement['proof_sha256']})
        need(late['campaign']==str(campaign),'late stop campaign differs')
        if (campaign/'stop-intent.json').exists():
            result=transition(old,campaign,'stop')
            need(result['intent']['action']=='stop' and result['intent']['cluster_id'].lower()==target(old).lower(),
                 'late normal stop target differs')
            return result
        from attribution_containment import location,contract
        contract(old);root=location(campaign)
        binding=read(root,'binding');authority=read(root,'authority');stop=read(root,'stop-intent')
        need(binding['plan_sha256']==late['plan']['sha256']
             and binding['authority_sha256']==digest((root/'authority.json').read_bytes())
             and authority['shared_stop_guard']==str(campaign)
             and authority['prospective_policy']==old['attribution_containment']
             and stop['authority_sha256']==binding['authority_sha256']
             and stop['owner']==old['owner'] and stop['target'].lower()==target(old).lower()
             and stop['maximum_dispatches']==1,'late containment stop binding differs')
    elif (campaign/'shutdown-prospective.json').exists():
        return transition(old,campaign,'stop')
    else:
        root=Path(settlement['proof_path']).parent
        verify_power(old,root);stop=read(root,'stop-intent')
    return {'intent':{'action':'stop','candidate':old['candidate'],'owner':old['owner'],
            'cluster_id':stop['target']},'state_verified':True}


def preserved_cleanup(old,journal):
    """A failed audit never substitutes for independent reset/access denial."""
    from m12_plan import load,ROOT
    from reliops.environment.p6_reset import verify_reset
    attempt=load('recovery_failed_individual',ROOT/'scripts/m2/attempt.py')
    entries=journal['attempts']+journal['witnesses']
    for entry in entries:
        root=Path(entry['root']);witness='cleaned' in entry
        result=attempt.classify_for_plan(old,root,0,witness)
        need(result['classification']==('witness' if witness else 'valid'),
             'failed allocated setup needs a separately proved cleanup correction')
        if witness:continue
        original=json.loads((root/'reset-local.json').read_bytes())
        identity=json.loads((root/'identity.json').read_bytes())
        successors=[]
        for other in entries:
            candidate=Path(other['root']);path=candidate/'pre-injection-reset.json'
            if path.exists():
                r=json.loads(path.read_bytes())
                if r['previous_episode']==identity['episode_id']:successors.append((candidate,r))
        need(len(successors)==1,'failed campaign missing actual successor reset')
        successor,receipt=successors[0]
        need(successor.parent==root.parent and receipt['old_token_http_status'] in (401,403),
             'failed campaign access denial/clock scope')
        for key in ('clock_boot_id','reset_started_monotonic','reset_started_boottime'):
            need(original[key]==receipt['proof'][key],'failed reset original clock changed')
        read=lambda name:json.loads((successor/name).read_bytes())
        empty=read('empty.json');seed=read('seed-snapshot.json');healthy=read('healthy_preflight-response.json')
        proof=receipt['proof']|read('cross-episode.json')|{
            'next_collections_empty':empty['complete'] and empty['counts']=={'users':0,'posts':0},
            'next_seed_healthy':seed['complete'] and seed['counts']=={'users':3,'posts':3},
            'next_preflight_healthy':healthy['http_success'] and healthy['user_post'] is not None and healthy['user_post']==healthy['home_post']}
        need(verify_reset(proof)['passed'] and receipt['result']==verify_reset(receipt['proof']),
             'failed campaign reset independent replay')


def verify(plan,record):
    from m2_completion_successor import VERSION as COMPLETION, verify as completion_verify
    if record.get('version') == COMPLETION:
        return completion_verify(plan,record)
    from m2_recovery_contract import enabled,route
    from m12_successor import sealed_inventory,batch_state
    from prospective_io import checked,read,transition,credential_evidence
    from task_budget import audit,state
    need(record['version'] in ('m2-doc-recovery-failed-closeout-v1','m2-doc-recovery-failed-closeout-v2','m2-doc-recovery-failed-closeout-v3') and enabled(plan),
         'recovery failed-closeout version')
    old=json.loads(bound(record['previous_plan']).read_bytes())
    need(enabled(old) and old['candidate']!=plan['candidate']
         and old['task_budget']==plan['task_budget'] and old['m2']==plan['m2'],
         'recovery replacement changes scientific/task identity')
    inventory=sealed_inventory(record['inventory'])
    campaign=Path(record['campaign']);_,batch=route(old,campaign)
    need(Path(inventory['root'])==campaign,'failed campaign inventory scope')
    need(set(inventory['files'])=={str(f.relative_to(campaign)) for f in campaign.rglob('*') if f.is_file()},
         'failed campaign inventory omits evidence')
    frozen=dict(old,batch_root=batch);journal=batch_state(frozen)
    need(journal['closed'] and not journal['pending_reset'] and all(w['cleaned'] for w in journal['witnesses']),
         'failed campaign not closed/reset')
    preserved_cleanup(old,journal)
    # Valid negative outcomes cannot be an engineering-replacement predicate.
    defect=json.loads(bound(record['reproduction']).read_bytes())
    need(defect['version']=='m2-doc-recovery-defect-reproduction-v1'
         and defect['classification'] in ('command_generation','packaging','schema_routing','activity_parser',
             'publication_join','native_binding','host_egress_drift','orchestration')
         and defect['external_dispatches']==0 and defect['original_failed'] and defect['corrected_passed'],
         'objective engineering reproduction required')
    for key in ('program','original_result','corrected_result','failure'):
        bound(defect[key])
    need(defect['previous_plan']==record['previous_plan']
         and plan['closure'].get(defect['program']['path'],{}).get('sha256')==defect['program']['sha256'],
         'qualified defect reproduction binding')
    root=bound(record['collection']).parent;c=checked(root,'COLLECTION.json')
    # Later campaigns append to the same task ledger. Replaying this entry must
    # retain its completed prefix, not absorb a future unsettled startup.
    counts=audit(old,at=c['finished']);task,_=state(old,at=c['finished'])
    starts=[s for s in task['starts'] if s['campaign']==str(campaign)]
    if not starts:
        # Gate A can fail before the start intent exists. Do not manufacture a
        # shutdown or settlement for an operation that was never dispatched.
        from reliops.experiments.m12_stage import Stage
        stage=Stage(old['m12']['stage_ledger'])
        try:
            need(not any(e['event'] in ('m12_start','m2_recovery_access_intent') and
                         e.get('campaign')==str(campaign) for e in stage.events),
                 'prestartup successor has a reserved mutation')
        finally:stage.close()
        need(not journal['campaigns'] and not journal['attempts'] and not journal['witnesses']
             and not any((campaign/n).exists() for n in
                         ('start-intent.json','startup.command.json','credentials-intent.json'))
             and json.loads((campaign/'management-gate.exit.json').read_bytes())!=0,
             'prestartup successor has startup or evaluated activity')
        need(c['collection_complete'] and c['authority']==plan['task_budget']['authority']
             and read(root,'collection')['started']>json.loads(sorted(Path(batch).glob('event-*.json'))[-1].read_bytes())['clock']['wall'],
             'fresh prestartup successor collection required')
        from m2_recovery_entry import handoff
        prior=handoff(old)[1]['activity']['event_hashes']
        import prospective
        reader=lambda n:read(root,n)
        current=prospective.current_state(plan,reader,'Stopped')
        result=prospective.activity(old,reader,c['finished'],prior=prior)
        need(result['audit_complete'],'prestartup successor unexplained activity')
        anchor=max(reader('collection')['finished'],reader('activity')['finished'],reader('node-activity')['finished'])
        need(time.time()>=anchor+1800,'prestartup successor stopped cooldown')
        return {'state':current,'activity':result,'accounting':counts,'cooldown_reference':anchor,
                'prior_startups':counts['cumulative_startups'],'prior_running_seconds':counts['running_seconds'],
                'earliest_successor_entry':anchor+1800,'eligible':True,'state_valid':True,'activity_complete':True,
                'startup_dispatched':False,'settlement_required':False,'historical_audit_recertified':False,
                'previous_candidate':old['candidate']}
    need(str(campaign) in task['settlements'],'failed campaign exposure unresolved')
    need(c['collection_complete'] and c['authority']==plan['task_budget']['authority']
         and read(root,'collection')['started']>task['settlements'][str(campaign)]['stopped_at'],
         'fresh failed-closeout entry required')
    import prospective
    reader=lambda n:read(root,n)
    current=prospective.current_state(plan,reader,'Stopped')
    base=checked(campaign,'prospective-baseline.json')
    transitions=[transition(old,campaign,'start')]
    if record['version']=='m2-doc-recovery-failed-closeout-v3':
        from prospective_stop import verify_power_only
        settlement=task['settlements'][str(campaign)]
        need(settlement['kind']=='normal' and record['power_only']=={
            'path':str(campaign/'power-proof/power.json'),
            'sha256':digest((campaign/'power-proof/power.json').read_bytes())}
            and settlement['proof_path']==record['power_only']['path']
            and settlement['proof_sha256']==record['power_only']['sha256']
            and not (campaign/'shutdown-prospective.json').exists(),
            'failed normal terminal publication power/settlement differs')
        verify_power_only(campaign)
        transitions.append(transition(old,campaign,'stop'))
    else:transitions.append(stopped_transition(old,campaign,task['settlements'][str(campaign)]))
    replay=old
    if record['version']=='m2-doc-recovery-failed-closeout-v2':
        from m2_seven_effects import predecessor_replay
        replay=predecessor_replay(plan,record,old)
    result=prospective.activity(replay,reader,c['finished'],prior=base['activity']['event_hashes'],
                               transitions=transitions,credential=credential_evidence(old,campaign))
    need(result['audit_complete'],'failed-closeout unexplained activity')
    anchor=max(reader('collection')['finished'],reader('activity')['finished'],reader('node-activity')['finished'])
    need(time.time()>=anchor+1800,'failed-closeout stopped cooldown')
    return {'state':current,'activity':result,'accounting':counts,'cooldown_reference':anchor,
            'prior_startups':counts['cumulative_startups'],'prior_running_seconds':counts['running_seconds'],
            'earliest_successor_entry':anchor+1800,'eligible':True,'state_valid':True,'activity_complete':True,
            'historical_audit_recertified':False,'previous_candidate':old['candidate']}
