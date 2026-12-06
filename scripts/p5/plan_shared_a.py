"""Shared-A live gate. Pending plan and synthetic bindings cannot arm execution."""
import pathlib
import re
from reliops.gateway.contract import decode,digest
from reliops.agent.shared_a_policy import POLICY,RESEARCH_POLICY,valid_policy,PROFILE,authorization,price,need
from reliops.environment.shared_a_campaign import COMPONENTS,SETUP_RESERVATION

def validate_structure(plan):
    if 'm2' in plan:
        from m2_plan import validate_structure as m2_validate
        return m2_validate(plan)
    if 'p7' in plan:
        from p7_plan import validate_structure as p7_validate
        return p7_validate(plan)
    c=plan.get('shared_a',{})
    need(c.get('version')=='shared-a-plan-v1' and c.get('profile')==PROFILE and valid_policy(c.get('policy')),
         'shared_plan_policy')
    need(c.get('lifecycle_components')==COMPONENTS and c.get('setup_reservation_seconds')==SETUP_RESERVATION,
         'shared_lifecycle_reserve')
    need(plan.get('version')=='p5-execution-plan-v7' and plan.get('model_dispatches')==0,
         'shared_management_substrate')
    suffix=('v3' if plan['task_budget']['version']=='shared-a-task-budget-v3' else 'v2') if c['policy']==RESEARCH_POLICY else 'v1'
    need(plan['task_budget']['version']=='shared-a-task-budget-'+suffix and
         plan['managed_lifecycle']['version']=='shared-a-managed-lifecycle-'+suffix, 'shared_task_authority')
    need(len(plan['namespaces'])==2 and len(plan['witness_namespaces'])==2 and
         len(set(plan['namespaces']+plan['witness_namespaces']))==4 and len(plan['campaign_paths'])==2,
         'shared_resource_slots')
    return c


def validate(plan, *, live=True):
    if 'm2' in plan:
        from m2_plan import validate as m2_validate
        return m2_validate(plan,live=live)
    if 'p7' in plan:
        from p7_plan import validate as p7_validate
        return p7_validate(plan,live=live)
    c=validate_structure(plan)
    # The inherited controller requires opaque names before it initializes any
    # Kubernetes client. Reject incompatible production inputs before activation.
    need(all(isinstance(name,str) and re.fullmatch(r'reliops-p4-[0-9a-f]{20}',name)
             for name in plan['namespaces']+plan['witness_namespaces']),
         'shared_opaque_namespaces')
    if live:
        need(c.get('retired_witness') and pathlib.Path(c['retired_witness']).is_absolute(),'shared_predecessor_witness_required')
        need(plan.get('owner_approved') is True and c.get('execution_enabled') is True and
             plan.get('no_active_operator_or_experiment') is True and plan.get('local_shared_session_records_verified') is True,
             'shared_live_authority_absent')
        validate_bindings(plan)
    return c


def validate_bindings(plan):
    """Exact immutable bindings, also usable for execution-disabled preparation."""
    if 'm2' in plan:
        from m2_plan import validate_bindings as m2_validate
        return m2_validate(plan)
    if 'p7' in plan:
        from p7_plan import validate_bindings as p7_validate
        return p7_validate(plan)
    c=validate(plan,live=False)
    from reliops.agent.shared_a_calendar import contract,epoch
    calendar=contract(c.get('calendar'))
    need(plan['planning_start']==epoch(calendar['planning_start']) and
         plan['planning_end']==epoch(calendar['planning_end']), 'shared_retained_interval')
    prices=price(decode(pathlib.Path(c['price_inventory']).read_bytes()))
    from reliops.agent.authorization import read as read_authorization
    approval=read_authorization(c['readiness'],plan['candidate'],digest(prices))
    need(approval['calendar']==calendar,'shared_calendar_binding')
    need(c.get('price_sha256')==digest(prices),'shared_plan_price_binding')
    authority=plan['managed_lifecycle']['authority']
    raw=pathlib.Path(authority['path']).read_bytes()
    need(digest(raw)==authority['sha256']==approval['authority_sha256'] and
         plan['closure'].get(authority['path'],{}).get('sha256')==authority['sha256'],
         'shared_owner_authority_binding')
    receipt_ref=c['owner_receipt'];receipt_raw=pathlib.Path(receipt_ref['path']).read_bytes()
    receipt=decode(receipt_raw)
    need(digest(receipt_raw)==receipt_ref['sha256'] and
         plan['closure'].get(receipt_ref['path'],{}).get('sha256')==receipt_ref['sha256'] and
         receipt['authority_raw_sha256']==authority['sha256'] and
         receipt['receipt_utc']==approval['authority_received_at'], 'shared_owner_receipt_binding')
    # Bind the approval to a plan before its separate approval-file identity;
    # no circular hash, and no approved boolean synthesized by the launcher.
    core=dict(plan);core['shared_a']=dict(c);core['shared_a'].pop('approval_sha256',None)
    need(approval['candidate']==plan['candidate'] and approval['price_sha256']==digest(prices) and
         approval['plan_sha256']==digest(core) and c['approval_sha256']==digest(approval) and
         approval['owner']==plan['owner'], 'shared_live_binding')
    return c
