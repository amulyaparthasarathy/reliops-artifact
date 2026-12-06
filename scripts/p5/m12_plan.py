"""Prospective M1/M2 authority joins on the existing laboratory/lifecycle code."""
import importlib.util
import json
import pathlib
import time
from reliops.gateway.contract import digest
from reliops.experiments.m12_stage import POLICY, AMENDED_POLICY, Stage, need
from reliops.agent.shared_a_calendar import RESEARCH_CALENDAR, epoch, remaining

ROOT = pathlib.Path(__file__).resolve().parents[2]
VERSION = 'm1-m2-task-budget-v1'
AMENDED_VERSION = 'm1-m2-task-budget-v2'


def bound(ref):
    path = pathlib.Path(ref['path'])
    need(path.is_absolute() and not path.is_symlink() and digest(path.read_bytes()) == ref['sha256'], 'M1/M2 artifact binding')
    return path


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def calendar(plan):
    c = plan['m12']['calendar']
    if plan['task_budget']['version'] in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from reliops.experiments.m2_recovery_policy import CALENDAR
        if plan['task_budget']['version']=='m2-doc-completion-task-budget-v1':
            from reliops.experiments.m2_completion_policy import CALENDAR
        need(c==CALENDAR,'M2 recovery calendar')
        return c|{'planning_end_epoch':epoch(c['planning_end'])}
    if plan['task_budget']['version']=='m2-doc-task-budget-v1':
        from reliops.experiments.m2_doc_policy import CALENDAR
        need(c==CALENDAR,'M2-DOC calendar')
        return c|{'planning_end_epoch':epoch(c['planning_end'])}
    from reliops.agent.shared_a_calendar import M2_SUCCESSOR_CALENDAR
    expected = M2_SUCCESSOR_CALENDAR if plan['task_budget']['version']=='m2-successor-task-budget-v1' else RESEARCH_CALENDAR
    need(c == expected and plan['planning_start'] == epoch(c['planning_start']) and
         plan['planning_end'] == epoch(c['planning_end']), 'M1/M2 absolute calendar')
    return c | {'planning_end_epoch': epoch(c['planning_end'])}


def task_contract(plan):
    if plan['task_budget']['version'] in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_contract import task_contract as recovery
        return recovery(plan)
    if plan['task_budget']['version']=='m2-doc-task-budget-v1':
        from m2_doc_contract import task_contract as documented
        return documented(plan)
    if plan['task_budget']['version']=='m2-successor-task-budget-v1':
        from m2_successor_contract import task_contract as successor
        return successor(plan)
    c = plan['task_budget']
    amended = c['version'] == AMENDED_VERSION
    policy = AMENDED_POLICY if amended else POLICY
    need(c['version'] in (VERSION, AMENDED_VERSION) and plan['m12']['policy'] == policy and
         (c['maximum_activations'], c['maximum_additional_startups'], c['maximum_replacements']) == ((8, 16, 7) if amended else (3, 8, 2)),
         'M1/M2 task ceilings')
    need(c['authority'] == plan['managed_lifecycle']['authority'], 'M1/M2 authority differs')
    authority = json.loads(bound(c['authority']).read_bytes())
    need(authority['version'] == ('m1-m2-owner-amendment-v2' if amended else 'm1-m2-owner-transcription-v1') and authority['policy'] == policy and
         authority['source'] == 'current user submission' and authority['exact_original_bytes_claimed'] is False,
         'M1/M2 submission transcription')
    predecessor = json.loads(bound(c['predecessor']).read_bytes())
    need(predecessor['authority_retired'] is True and predecessor['startups'] == c['prior_startups'] and
         predecessor['running_seconds'] == c['prior_running_seconds'] and
         predecessor['model_usd'] == plan['m12']['prior_model_commitment_usd'], 'M1/M2 predecessor accounting')
    for ref in predecessor['anchors'].values():
        bound(ref)
    need(pathlib.Path(c['root']).is_absolute(), 'M1/M2 private task root')
    if amended:
        need(authority['audit_policy'] == __import__('m12_audit').POLICY, 'audit amendment authority')
        bound(c['predecessor_task_plan']); bound(c['predecessor_task_inventory'])
    calendar(plan)
    return c


