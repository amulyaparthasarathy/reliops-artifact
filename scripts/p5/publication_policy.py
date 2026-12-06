"""Opt-in owner limits for P5 startup publication; historical plans unchanged."""
import readiness_policy as p

VERSION = 'p5-startup-publication-v1'


def contract(plan):
    c = plan['startup_publication']
    p.need(c == {'version': VERSION, 'startup_seconds': 2700,
                 'additional_cli_reads': 100, 'cadence_seconds': 60,
                 'collector_seconds': 170, 'command_seconds': 30},
           'startup publication limits differ')
    p.need(plan['version'] == 'p5-execution-plan-v7', 'publication requires P5 v7')
    return c


def seconds(plan):
    return contract(plan)['startup_seconds'] if 'startup_publication' in plan else 1800


def window(plan):
    if 'm12' in plan:
        from m12_plan import calendar
        return calendar(plan)['planning_end_epoch']
    if 'p7' in plan:
        from reliops.agent.p7_policy import PROFILE,POLICY
        from reliops.agent.shared_a_calendar import contract as calendar_contract,epoch,RESEARCH_CALENDAR
        c=plan['shared_a'];calendar=calendar_contract(c['calendar'])
        p.need(c['version']=='p7-plan-v1' and c['profile']==PROFILE and c['policy']==POLICY and
               calendar==RESEARCH_CALENDAR and plan['planning_start']==epoch(calendar['planning_start']) and
               plan['planning_end']==epoch(calendar['planning_end']),'P7 retained planning window')
        return plan['planning_end']
    if 'shared_a' in plan:
        # Calendar calculation also replays sealed failed plans. Executable
        # entrypoints separately enforce current namespace/authority validation.
        from reliops.agent.shared_a_policy import RESEARCH_POLICY,valid_policy,PROFILE
        p.need(plan['shared_a'].get('version')=='shared-a-plan-v1' and
               plan['shared_a'].get('profile')==PROFILE and valid_policy(plan['shared_a'].get('policy')),
               'shared calendar profile')
        if plan['shared_a']['policy']==RESEARCH_POLICY:
            from reliops.agent.shared_a_calendar import contract as calendar_contract,epoch
            c=calendar_contract(plan['shared_a']['calendar'])
            p.need(plan['planning_start']==epoch(c['planning_start']) and
                   plan['planning_end']==epoch(c['planning_end']), 'research planning window')
        else:
            p.need(plan['planning_end']>plan['planning_start'] and
                   plan['planning_end']<=p.epoch('withheld-utc-3'), 'shared planning window')
        return plan['planning_end']
    end = p.epoch('withheld-utc-29')
    if 'startup_publication' in plan:
        contract(plan)
        p.need(plan['planning_end'] in (end, end + 86400), 'publication owner window')
        return plan['planning_end']
    return end
