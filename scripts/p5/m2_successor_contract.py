"""Prospective M2-only task and lifecycle; no imported active ledger events."""
import json
import pathlib
from reliops.experiments.m2_successor_policy import POLICY, authority, history
from reliops.agent.shared_a_calendar import M2_SUCCESSOR_CALENDAR, epoch
from m12_plan import bound, need

TASK = 'm2-successor-task-budget-v1'
MANAGED = 'm2-successor-managed-lifecycle-v1'
HANDOFF = 'm2-successor-handoff-budget-v1'


def task_contract(plan):
    c = plan['task_budget']
    need(c['version'] == TASK and plan['m12']['policy'] == POLICY and 'm2' in plan and
         'm1' not in plan and 'p7' not in plan and
         (c['maximum_activations'], c['maximum_additional_startups'], c['maximum_replacements']) == (4, 16, 3),
         'M2 successor task ceilings')
    authority(c['authority'])
    previous = history(json.loads(bound(c['predecessor']).read_bytes()))
    need(c['authority'] == plan['managed_lifecycle']['authority'] and
         (c['prior_startups'], c['prior_running_seconds'], plan['m12']['prior_model_commitment_usd']) ==
         (previous['startups'], previous['running_seconds'], previous['model_usd']) and
         pathlib.Path(c['root']).is_absolute(), 'M2 successor history/task binding')
    need(plan['m12']['calendar'] == M2_SUCCESSOR_CALENDAR and
         plan['planning_start'] == epoch(M2_SUCCESSOR_CALENDAR['planning_start']) and
         plan['planning_end'] == epoch(M2_SUCCESSOR_CALENDAR['planning_end']), 'M2 successor calendar')
    return c


def managed_contract(plan):
    c = task_contract(plan); r = plan['managed_lifecycle']
    need(r['version'] == MANAGED and
         (r['prior_startups'], r['additional_startups'], r['cumulative_startups']) == (19, 16, 35) and
         r['delegation_and_transient_limits_accepted'] is True and
         r['fallback_seconds_per_campaign'] == 1800 and r['aggregate_ceiling_usd'] == 400 and
         r['transient_public_ip_name'] == 'aks-managed-temp-outbound-ip', 'M2 successor managed limits')
    return r
