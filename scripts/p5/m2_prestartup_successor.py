"""A failed management entry is retained; only a qualified replacement may enter.

This path requires successful settled provider readiness, zero startup dispatches
and zero allocated cells. It never substitutes for shutdown after a startup.
"""
import json
import pathlib
import time
from decimal import Decimal
from m12_plan import bound, need, digest

VERSION = 'm2-prestartup-engineering-successor-v1'
FIELD = 'm2_engineering_replacement'
CLASSIFICATION = 'trusted_prestartup_history_replay_timeout'


def references(record):
    return [value for value in record.values() if isinstance(value, dict) and
            set(value) == {'path', 'sha256'}]


def bind_plan(plan):
    record = json.loads(bound(plan[FIELD]).read_bytes())
    manifest=json.loads(bound(plan['managed_lifecycle']['handoff']).read_bytes())
    need(manifest.get(FIELD)==plan[FIELD], 'prestartup handoff layer differs')
    old = json.loads(bound(record['plan']).read_bytes())
    need(record['version'] == VERSION and record['classification'] == CLASSIFICATION and
         plan['task_budget'] == old['task_budget'] and plan['task_activation'] == old['task_activation'] + 1 and
         plan['candidate'] != old['candidate'] and plan['batch_root'] != old['batch_root'] and
         not set(plan['campaign_paths']) & set(old['campaign_paths']), 'prestartup successor identity/authority')
    need(plan['engineering_successor'] == old['engineering_successor'] and
         plan['m12'] == old['m12'] and
         all(plan['m2'][k] == old['m2'][k] for k in ('m1', 'assignments', 'sources', 'order', 'compatibility', 'lifecycle_route')) and
         plan['shared_a']['policy'] == old['shared_a']['policy'] and
         plan['m2_activity_acknowledgement'] == old['m2_activity_acknowledgement'],
         'prestartup successor changes scientific/history contract')
    for reference in [plan[FIELD], *references(record)]:
        bound(reference)
        need(plan['closure'].get(reference['path'], {}).get('sha256') == reference['sha256'],
             'prestartup successor evidence outside closure')
    return record


