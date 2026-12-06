"""Bounded M1/M2 re-entry; failed audits remain failed, clocks never restart."""
import json
import pathlib
import types
import time
from m12_plan import bound, need, digest
from prospective_io import checked, read, transition, credential_evidence
import prospective as v


def batch_state(plan):
    from campaign_audit import for_plan
    initial, advance = for_plan(plan)
    state = initial(plan['candidate'], plan['owner'], True); previous = '0'*64
    for i, path in enumerate(sorted(pathlib.Path(plan['batch_root']).glob('event-*.json')), 1):
        e = json.loads(path.read_bytes())
        need(e['sequence'] == i and e['previous'] == previous and
             digest({k: x for k, x in e.items() if k != 'sha256'}) == e['sha256'], 'predecessor batch chain')
        state = advance(state, e['action'], clock=e['clock'], **e['data'])
        need(state == e['state'], 'predecessor batch replay'); previous = e['sha256']
    return state


def sealed_inventory(ref):
    value = json.loads(bound(ref).read_bytes()); root = pathlib.Path(value['root'])
    for rel, record in value['files'].items():
        path = root / rel
        need(not pathlib.Path(rel).is_absolute() and '..' not in pathlib.Path(rel).parts and
             not path.is_symlink() and digest(path.read_bytes()) == record['sha256'], 'predecessor evidence seal changed')
    return value


def predecessor(manifest):
    old_path = bound(manifest['failed_plan']); old = json.loads(old_path.read_bytes())
    sealed_inventory(manifest['failed_inventory'])
    campaign = pathlib.Path(manifest['failed_campaign'])
    need(str(campaign) in old['campaign_paths'], 'failed campaign membership')
    state = batch_state(old)
    need(state['closed'] and not state['pending_reset'] and all(w['cleaned'] for w in state['witnesses']),
         'failed predecessor not closed/reset')
    from task_budget import audit
    counts = audit(old)
    from prospective_stop import verify_power_only
    power = verify_power_only(campaign)
    need(power['candidate'] == old['candidate'], 'predecessor power candidate')
    # Recompute the baseline and both native lifecycle transitions. An incomplete
    # terminal audit is retained; this is not admission of the failed campaign.
    from managed_lifecycle import handoff
    before = handoff(old)[1]['activity']['event_hashes']
    base = checked(campaign, 'prospective-baseline.json')
    activity = v.activity(old, lambda n: read(campaign,n), base['evaluated'], prior=before)
    need(activity == base['activity'], 'failed baseline replay differs')
    return old, campaign, state, counts, power, activity['event_hashes']


def handoff(manifest, *, allow_pending=False):
    old, campaign, state, counts, power, prior = predecessor(manifest)
    plan = dict(old)
    plan.update({k: manifest[k] for k in ('managed_lifecycle','task_budget','m12','handoff_history_calendar')})
    plan['prospective'] = dict(old['prospective'], audit=manifest['audit_policy'])
    from m12_plan import managed_contract
    managed_contract(plan)
    root = bound(manifest['collection_receipt']).parent; capture = checked(root,'capture.json')
    need(capture['full'] is True or allow_pending, 'fresh complete successor entry required')
    reader = lambda n: read(root,n)
    current = v.current_state(plan,reader,'Stopped')
    if 'reentry_acknowledgement' in manifest:
        from m12_reentry_ack import acknowledge
        extra = acknowledge(manifest,plan,reader,capture['evaluated'],power['completed_local'])
        need(not set(extra) & set(prior), 'new acknowledgement already in predecessor baseline')
        prior = prior | extra
    # Keep predecessor identity when validating its exact native start/stop.
    activity = v.activity(plan,reader,capture['evaluated'],prior=prior,
             transitions=[transition(old,campaign,'start'),transition(old,campaign,'stop')],
             credential=credential_evidence(old,campaign),allow_pending=allow_pending)
    terminal = checked(campaign/'prospective-terminal','phase.json')
    need(all(activity['event_hashes'].get(k)==h for k,h in terminal['activity']['event_hashes'].items()),
         'successor lost failed terminal history')
    reference = max(power['completed_local'],reader('activity')['finished'],reader('node-activity')['finished'],reader('collection')['finished'])
    return {'version':manifest['version'],'eligible':activity['audit_complete'],'state_valid':True,
            'activity_complete':activity['audit_complete'],'errors':[],'state':current,'activity':activity,
            'prior_startups':counts['cumulative_startups'],'prior_running_seconds':counts['running_seconds'],
            'power_verified_at':power['completed_local'],'cooldown_reference':reference,
            'earliest_successor_entry':reference+1800,'predecessor_admitted':False,
            'failed_audit_recertified':False,'historical_uncertainty_unchanged':True}


def verify(plan, previous, record):
    need(record is not None and record['classification']=='trusted_preincident_defect', 'successor defect record required')
    old_path = bound(record['plan']); old = json.loads(old_path.read_bytes())
    need(str(old_path)==previous['plan'] and digest(old_path.read_bytes())==previous['plan_sha256'] and
         old['candidate']!=plan['candidate'], 'successor predecessor/candidate')
    state = batch_state(old)
    need(state['closed'] and not state['attempts'] and not state['witnesses'] and not state['pending_reset'],
         'preincident defect must precede any target allocation')
    failure = json.loads(bound(record['failure']).read_bytes())
    need(failure['reason']=='startup pending effect is not publication-only', 'unreproduced failure class')
    campaign = pathlib.Path(record['campaign'])
    base = checked(campaign,'prospective-baseline.json')
    observed = campaign/'startup-publication/poll-0480'; initial = campaign/'startup-publication/initial'
    replay = v.activity(old,lambda n:read(observed if n in ('activity','node-activity') else initial,n),
        read(observed,'evaluation-time')['epoch'],transitions=[transition(old,campaign,'start')],
        prior=base['activity']['event_hashes'],allow_pending=True,credential=credential_evidence(old,campaign),credential_required=True)
    source=bound(record['original_wait_reader'])
    need(digest(source.read_bytes())==old['closure'][str(pathlib.Path(__file__).parent/'publication_wait.py')]['sha256'], 'frozen wait reader')
    module=types.ModuleType('m12_original_wait');module.__file__=str(source)
    exec(compile(source.read_bytes(),str(source),'exec'),module.__dict__)
    try:module.pending_only(old,replay)
    except ValueError as exc:need(str(exc)==failure['reason'],'frozen failure differs')
    else:raise ValueError('original startup defect did not reproduce')
    from publication_wait import pending_only
    need(pending_only(old,replay) and not replay['audit_complete'], 'correction must wait, not admit')
    from managed_lifecycle import handoff as current_handoff
    result=current_handoff(plan)[1]
    need(result['eligible'] and not result['failed_audit_recertified'] and time.time()>=result['earliest_successor_entry'], 'successor fresh entry/cooldown')
    from task_budget import audit
    counts=audit(old)
    return {'previous_candidate':old['candidate'],'classification':record['classification'],
            'original_failure_reproduced':True,'old_audit_still_failed':True,
            'independent_predecessor_accounting':counts,'fresh_handoff_verified':True}
