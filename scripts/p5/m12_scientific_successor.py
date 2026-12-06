"""Read-only verification of an allocated-failure scientific predecessor.

This is deliberately separate from the preincident-defect reader. It cannot
admit the old cycle, finish its reset, restart its audit, or authorize dispatch.
"""
import json
import pathlib

from m12_plan import bound, digest, load, need, ROOT
from m12_successor import batch_state, sealed_inventory

VERSION = 'm12-allocated-scientific-successor-v1'
CLASSIFICATION = 'prospective_delayed_write_scientific_revision'


def predecessor(record):
    need(record['version'] == VERSION and record['classification'] == CLASSIFICATION,
         'allocated scientific successor version/classification required')
    authority = json.loads(bound(record['authority']).read_bytes())
    need(authority['version'] == 'm12-delayed-write-owner-transcription-v1' and
         authority['source'] == 'current user submission' and
         authority['exact_original_bytes_claimed'] is False and
         authority['amendment'] == {'activation_completions':1,'new_write_attempts':0,
             'post_query_bound':6,'protected_posts':4,'fresh_final_posts':1,
             'closure_required_through_retirement':True,'historical_admission_unchanged':True,
             'support_unchanged':True,'new_cash_envelope':False,'new_allowances':False},
         'prospective scientific authority differs')
    old_path = bound(record['plan']); old = json.loads(old_path.read_bytes())
    need(authority['predecessor_authority'] == old['task_budget']['authority'] and
         authority['policy'] == old['m12']['policy'] and authority['calendar'] == old['m12']['calendar'],
         'scientific authority continuity/limits differ')
    seal = sealed_inventory(record['inventory'])
    campaign = pathlib.Path(record['campaign']); cycle = pathlib.Path(record['cycle'])
    need(str(campaign) in old['campaign_paths'] and cycle.parent == campaign,
         'scientific predecessor campaign/cycle membership')
    for path in (old_path, cycle/'SHA256.json', campaign/'power-proof/power.json'):
        rel = str(path.relative_to(seal['root']))
        need(seal['files'][rel]['sha256'] == digest(path.read_bytes()), 'predecessor outside sealed inventory')
    need(record['power'] == {'path':str(campaign/'power-proof/power.json'),
                             'sha256':digest((campaign/'power-proof/power.json').read_bytes())},
         'original power receipt differs')
    state = batch_state(old)
    need(state['closed'] and len(state['attempts']) == 1 and not state['witnesses'] and
         state['pending_reset'] is None and state['attempts'][0] ==
         {'mechanism':'selector','root':str(cycle),'campaign':1,'disposition':'terminal'},
         'allocated predecessor failure changed')
    diagnosis = load('scientific_failed_cycle_diagnosis', ROOT/'scripts/m1/diagnose.py').diagnose(cycle, old_path)
    need(diagnosis['new_post_count'] == 2 and diagnosis['activation_write_later_present'] and
         diagnosis['initial_absence_captures'] == 3 and not diagnosis['cycle_admitted'] and
         diagnosis['independent_first_repair_support'] == 'supported', 'failed-cycle evidence differs')
    need(not (cycle/'recovery.json').exists() and not (cycle/'report.json').exists(),
         'predecessor missing final grade was rewritten')
    local = json.loads((cycle/'reset-local.json').read_bytes())
    from attempt import common
    need(local['shared_state_unchanged'] is False and
         all(local[k] is True for k in common.LOCAL if k != 'shared_state_unchanged') and
         not (cycle/'runtime').exists() and not (cycle/'reset-successor.json').exists(),
         'predecessor cleanup/reset gap changed')
    admission = load('scientific_predecessor_admission', ROOT/'scripts/p5/admit.py')
    try:
        admission.aggregate(old['batch_root'],old['candidate'],old['owner'],old)
    except ValueError as exc:
        need(str(exc) == 'failed/incomplete attempt accounting', 'original admission failure differs')
    else:
        raise ValueError('failed predecessor unexpectedly admitted')
    from prospective_stop import verify_power_only
    from task_budget import audit, state as task_state
    power = verify_power_only(campaign)
    counts = audit(old); task, _ = task_state(old)
    settlement = task['settlements'][str(campaign)]
    need(power['candidate'] == old['candidate'] and
         settlement['running_seconds'] > 0, 'original shutdown/settlement missing')
    return {'version':VERSION,'predecessor_admitted':False,'failed_audit_recertified':False,
            'prior_reset_completed':False,'prior_final_grade_missing':True,
            'original_admission_failure_reproduced':True,'classification':CLASSIFICATION,
            'previous_candidate':old['candidate'],'original_power':record['power'],
            'power_verified_at':power['completed_local'],'accounting':counts,
            'settlement':settlement,'diagnosis':diagnosis}


def verify(plan, previous, record):
    result = predecessor(record)
    old_path = bound(record['plan'])
    need(str(old_path) == previous['plan'] and digest(old_path.read_bytes()) == previous['plan_sha256'] and
         result['previous_candidate'] != plan['candidate'], 'scientific successor candidate/ordinal differs')
    # A fresh handoff has its own reader and must explicitly carry this failure.
    # No successful-previous-reset argument is synthesized from a healthy fixture.
    from managed_lifecycle import handoff
    fresh = handoff(plan)[1]
    need(fresh['version'] == VERSION and fresh['eligible'] is True and
         fresh['predecessor_admitted'] is False and fresh['prior_reset_completed'] is False and
         fresh['failed_audit_recertified'] is False and
         fresh['predecessor_verification_sha256'] == digest(result) and
         fresh['prior_startups'] == result['accounting']['cumulative_startups'] and
         fresh['prior_running_seconds'] == result['accounting']['running_seconds'],
         'fresh allocated-failure handoff binding missing')
    import time
    need(time.time() >= fresh['earliest_successor_entry'], 'original successor cooldown incomplete')
    return result | {'fresh_handoff_verified':True}


def handoff(manifest, *, allow_pending=False):
    """Reuse the finite native continuity reader after verifying this failure.

    A fresh stopped-state capture and new healthy fixture establish present
    readiness only. The old reset and both original audits remain incomplete.
    """
    record=json.loads(bound(manifest['scientific_successor']).read_bytes())
    need(manifest['version']==VERSION and manifest['failed_plan']==record['plan'] and
         manifest['failed_inventory']==record['inventory'] and
         manifest['failed_campaign']==record['campaign'], 'scientific handoff predecessor binding')
    verified=predecessor(record)
    from m12_successor import handoff as finite_handoff
    result=finite_handoff(manifest,allow_pending=allow_pending)
    need(result['prior_startups']==verified['accounting']['cumulative_startups'] and
         result['prior_running_seconds']==verified['accounting']['running_seconds'] and
         result['power_verified_at']==verified['power_verified_at'], 'scientific handoff accounting/power differs')
    return result|{'prior_reset_completed':False,'predecessor_verification_sha256':digest(verified)}
