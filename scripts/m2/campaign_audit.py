"""Twelve-cell reducer with the same finite successful/failed closeout audit."""
from reliops.environment.shared_a_campaign import initial_m2, advance as experimental
from campaign_audit import advance as audited, FAILED_CLOSEOUT
from m12_audit import VERSION, COMPLETION, completion, contract


def initial(candidate,owner,audit=False):
    if not audit: raise ValueError('M2 requires finite audit')
    return initial_m2(candidate,owner)|{'audit_version':VERSION,'failed_closeout_audit':FAILED_CLOSEOUT}


def initial_successor(candidate,owner,audit=False):
    from reliops.environment.shared_a_campaign import M2_SUCCESSOR_VERSION
    return initial(candidate,owner,audit)|{'version':M2_SUCCESSOR_VERSION}


def for_plan(plan):
    if completion(plan):
        contract(plan)
        def initialize(candidate, owner, audit=False):
            return initial_successor(candidate, owner, audit) | {'audit_version': COMPLETION}
        return initialize, advance
    return (initial_successor if plan.get('task_budget',{}).get('version') in ('m2-successor-task-budget-v1','m2-doc-task-budget-v1','m2-doc-recovery-task-budget-v1')
            else initial), advance


def advance(state,action,*,clock,**data):
    return audited(state,action,clock=clock,reducer=experimental,**data)