def managed_contract(plan):
    if plan['task_budget']['version'] in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_contract import managed_contract as recovery
        return recovery(plan)
    if plan['managed_lifecycle']['version']=='m2-doc-managed-lifecycle-v1':
        from m2_doc_contract import managed_contract as documented
        return documented(plan)
    if plan['managed_lifecycle']['version']=='m2-successor-managed-lifecycle-v1':
        from m2_successor_contract import managed_contract as successor
        return successor(plan)
    task_contract(plan)
    r = plan['managed_lifecycle']; c = plan['task_budget']
    need(r['version'] == 'm1-m2-managed-lifecycle-v1' and
         (r['prior_startups'], r['additional_startups'], r['cumulative_startups']) ==
         ((r['prior_startups'], c['prior_startups'] + 16 - r['prior_startups'], c['prior_startups'] + 16)
          if c['version'] == AMENDED_VERSION else (c['prior_startups'], 8, c['prior_startups'] + 8)) and
         r['delegation_and_transient_limits_accepted'] is True and
         r['fallback_seconds_per_campaign'] == 1800 and r['aggregate_ceiling_usd'] == 400 and
         r['transient_public_ip_name'] == 'aks-managed-temp-outbound-ip', 'M1/M2 managed limits')
    need(c['prior_startups'] <= r['prior_startups'] < c['prior_startups'] + c['maximum_additional_startups'], 'managed startup carry')
    return r


def m1_initial(candidate, owner, audit=False):
    from campaign_audit import initial
    from reliops.environment.p5_campaign import M1_VERSION
    return initial(candidate, owner, audit) | {'version': M1_VERSION}



def m1_initial_v2(candidate, owner, audit=False):
    from reliops.environment.p5_campaign import M1_AMENDED_VERSION
    from m12_audit import VERSION as AUDIT_VERSION
    result = m1_initial(candidate, owner, audit) | {'version': M1_AMENDED_VERSION}
    if audit: result['audit_version'] = AUDIT_VERSION
    return result


def predecessor_task_state(plan, at=None):
    """Independently replay and bind the complete immutable predecessor ledger."""
    from task_budget import state
    c = task_contract(plan)
    old = json.loads(bound(c['predecessor_task_plan']).read_bytes())
    inventory = json.loads(bound(c['predecessor_task_inventory']).read_bytes())
    root = pathlib.Path(old['task_budget']['root'])
    files = {p.name: digest(p.read_bytes()) for p in root.glob('event-*.json')}
    need(inventory['root'] == str(root) and inventory['files'] == files, 'immutable task predecessor prefix')
    result, _ = state(old, at=at)
    need(all(x['campaign'] in result['settlements'] for x in result['starts']), 'unsettled predecessor exposure')
    return result

def verify_handoff(manifest, *, allow_pending=False):
    """Regrade sealed P7 predecessor and the new bounded capture, with no I/O dispatch."""
    from prospective_io import checked, read
    from prospective_stop import verify_power_only
    import prospective
    old_path = bound(manifest['admitted_plan']); old = json.loads(old_path.read_bytes())
    complete = json.loads(bound(manifest['task_complete']).read_bytes())
    need(complete['execution_authority_ended'] is True and
         complete['candidate'] == old['candidate'] == '839f8aa77dd1f8fd846e0184cf75f5aba355436c657e26c94248f8c028667201',
         'M1/M2 retired P7 predecessor')
    seal = json.loads(bound(manifest['predecessor_seal']).read_bytes())
    inventory_path = bound(manifest['predecessor_inventory'])
    need(digest(inventory_path.read_bytes()) == seal['inventory_sha256'], 'P7 inventory seal')
    for name, value in json.loads(inventory_path.read_bytes())['files'].items():
        need(digest((inventory_path.parent / name).read_bytes()) == value['sha256'], 'P7 sealed evidence changed')
    admit = load('m12_p7_predecessor_admit', ROOT / 'scripts/p7/admit.py')
    result = admit.aggregate(pathlib.Path(old['batch_root']), old['candidate'], old['owner'], old)
    need(result == complete['admission'], 'P7 independent regrade differs')
    state = json.loads(sorted(pathlib.Path(old['batch_root']).glob('event-*.json'))[-1].read_bytes())['state']
    final = state['campaigns'][-1]
    audits = [pathlib.Path(n) for n in final['audit_evidence'] if n.endswith('/audit.json')]
    need(len(audits) == 1, 'P7 final audit ambiguous')
    prior = json.loads(audits[0].read_bytes())['activity']['event_hashes']
    plan = dict(old)
    plan.pop('p7'); plan.pop('shared_a')
    for key in ('managed_lifecycle', 'task_budget', 'm12', 'handoff_history_calendar'):
        plan[key] = manifest[key]
    managed_contract(plan)
    root = bound(manifest['collection_receipt']).parent
    capture = checked(root, 'capture.json')
    need(capture['full'] is True and capture['experimental_gate'] is False, 'fresh full capture required')
    current = prospective.current_state(plan, lambda n: read(root, n), 'Stopped')
    activity = prospective.activity(plan, lambda n: read(root, n), capture['evaluated'], prior=prior,
                                    allow_pending=allow_pending)
    predecessor = json.loads(bound(plan['task_budget']['predecessor']).read_bytes())
    power = verify_power_only(pathlib.Path(old['campaign_paths'][len(state['campaigns']) - 1]))
    reference = max(power['completed_local'], read(root, 'activity')['finished'],
                    read(root, 'node-activity')['finished'], read(root, 'collection')['finished'])
    return {'version': manifest['version'], 'eligible': activity['audit_complete'], 'state_valid': True,
            'activity_complete': activity['audit_complete'], 'errors': [], 'state': current, 'activity': activity,
            'prior_startups': predecessor['startups'], 'prior_running_seconds': predecessor['running_seconds'],
            'power_verified_at': power['completed_local'], 'cooldown_reference': reference,
            'earliest_successor_entry': reference + 1800, 'predecessor_admitted': True,
            'predecessor_authority_retired': True, 'historical_uncertainty_unchanged': True}


