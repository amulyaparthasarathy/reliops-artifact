"""Versioned recovery, preserving exact P4 behavior/state/constraint semantics.

Selector support and the hidden healthy selector are not recovery inputs.
"""
from .p4_recovery import grade as common_grade

VERSION = 'p5-recovery-v1'


def grade(report, phase_events, gateway_events):
    result = common_grade(report, phase_events, gateway_events) | {'version': VERSION, 'common_rule_version': 'p4-recovery-v1'}
    if not result['verified_recovery']:
        return result
    try:
        from .p4_recovery import require, USERS
        http = report['final_http']
        expected = {kind+':'+user for kind in ('login', 'follower', 'followee', 'timeline', 'home') for user in USERS}
        require(set(http['read_outcomes']) == expected and all(v == 'complete' for v in http['read_outcomes'].values()),
                'fifteen independent reads not complete')
        for user in USERS:
            require(isinstance(http['home_timelines'][user], list), 'home timeline unavailable')
        intents = [e['data']['operation'] for e in phase_events if e['event'] == 'app_intent']
        for operation in intents:
            responses = [e['data']['response'] for e in phase_events if e['event'] == 'app_response' and
                         e['data']['op_id'] == operation['op_id']]
            require(len(responses) == 1 and responses[0].get('write_attempted') is True and
                    responses[0].get('write_uncertain') is False, 'phase write attempt not independently confirmed')
        return result
    except (ValueError, KeyError, TypeError) as exc:
        return result | {'disposition': 'failure', 'verified_recovery': False, 'reasons': [str(exc)]}