def predecessor(record, *, stage=None):
    need(record['version'] == VERSION and record['classification'] == CLASSIFICATION,
         'prestartup successor classification')
    old = json.loads(bound(record['plan']).read_bytes())
    need(record['authority']==old['task_budget']['authority'], 'prestartup successor owner authority differs')
    from reliops.experiments.m2_successor_policy import authority
    authority(record['authority'])
    failure = json.loads(bound(record['failure']).read_bytes())
    need(failure['version'] == 'm2-prestartup-entry-failure-v1' and failure['plan'] == record['plan'] and
         failure['candidate'] == old['candidate'] and failure['qualification'] == record['qualification'] and
         failure['campaign'] == record['campaign'] == old['campaign_paths'][0] and
         failure['new_startups'] == failure['allocated_cells'] == 0 and failure['readiness_passed'] is True and
         failure['campaign_admitted'] is False and failure['stage_retired'] is False,
         'prestartup failed campaign binding')
    from m12_successor import sealed_inventory, batch_state
    seal = sealed_inventory(failure['run_inventory']); root = pathlib.Path(seal['root'])
    need(root == pathlib.Path(old['batch_root']).parent and
         {str(x.relative_to(root)) for x in root.rglob('*') if x.is_file()} == set(seal['files']) and
         not any(x.is_symlink() for x in root.rglob('*')), 'failed run membership changed')
    state = batch_state(old)
    need(state == failure['batch_state'] and state['closed'] and
         state['failure'] == 'management Gate A failed: TimeoutExpired' and
         not any(state[k] for k in ('campaigns', 'attempts', 'witnesses', 'pending_reset')),
         'prestartup failure contains a live campaign or allocation')
    campaign = pathlib.Path(record['campaign'])
    quarantine = json.loads(bound(failure['quarantine']).read_bytes())
    need(quarantine['reason'] == 'TimeoutExpired' and quarantine['resume_allowed'] is False and
         "timed out after 180 seconds" in bound(failure['failure_log']).read_text(),
         'original fixed-limit failure differs')
    need(not any((campaign / name).exists() for name in
         ('commands', 'startup.command.json', 'gate-a.json', 'READS_COMPLETE', 'power-proof', 'STOPPED')),
         'prestartup successor has startup or successful gate evidence')
    q = json.loads(bound(record['qualification']).read_bytes())
    need(q['plan'] == record['plan'] and q['candidate'] == old['candidate'] and q['passed'] is True and
         q['source_runtime_closure_verified'] is True and q['external_operational_dispatches'] == 0,
         'failed candidate was not qualified')
    for key in ('test_log', 'test_selection', 'source', 'wheel'): bound(q[key])
    from reliops.experiments.m12_stage import Stage
    snapshot = Stage(bound(failure['stage_snapshot']))
    try:
        snapshot.policy(historical=True); events = list(snapshot.events)
    finally: snapshot.close()
    held = stage is not None and pathlib.Path(stage.path)==pathlib.Path(old['m12']['stage_ledger'])
    current = stage if held else Stage(old['m12']['stage_ledger'])
    try:
        current.policy(historical=True)
        need(current.events[:len(events)] == events, 'failed stage prefix changed')
    finally:
        if not held:current.close()
    selected = [e for e in events if e.get('candidate') == old['candidate']]
    need(len([e for e in selected if e['event'] == 'm12_qualified' and e['evidence'] == record['qualification']]) == 1 and
         len([e for e in selected if e['event'] == 'm12_activation' and e['plan'] == record['plan']]) == 1 and
         [e['campaign'] for e in selected if e['event'] == 'm12_campaign'] == [record['campaign']] and
         not any(e['event'] in ('m12_start', 'm12_cell', 'm12_running_settled', 'm12_campaign_closed') for e in selected),
         'prestartup stage accounting differs')
    from task_budget import state as task_state
    task, _ = task_state(old)
    before = failure['task_state']
    need(task['activations'][:len(before['activations'])] == before['activations'] and
         before['activations'][-1]['candidate'] == old['candidate'] and
         before['activations'][-1]['plan_sha256'] == record['plan']['sha256'] and
         not any(e['activation'] == old['task_activation'] for e in task['starts']),
         'prestartup task activation/start differs')
    from reliops.agent.m2_accounting import M2Ledger
    from reliops.agent.m2_policy import authorization, price, charge
    model = M2Ledger(old['shared_a']['task_ledger'])
    try:
        first = model.events[0]; authorization(first['approval'], live=False); price(first['prices'], live=False)
        need(first['approval']['candidate'] == old['candidate'] and first['policy'] == old['shared_a']['policy'] and
             first['approval']['price_sha256'] == digest(first['prices']) == old['shared_a']['price_sha256'],
             'prestartup model policy differs')
        calls = [e for e in model.events if e['event'] == 'direct_dispatch_intent']
        settled = [e for e in model.events if e['event'] == 'shared_settlement']
        need(len(calls) == len(settled) == 2 and all(e['purpose'] == 'preflight' and e['campaign'] == 1 and
             Decimal(e['reserved_usd']) >= charge(first['prices']) for e in calls) and not model.pending() and
             model.events[-1]['event'] == 'shared_stop' and model.events[-1]['reason'] == 'management Gate A failure' and
             sum(e['event'] == 'shared_stop' for e in model.events) == 1 and
             any(e['event'] == 'direct_readiness' and e['reason'] == 'native_tool_roundtrip_verified' for e in model.events),
             'prestartup readiness did not succeed and settle exactly once')
        stage_holds = [e for e in selected if e['event'] == 'm12_model_hold']
        stage_settled = [e for e in events if e['event'] == 'm12_model_settled' and
                         e['invocation'] in {x['invocation'] for x in calls}]
        need({e['invocation'] for e in stage_holds} == {e['invocation'] for e in calls} ==
             {e['invocation'] for e in stage_settled} and len(stage_settled) == 2,
             'prestartup native stage join differs')
        for entry in settled:
            match, = [e for e in stage_settled if e['invocation'] == entry['invocation']]
            native, = [e for e in model.events if e['event']=='provider_result' and e['invocation']==entry['invocation']]
            need(Decimal(match['usd']) == Decimal(entry['gross_usd']) and
                 match['batch_ledger']==old['shared_a']['task_ledger'] and
                 match['settlement_sha256']==entry['sha256'] and match['native_sha256']==native['sha256'],
                 'prestartup settlement differs')
        commitment = str(sum((Decimal(e['gross_usd']) for e in settled), Decimal(0)))
    finally: model.close()
    reproduction = json.loads(bound(record['reproduction']).read_bytes())
    need(reproduction['failure'] == record['failure'] and reproduction['original_limit_seconds'] == 180 and
         reproduction['collection_limit_seconds'] == 170 and reproduction['command_limit_seconds'] == 30 and
         reproduction['external_dispatches'] == 0 and reproduction['historical_outcome_preserved'] is True and
         reproduction['corrected_complete_gate_seconds'] < 180,
         'prestartup correction lacks bounded composed qualification')
    for reference in references(reproduction): bound(reference)
    from m12_plan import ROOT, load
    need(reproduction['original_scope']['sha256']==old['closure'][str(ROOT/'scripts/p5/handoff_replay_scope.py')]['sha256'],
         'original replay reader identity differs')
    log=bound(reproduction['log']).read_text()
    measurements=[json.loads(line[line.index('{'):]) for line in log.splitlines()
                  if '{"complete_gate_seconds":' in line]
    need(len(measurements)==1 and '\nOK\n' in log and
         measurements[0]['complete_gate_seconds']==reproduction['corrected_complete_gate_seconds'] and
         measurements[0]['supervisor_limit_seconds']==180 and
         measurements[0]['maximum_native_collection_seconds']==170 and
         measurements[0]['mocked_native_reads']==22, 'composed gate evidence differs')
    for name,reference in reproduction['corrected_sources'].items():
        need(str(bound(reference))==str(ROOT/name), 'corrected source binding differs')
    try:load('failed_prestartup_m2_admission',ROOT/'scripts/m2/admit.py').aggregate(
        old['batch_root'],old['candidate'],old['owner'],old,partial=True)
    except ValueError as exc:need(str(exc)=='failed/incomplete attempt accounting','failed prestartup admission differs')
    else:raise ValueError('failed prestartup campaign was admitted')
    return {'version': VERSION, 'classification': CLASSIFICATION, 'previous_candidate': old['candidate'],
            'campaign': record['campaign'], 'predecessor_admitted': False, 'failed_audit_recertified': False,
            'new_startups': 0, 'allocated_cells': 0, 'native_readiness_requests': 2,
            'model_commitment_usd': commitment, 'original_failure_reproduced': True}


