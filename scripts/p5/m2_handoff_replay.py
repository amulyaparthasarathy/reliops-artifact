"""Byte-bound historical replay, independently checked before qualification.

This receipt contains no current-state claim. Gate A still collects and grades
its fresh complete native observations. The live scope rechecks every executable
closure and sealed predecessor byte before using the qualified historical result.
"""
import json
from m12_plan import bound, need, digest

VERSION = 'm2-qualified-historical-replay-v1'
FIELD = 'm2_historical_replay'
SCOPE = 'm2-qualified-handoff-scope-v1'


def binding(plan):
    return {key: plan[key] for key in ('version', 'managed_lifecycle', 'task_budget',
        'm12', 'm2_activity_acknowledgement', 'startup_inputs', 'retained_namespace_uids')}


def read(plan):
    need(plan.get('handoff_replay_policy') == SCOPE and
         plan['task_budget']['version'] == 'm2-successor-task-budget-v1',
         'qualified historical replay requires the M2-only successor')
    reference = plan[FIELD]
    need(plan['closure'].get(reference['path'], {}).get('sha256') == reference['sha256'],
         'historical replay outside closure')
    record = json.loads(bound(reference).read_bytes())
    original = json.loads(bound(record['verification_plan']).read_bytes())
    need(record['version'] == VERSION and record['external_dispatches'] == 0 and
         record['historical_audits_recertified'] is False and
         record['binding_sha256'] == digest(binding(plan)) == digest(binding(original)),
         'historical replay input binding differs')
    need(plan['closure'].get(record['verification_plan']['path'], {}).get('sha256') ==
         record['verification_plan']['sha256'], 'historical replay verification plan outside closure')
    result = record['result']
    need(isinstance(result, list) and len(result) == 2 and result[1]['eligible'] is True and
         result[1]['failed_audit_recertified'] is False,
         'historical replay does not establish eligible predecessor evidence')
    return result


def independently_verify(plan):
    """Run the unchanged complete reader; never accept the receipt on assertion."""
    from managed_lifecycle import handoff
    saved = read(plan)
    actual = handoff(plan)
    need(digest(saved) == digest(actual), 'independent historical replay differs')
    return actual
