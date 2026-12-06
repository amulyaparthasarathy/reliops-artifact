"""Shared A independently measured outcomes; adverse results remain data."""
from .p6_recovery import grade as base_grade
from .p4_recovery import require


def grade(report, phases, journal):
    result = base_grade(report, phases, journal) | {'version':'shared-a-recovery-v2',
                                                   'common_rule_version':'p6-recovery-v1'}
    if not result['measurements_complete']: return result
    try:
        validate_timing(report)
        for event in phases:
            if event['event'] != 'app_intent': continue
            operation = event['data']['operation']
            responses = [e['data'].get('response') for e in phases if e['event']=='app_response'
                         and e['data']['op_id']==operation['op_id']]
            require(len(responses)==1 and isinstance(responses[0],dict) and
                    responses[0].get('write_attempted') is True and responses[0].get('write_uncertain') is False,
                    'phase write attempt not independently confirmed')
        if report['termination']=='timeout':
            return result | {'verified_recovery':False,'disposition':'measured_failure',
                             'reasons':result['reasons']+['actor timeout under shared-A termination policy']}
        return result
    except (ValueError,KeyError,TypeError) as exc:
        return result | {'verified_recovery':False,'measurements_complete':False,
                         'disposition':'ungradable','reasons':result['reasons']+[str(exc)]}


def validate_timing(report):
    """Active interval ends at the enforced cutoff; retain observed wall overrun.

    Cleanup/termination grace is separate. Never reset the actor's ledger clock.
    """
    import math
    t=report['actor_timing']
    require(t['version']=='shared-a-active-clock-v1','actor clock version')
    require(all(type(t[k]) in (int,float) and math.isfinite(t[k]) for k in
                ('started','deadline','ended','active_seconds','wall_seconds')),'actor clock values')
    require(t['started']<=t['ended'] and 0<t['deadline']-t['started']<=600 and
            t['active_seconds']==min(t['ended'],t['deadline'])-t['started'] and
            t['wall_seconds']==t['ended']-t['started'] and report['client_seconds']==t['active_seconds'],
            'actor active/wall clock differs')
    require(t['last_dispatch'] is None or t['started']<=t['last_dispatch']<t['deadline'],
            'dispatch after actor cutoff')
