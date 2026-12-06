"""Exact November owner amendment. No rolling dates or implicit extension."""
from datetime import datetime
import math
import time

CALENDAR = {
    'version': 'shared-a-calendar-20261113-v1',
    'not_before': 'withheld-utc-5',
    'activation_before': 'withheld-utc-6',
    'campaign_before': 'withheld-utc-7',
    'normal_before': 'withheld-utc-8',
    'fallback_before': 'withheld-utc-9',
    'closeout_before': 'withheld-utc-10',
    'planning_start': 'withheld-utc-11',
    'planning_end': 'withheld-utc-12',
    'history_start': 'withheld-utc-13',
    'history_max_span_seconds': 989700,
}


RESEARCH_CALENDAR = dict(CALENDAR,
    version='shared-a-calendar-20261117-v1',
    not_before='withheld-utc-14',
    activation_before='withheld-utc-15',
    campaign_before='withheld-utc-15',
    normal_before='withheld-utc-16',
    fallback_before='withheld-utc-17',
    closeout_before='withheld-utc-18',
    planning_end='withheld-utc-4',
    history_max_span_seconds=2328900,
)

M2_SUCCESSOR_CALENDAR = dict(RESEARCH_CALENDAR,
    version='m2-successor-calendar-20261123-v1',
    not_before='withheld-utc-20',
    activation_before='withheld-utc-21',
    campaign_before='withheld-utc-21',
    normal_before='withheld-utc-22',
    fallback_before='withheld-utc-23',
    closeout_before='withheld-utc-24',
    planning_end='withheld-utc-1',
    history_max_span_seconds=2674500,
)

M2_DOC_CALENDAR = M2_SUCCESSOR_CALENDAR | {
    'version': 'm2-doc-calendar-20261124-v1',
    'not_before': 'withheld-utc-31',
}

M2_RECOVERY_CALENDAR = M2_DOC_CALENDAR | {
    'version': 'm2-doc-recovery-calendar-20261124-v1',
    'not_before': 'withheld-utc-32',
}


M2_COMPLETION_CALENDAR = M2_RECOVERY_CALENDAR | {
    'version': 'm2-doc-completion-calendar-20261125-v1',
    'not_before': 'withheld-utc-33',
}


def epoch(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None: raise ValueError('shared calendar requires timezone')
    return stamp.timestamp()


def contract(value):
    if value not in (CALENDAR, RESEARCH_CALENDAR, M2_SUCCESSOR_CALENDAR, M2_DOC_CALENDAR, M2_RECOVERY_CALENDAR, M2_COMPLETION_CALENDAR): raise ValueError('shared calendar missing or changed')
    return value


def remaining(value, phase, *, now=None, reserve=0):
    c = contract(value); now = time.time() if now is None else now
    key = {'handoff':'activation_before', 'activate':'activation_before',
           'provider-readiness':'campaign_before', 'readiness':'campaign_before',
           'campaign':'campaign_before', 'normal':'normal_before',
           'fallback':'fallback_before', 'audit':'closeout_before'}[phase]
    left = epoch(c[key])-now
    if not math.isfinite(now) or now < epoch(c['not_before']) or left <= 0 or left < reserve:
        raise ValueError('shared calendar '+phase+' deadline/reservation')
    if phase == 'campaign':
        if now+7200 > epoch(c['normal_before']) or now+8700 > epoch(c['closeout_before']):
            raise ValueError('shared calendar full campaign/closeout reserve')
    return left


def history(value, start, end):
    c = contract(value)
    if (start != epoch(c['history_start']) or not math.isfinite(end) or
        end > epoch(c['closeout_before']) or not 0 < end-start <= c['history_max_span_seconds']):
        raise ValueError('shared history anchor/span/deadline')


def plan_remaining(plan, phase, **kwargs):
    return remaining(plan.get('m12', plan.get('shared_a', {})).get('calendar'), phase, **kwargs)
