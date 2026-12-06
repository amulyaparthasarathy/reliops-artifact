"""Two-layer re-entry after the retired M1/M2 stage. Never repairs old admission."""
import json
import pathlib
import time
from collections import Counter
from decimal import Decimal
from m12_plan import bound, need, digest
from reliops.experiments.m12_stage import Stage
from reliops.experiments.m2_successor_policy import authority, history

VERSION = 'm2-retired-stage-successor-v1'


def predecessor(record):
    need(record['version'] == VERSION, 'retired M2 successor version')
    authority(record['authority'])
    from m12_successor import sealed_inventory
    seal = sealed_inventory(record['inventory'])
    old = json.loads(bound(record['undispatched_plan']).read_bytes())
    failure = json.loads(bound(record['failure']).read_bytes())
    retirement = json.loads(bound(record['retirement']).read_bytes())
    for ref in (record['undispatched_plan'], record['failure'], record['retirement']):
        path = bound(ref)
        need(seal['files'][str(path.relative_to(seal['root']))]['sha256'] == ref['sha256'],
             'retired predecessor outside sealed inventory')
    need(retirement['stage_authority_retired'] is True and retirement['m2_complete'] is False and
         retirement['new_model_ledger_created'] is False and retirement['new_shutdown_claimed'] is False and
         retirement['failure'] == record['failure'] and retirement['stage_ledger'] == record['stage_ledger'],
         'retired stage disposition differs')
    need(failure['plan'] == record['undispatched_plan'] and failure['candidate'] == old['candidate'] and
         failure['activated'] is True and failure['error'] == 'prior campaign not safely closed' and
         all(failure[k] == 0 for k in ('new_campaign_reservations','new_cells','new_native_requests','new_startups')),
         'undispatched activation failure differs')
    need('prior campaign not safely closed' in bound(failure['failure_log']).read_text(),
         'campaign reservation failure log differs')
    q = json.loads(bound(failure['qualification']).read_bytes())
    need(q['passed'] is True and q['plan'] == record['undispatched_plan'] and
         q['candidate'] == old['candidate'] and q['source_runtime_closure_verified'] is True and
         q['external_operational_dispatches'] == 0, 'undispatched qualification differs')
    for key in ('test_log','test_selection','wheel','source'): bound(q[key])
    coordinator = json.loads(bound(failure['coordinator_result']).read_bytes())
    need(not pathlib.Path(old['shared_a']['task_ledger']).exists() and
         not any(pathlib.Path(p).exists() for p in old['campaign_paths']) and
         not list(pathlib.Path(old['batch_root']).glob('event-*.json')),
         'undispatched candidate has external allocation evidence')
    ledger = Stage(bound(record['stage_ledger']))
    try:
        ledger.policy(historical=True)
        events = ledger.events
        need(events[-1]['event'] == 'm12_retired' and events[-1]['evidence'] == record['failure'] and
             events[-1]['unused_execution_authority_retired'] is True, 'old stage is not retired')
        counts = Counter(e['event'] for e in events[:-1])
        need(dict(counts) == failure['stage_counts_before_retirement'], 'retired stage counts differ')
        activation = [e for e in events if e['event']=='m12_activation'][-1]
        qualification = [e for e in events if e['event']=='m12_qualified'][-1]
        need(activation['plan'] == record['undispatched_plan'] and activation['candidate'] == old['candidate'] and
             activation['predecessor_closeout'] == old['engineering_successor'] == record['failed_campaign'] and
             qualification['evidence'] == failure['qualification'] and qualification['ordinal'] == 8,
             'latest activation/qualification layer differs')
        need(not any(e.get('candidate') == old['candidate'] and e['event'] in
             ('m12_start','m12_campaign','m12_cell','m12_model_hold') for e in events), 'candidate eight dispatched')
        need({e['campaign'] for e in events if e['event']=='m12_start'} ==
             {e['campaign'] for e in events if e['event']=='m12_running_settled'} and
             {e['invocation'] for e in events if e['event']=='m12_model_hold'} ==
             {e['invocation'] for e in events if e['event']=='m12_model_settled'}, 'retired exposure unsettled')
        commitment=Decimal(events[0]['predecessor']['model_usd'])+sum(
            (Decimal(e['usd']) for e in events if e['event']=='m12_model_settled'),Decimal(0))
        need(commitment==Decimal('6.571988360'), 'retired cumulative model commitment differs')
    finally: ledger.close()
    from task_budget import state, audit
    task, _ = state(old); accounting = audit(old)
    need(len(task['activations']) == 8 and len(task['starts']) == len(task['settlements']) == 7 and
         task['activations'][-1]['plan_sha256'] == record['undispatched_plan']['sha256'] and
         accounting == failure['accounting'], 'retired task activation/accounting differs')
    from handoff_wait import verify_budget
    budget=verify_budget(old)
    need(budget=={'windows':13,'reserved_cli_reads':259,'dispatched_cli_reads':259},
         'retired handoff consumption differs')
    failed_record = json.loads(bound(record['failed_campaign']).read_bytes())
    # The old receipt names the then-current checkout files. Resolve only its
    # exact correction-source bytes from a sealed archive, without changing the
    # receipt or weakening any hash check. Other paths retain ordinary binding.
    from m12_plan import load, ROOT
    module = load('retired_m2_terminal_source_replay', ROOT/'scripts/p5/m2_terminal_successor.py')
    archived = record['historical_correction_sources']
    expected = {failed_record['correction'][k]['path']: failed_record['correction'][k]['sha256']
                for k in ('program','dispatcher')}
    need(set(archived)==set(expected), 'historical correction source membership differs')
    for name, ref in archived.items():
        need(ref['sha256']==expected[name], 'historical correction source hash differs')
        bound(ref)
    def historical_bound(ref):
        if ref['path'] in archived:
            need(ref['sha256']==expected[ref['path']], 'historical source reference differs')
            return bound(archived[ref['path']])
        return bound(ref)
    module.bound = historical_bound
    failed = module.predecessor(failed_record)
    need(failed['previous_candidate'] != old['candidate'] and failed['native_requests'] == 47 and
         len(failed['saved_individual_outcomes']) == 5 and failed['accounting']['cumulative_startups'] == 19 and
         failed['accounting']['running_seconds'] == accounting['running_seconds'], 'failed campaign layer differs')
    need(task['activations'][-1]['engineering_verification_sha256'] ==
         digest(failed | {'fresh_handoff_verified': True}), 'undispatched activation did not verify failed predecessor')
    h = history(json.loads(bound(record['history']).read_bytes()))
    need(h['anchors']['stage_ledger'] == record['stage_ledger'] and h['anchors']['retirement'] == record['retirement'] and
         h['startups'] == accounting['cumulative_startups'] and h['running_seconds'] == accounting['running_seconds'],
         'new history import differs')
    return {'version': VERSION, 'historical_stage_retired': True, 'undispatched_candidate': old['candidate'],
            'failed_campaign': failed, 'history': h, 'failed_audit_recertified': False,
            'new_stage_counters_imported': False, 'predecessor_admitted': False}