def verify(plan, previous):
    record = bind_plan(plan); result = predecessor(record)
    need(previous['candidate'] == result['previous_candidate'] and
         previous['plan_sha256'] == record['plan']['sha256'], 'prestartup successor is not the latest activation')
    from managed_lifecycle import handoff
    fresh = handoff(plan)[1]
    manifest = json.loads(bound(plan['managed_lifecycle']['handoff']).read_bytes())
    capture = json.loads(bound(manifest['collection_receipt']).read_bytes())
    failed = json.loads(bound(record['failure']).read_bytes())
    old_root=pathlib.Path(failed['campaign']).parent
    old_end=json.loads((old_root/'orchestration-01/campaign-result.json').read_bytes())['finished']
    collection=json.loads((bound(manifest['collection_receipt']).parent/'collection.json').read_bytes())
    need(capture['full'] and collection['started'] > old_end and capture['evaluated'] > old_end and fresh['eligible'] and
         time.time() >= fresh['earliest_successor_entry'], 'prestartup replacement requires fresh complete entry/cooldown')
    return result | {'fresh_handoff_verified': True}


def record_entry(stage, plan, result):
    """Discharge only the failed campaign's entry obligation, never admit it."""
    evidence = plan[FIELD]; record = json.loads(bound(evidence).read_bytes())
    expected=predecessor(record,stage=stage)|{'fresh_handoff_verified':True}
    need(stage.active(plan['candidate'], 'M2')['predecessor_closeout'] == evidence and
         result == expected and result['version'] == VERSION and result['fresh_handoff_verified'] and
         not result['predecessor_admitted'] and result['new_startups'] == 0,
         'prestartup entry disposition binding')
    need(not any(e['event'] == 'm12_failed_campaign_successor' and e['campaign'] == record['campaign']
                 for e in stage.events), 'prestartup successor reused')
    stage.append('m12_failed_campaign_successor', version=VERSION, candidate=plan['candidate'],
                 campaign=record['campaign'], evidence=evidence, verification_sha256=digest(result),
                 predecessor_admitted=False, historical_audit_recertified=False)


def admission_entry(plan, activation, stage):
    """Independently join the admitted plan to its exact failed-entry disposition."""
    record=bind_plan(plan);expected=predecessor(record,stage=stage)|{'fresh_handoff_verified':True}
    stage.policy(historical=True)
    active=[e for e in stage.events if e['event']=='m12_activation']
    need(active and active[-1]['candidate']==plan['candidate']==activation['candidate'] and
         active[-1]['plan']=={'path':activation['plan'],'sha256':activation['plan_sha256']} and
         active[-1]['predecessor_closeout']==plan[FIELD], 'admission successor activation differs')
    entries=[e for e in stage.events if e['event']=='m12_failed_campaign_successor' and
             e['candidate']==plan['candidate']]
    need(len(entries)==1 and entries[0]['version']==VERSION and
         entries[0]['campaign']==record['campaign'] and entries[0]['evidence']==plan[FIELD] and
         entries[0]['verification_sha256']==digest(expected) and
         entries[0]['predecessor_admitted'] is False and entries[0]['historical_audit_recertified'] is False,
         'admission successor proof differs')