def validate_m1(plan, *, live=True):
    need(plan['version'] == 'p5-execution-plan-v7' and plan['m1']['version'] == 'm1-target-admission-v1' and
         'p7' not in plan and 'shared_a' not in plan, 'separate M1 plan required')
    task_contract(plan); managed_contract(plan)
    from m12_delayed_plan import enabled, validate as delayed_contract
    if enabled(plan): delayed_contract(plan)
    if 'failed_closeout_audit' in plan['m1']:
        from campaign_audit import FAILED_CLOSEOUT
        need(plan['task_budget']['version']==AMENDED_VERSION and
             plan['m1']['failed_closeout_audit']==FAILED_CLOSEOUT,
             'unknown failed-closeout policy')
    need(len(plan['namespaces']) == 6 and len(plan['witness_namespaces']) == len(plan['campaign_paths']) == (16 if plan['task_budget']['version'] == AMENDED_VERSION else 8) and
         len(set(plan['namespaces'] + plan['witness_namespaces'])) == 6 + len(plan['campaign_paths']), 'M1 finite slots')
    import re
    need(all(re.fullmatch('reliops-p4-[0-9a-f]{20}', n) for n in plan['namespaces'] + plan['witness_namespaces']), 'opaque namespaces')
    need(plan['m1']['order'] == ['selector'] * 3 + ['numeric'] * 3 and
         plan['m1']['setup_reservation_seconds'] == 4155 and plan['m1']['activation_reservation_seconds'] == 2955,
         'M1 frozen cycles/lifecycle reserves')
    need(plan['model_dispatches'] == 0 and plan['billing_query'] is False and
         plan['campaign_seconds'] == 7200 and plan['admissions_seconds'] == 5400, 'M1 execution envelope')
    from reliops.gateway.kube import P5_WORKLOAD_RAW_LIMIT
    need(plan['workload_transport'] == {'version': 'p5-workload-transport-v2',
         'inventory_raw_bytes': P5_WORKLOAD_RAW_LIMIT, 'other_raw_bytes': 262144}, 'common workload transport')
    from startup_inputs import validate
    from publication_policy import contract
    validate(plan); contract(plan)
    from reliops.environment.p4_protocol import Scenario as Numeric
    from reliops.environment.p5_protocol import Scenario as Selector
    targets = [Selector.model_validate(json.loads(pathlib.Path(plan['selector_scenario']).read_bytes())),
               Numeric.model_validate(json.loads(pathlib.Path(plan['numeric_scenario']).read_bytes()))]
    need(len({x.scenario_id for x in targets}) == 2 and all(x.split == 'development' for x in targets), 'M1 targets')
    import supervisor
    supervisor.verify_closure(plan)
    for p in (ROOT / 'scripts/m1').glob('*.py'):
        need(plan['closure'].get(str(p), {}).get('sha256') == digest(p.read_bytes()), 'M1 entrypoint outside closure')
    if live:
        audit_capacity(plan)
        need(plan['owner_approved'] is True and plan['no_active_operator_or_experiment'] is True and
             plan['local_shared_session_records_verified'] is True, 'M1 live entry prerequisites')
        remaining(plan['m12']['calendar'], 'campaign')
        from managed_lifecycle import handoff
        need(time.time() >= handoff(plan)[1]['earliest_successor_entry'], 'M1 entry cooldown')
        import readiness_policy
        readiness_policy.forecast(plan, now=time.time())
    return plan['m1']