def bind_plan(plan):
    from m2_credential_ack import bind_plan as bind_acknowledgement
    bind_acknowledgement(plan)
    record = json.loads(bound(plan['engineering_successor']).read_bytes())
    need(record['version'] == VERSION and record['authority'] == plan['task_budget']['authority'] and
         record['history'] == plan['task_budget']['predecessor'], 'retired successor plan binding')
    old = json.loads(bound(record['undispatched_plan']).read_bytes())
    need(plan['candidate']!=old['candidate'], 'retired candidate cannot be reactivated')
    need(all(old['m2'][k] == plan['m2'][k] for k in ('m1','assignments','sources','order','lifecycle_route')) and
         old['m12']['write_contract'] == plan['m12']['write_contract'] and
         old['shared_a']['retired_witness'] == plan['shared_a']['retired_witness'] and
         old['terminal_publication_policy'] == plan['terminal_publication_policy'], 'M2 successor scientific compatibility')
    from reliops.agent.m2_policy import SUCCESSOR_POLICY
    expected = SUCCESSOR_POLICY | {'workload_estimate': old['shared_a']['policy']['workload_estimate']}
    need(plan['shared_a']['policy'] == expected, 'M2 successor changes model budget')
    compatibility=json.loads(bound(plan['m2']['compatibility']).read_bytes())
    expected_sources={
        'scripts/m12/controller.py','scripts/m12/evidence.py','scripts/m2/controller.py','scripts/m2/attempt.py',
        'src/reliops/agent/m2_protocol.py','src/reliops/agent/direct_profile.py','src/reliops/agent/protocol.py',
        'src/reliops/agent/relay.py','src/reliops/gateway/engine.py','src/reliops/gateway/p5_context.py',
        'src/reliops/evaluation/m2_trace.py','src/reliops/evaluation/p5_support_v2.py',
        'src/reliops/evaluation/delayed_write_recovery.py','src/reliops/environment/delayed_write.py',
        'src/reliops/environment/delayed_write_ledger.py','src/reliops/environment/terminal_store.py',
        'src/reliops/environment/write_retirement.py','src/reliops/environment/p6_reset.py'}
    from m12_plan import ROOT
    need(compatibility['version']=='m2-successor-scientific-compatibility-v1' and compatibility['verified'] is True and
         {x['path'] for x in compatibility['files']}==expected_sources and len(compatibility['files'])==18 and
         compatibility['m1_admission_sha256']==plan['m2']['m1']['admission']['sha256'] and
         compatibility['assignment_receipt_sha256']==plan['m2']['assignments']['sha256'] and
         compatibility['source_receipt_sha256']==plan['m2']['sources']['sha256'], 'M2 scientific compatibility receipt')
    for row in compatibility['files']:
        name=str(ROOT/row['path'])
        need(row['sha256']==old['closure'][name]['sha256']==digest(pathlib.Path(name).read_bytes()),
             'M2 scientific source identity changed')
    for ref in [plan['engineering_successor'], *record['historical_correction_sources'].values(),
                plan['m2']['compatibility'],
                *[v for v in record.values() if isinstance(v,dict) and 'path' in v]]:
        bound(ref)
        need(plan['closure'].get(ref['path'],{}).get('sha256') == ref['sha256'], 'retired successor outside closure')
    return old['shared_a']['retired_witness']


def handoff(manifest, *, allow_pending=False):
    record = json.loads(bound(manifest['engineering_successor']).read_bytes())
    need(manifest['version'] == VERSION, 'retired successor handoff version')
    verified = predecessor(record)
    failed = verified['failed_campaign']
    previous = json.loads(bound(record['failed_campaign']).read_bytes())
    old = json.loads(bound(previous['plan']).read_bytes()); campaign = pathlib.Path(previous['campaign'])
    from prospective_io import checked, read, transition, credential_evidence
    import prospective as v
    plan = dict(old)
    plan.update({k: manifest[k] for k in ('managed_lifecycle','task_budget','m12','handoff_history_calendar',
                                        'planning_start','planning_end')})
    from m2_credential_ack import FIELD
    if FIELD in manifest:plan[FIELD]=manifest[FIELD]
    plan['shared_a'] = dict(old['shared_a'], calendar=manifest['m12']['calendar'])
    plan['terminal_publication_policy'] = __import__('terminal_publication').PARENT_VERSION
    plan['prospective'] = dict(old['prospective'], audit=manifest['audit_policy'])
    from m12_plan import managed_contract
    managed_contract(plan)
    root = bound(manifest['collection_receipt']).parent; capture = checked(root,'capture.json')
    need(capture['full'] is True or allow_pending, 'fresh complete retired-stage entry required')
    from reliops.agent.shared_a_calendar import epoch, M2_SUCCESSOR_CALENDAR
    need(capture['evaluated'] >= epoch(M2_SUCCESSOR_CALENDAR['not_before']), 'entry predates successor authority')
    reader = lambda n: read(root,n)
    current = v.current_state(plan,reader,'Stopped')
    activity = v.activity(plan,reader,capture['evaluated'],prior=failed['baseline_event_hashes'],
        transitions=[transition(old,campaign,'start'),transition(old,campaign,'stop')],
        credential=credential_evidence(old,campaign),allow_pending=allow_pending)
    need(all(activity['event_hashes'].get(k)==h for k,h in failed['terminal_event_hashes'].items()),
         'retired-stage handoff lost historical events')
    reference = max(failed['power_verified_at'],reader('activity')['finished'],reader('node-activity')['finished'],
                    reader('collection')['finished'])
    return {'version':VERSION,'eligible':activity['audit_complete'],'state_valid':True,
        'activity_complete':activity['audit_complete'],'errors':[],'state':current,'activity':activity,
        'prior_startups':verified['history']['startups'],'prior_running_seconds':verified['history']['running_seconds'],
        'power_verified_at':failed['power_verified_at'],'cooldown_reference':reference,'earliest_successor_entry':reference+1800,
        'predecessor_admitted':False,'historical_stage_retired':True,'failed_audit_recertified':False,
        'historical_uncertainty_unchanged':True,'predecessor_verification_sha256':digest(verified)}


def verify(plan):
    from m2_credential_ack import require_fresh_entry
    require_fresh_entry(plan)
    bind_plan(plan)
    from managed_lifecycle import handoff as current_handoff
    # handoff() above executes the complete independent two-layer replay. Its
    # result is consumed in this call, not a reusable assertion across sessions.
    fresh = current_handoff(plan)[1]
    need(fresh['version']==VERSION and fresh['eligible'] and not fresh['failed_audit_recertified'] and
         fresh['historical_stage_retired'] and time.time()>=fresh['earliest_successor_entry'],
         'retired-stage successor fresh entry/cooldown')
    return {'version':VERSION,'predecessor_verification_sha256':fresh['predecessor_verification_sha256'],
            'historical_stage_retired':True,'failed_audit_recertified':False,'fresh_handoff_verified':True}