def audit_capacity(plan):
    """Reject a known impossible audit before another activation or campaign.

    This checks saved complete entry pages, not a prediction that future history
    will fit. The selected version supplies the prospective page/read limits;
    historical plans retain their original policy.
    """
    from prospective_io import checked, read
    manifest = json.loads(bound(plan['managed_lifecycle']['handoff']).read_bytes())
    root = bound(manifest['collection_receipt']).parent
    from m12_audit import completion,entry_capacity
    recovery=completion(plan) or plan['task_budget']['version']=='m2-doc-recovery-task-budget-v1'
    capture = checked(root, 'COLLECTION.json' if recovery else 'capture.json')
    need(capture['collection_complete' if recovery else 'full'] is True, 'audit-capacity check needs complete entry history')
    if completion(plan):
        return entry_capacity(plan, lambda name:read(root,name),
                              initial_handoff=capture.get('version')=='m2-doc-completion-prequalification-v1')
    pages = {name: read(root, name)['pages'] for name in ('activity', 'node-activity')}
    need(all(rows and not rows[-1]['body'].get('nextLink') for rows in pages.values()),
         'audit-capacity entry history incomplete')
    counts = {name: len(rows) for name, rows in pages.items()}
    from m12_audit import enabled,capacity
    if enabled(plan): return capacity(plan, counts)
    need(all(value <= 2 for value in counts.values()),
         'current full history exceeds unchanged two-page audit stream limit')
    need(sum(counts.values()) + 2 <= 6, 'current full history exceeds six-read audit round')
    return {'entry_pages': counts, 'minimum_cli_reads': sum(counts.values()) + 2,
            'future_history_fit_guaranteed': False, 'audit_limits_changed': False}


def activate(plan, path, replacement_record=None):
    import task_budget as task
    validate_m1(plan)
    from m1_production import verify_receipt
    qualification = verify_receipt(plan, path)
    remaining(plan['m12']['calendar'], 'activate')
    with task.locked(plan):
        state, _ = task.state(plan)
        ordinal = len(state['activations']) + 1
        need(plan['task_activation'] == ordinal, 'M1 activation ordinal')
        verified = None
        if state['activations']:
            if plan.get('engineering_successor'):
                record=json.loads(bound(plan['engineering_successor']).read_bytes())
                if record['version']=='m12-terminal-publication-successor-v1':
                    from m12_terminal_successor import verify
                elif record['version']=='m12-result-publication-successor-v1':
                    from m12_result_successor import verify
                else:
                    from m12_engineering_successor import verify
            elif plan['m12'].get('write_contract'):
                from m12_scientific_successor import verify
            else:
                from m12_successor import verify
            verified = verify(plan, state['activations'][-1], replacement_record)
        else: need(ordinal == 1, 'M1 first activation ordinal')
        ledger = Stage(plan['m12']['stage_ledger'])
        try:
            ledger.activate(plan['candidate'], 'M1', {'path': str(path), 'sha256': digest(path.read_bytes())}, predecessor_closeout=verified)
        finally:
            ledger.close()
        task.append(plan, 'activate', {'ordinal': ordinal, 'plan': str(path), 'plan_sha256': digest(path.read_bytes()),
                    'candidate': plan['candidate'], 'batch': plan['batch_root'], 'campaigns': plan['campaign_paths'],
                    'replacement_verified': bool(verified), 'replacement_record': replacement_record, 'production_qualification': qualification})


def reserve_start(plan, path, campaign):
    ledger = Stage(plan['m12']['stage_ledger'])
    try:
        ledger.start(plan['candidate'], campaign, {'normal_seconds': 7200, 'fallback_seconds': 1800,
                    'plan_sha256': digest(path.read_bytes()), 'reserved_at': time.time()})
    finally:
        ledger.close()


def settle_stage(plan, campaign, seconds, ended, receipt, kind):
    ledger = Stage(plan['m12']['stage_ledger'])
    try:
        need(any(e['event'] == 'm12_start' and e['campaign'] == str(campaign) for e in ledger.events), 'M1/M2 startup missing')
        need(not any(e['event'] == 'm12_running_settled' and e['campaign'] == str(campaign) for e in ledger.events), 'duplicate running settlement')
        ledger.append('m12_running_settled', campaign=str(campaign), running_seconds=seconds, stopped_at=ended,
                      proof={'path': str(receipt), 'sha256': digest(receipt.read_bytes())}, kind=kind)
    finally:
        ledger.close()
