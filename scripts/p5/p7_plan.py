"""Versioned P7 production bindings; historical plan readers retain their rules."""
import pathlib,re,json
from reliops.gateway.contract import digest
from reliops.agent.p7_policy import POLICY,PROFILE,AUTHORITY_SHA256,RECEIPT,ORDER,need,price
from reliops.environment.shared_a_campaign import COMPONENTS,SETUP_RESERVATION
from reliops.agent.shared_a_calendar import RESEARCH_CALENDAR,epoch

def bound(ref):
    p=pathlib.Path(ref['path'])
    need(p.is_absolute() and not p.is_symlink() and digest(p.read_bytes())==ref['sha256'],'P7 changed bound evidence')
    return p

def task_contract(plan):
    c=plan['task_budget'];p=plan['p7']
    need(c['version']=='p7-task-budget-v1' and c['maximum_activations']==3 and
         c['maximum_additional_startups']==12 and c['maximum_replacements']==2 and
         c['prior_startups']>=10 and c['prior_running_seconds']>=14519.582608699799,'P7 numerical authority')
    need(c['authority']==plan['managed_lifecycle']['authority'] and c['authority']['sha256']==AUTHORITY_SHA256 and
         pathlib.Path(c['root']).is_absolute() and p['policy']==POLICY,'P7 task binding')
    predecessor=json.loads(bound(c['predecessor']).read_bytes())
    need(predecessor['version']=='p7-closed-predecessor-v1' and predecessor['cumulative_startups']==c['prior_startups'] and
         predecessor['cumulative_running_seconds']==c['prior_running_seconds'] and
         predecessor['prior_model_commitment_usd']==p['prior_model_commitment_usd'] and
         predecessor['prior_authority_retired'] is True,'P7 predecessor differs')
    for ref in predecessor['anchors'].values():bound(ref)
    return c

def validate_structure(plan):
    c=plan.get('shared_a',{});p=plan.get('p7',{})
    need(c.get('version')=='p7-plan-v1' and c.get('profile')==PROFILE and c.get('policy')==POLICY and
         p.get('version')=='p7-stage-plan-v1' and p.get('policy')==POLICY,'P7 plan version/policy')
    need(plan.get('version')=='p5-execution-plan-v7' and plan.get('model_dispatches')==0 and
         plan['managed_lifecycle']['version']=='p7-managed-lifecycle-v1','P7 operational substrate')
    need(c['lifecycle_components']==COMPONENTS and c['setup_reservation_seconds']==SETUP_RESERVATION,
         'P7 unchanged lifecycle reserves')
    need(len(plan['namespaces'])==len(plan['witness_namespaces'])==len(plan['campaign_paths'])==4 and
         len(set(plan['namespaces']+plan['witness_namespaces']))==8,'P7 finite resource slots')
    need(p['order']==[list(x) for x in ORDER] and p['historical_controls_reused'] is False,'P7 frozen fresh order')
    need(all(re.fullmatch('reliops-p4-[0-9a-f]{20}',n) for n in plan['namespaces']+plan['witness_namespaces']),
         'P7 opaque namespace')
    task_contract(plan)
    return c

def validate(plan,*,live=True):
    c=validate_structure(plan)
    if live:
        need(plan['owner_approved'] is True and c['execution_enabled'] is True and
             plan['no_active_operator_or_experiment'] is True and plan['local_shared_session_records_verified'] is True,
             'P7 live gates absent')
        validate_bindings(plan)
    return c

def validate_bindings(plan):
    from reliops.agent.authorization import read
    c=validate_structure(plan);prices=price(json.loads(pathlib.Path(c['price_inventory']).read_bytes()))
    a=read(c['readiness'],plan['candidate'],digest(prices));authority=plan['managed_lifecycle']['authority']
    need(digest(bound(authority).read_bytes())==AUTHORITY_SHA256,'P7 submitted instruction changed')
    receipt=json.loads(bound(c['owner_receipt']).read_bytes())
    need(receipt['sha256']==AUTHORITY_SHA256 and receipt['receipt_utc']==RECEIPT==a['authority_received_at'],'P7 actual receipt')
    for ref in (authority,c['owner_receipt'],plan['task_budget']['predecessor'],plan['p7']['compatibility']):
        need(plan['closure'].get(ref['path'],{}).get('sha256')==ref['sha256'],'P7 evidence outside closure')
    need(c['calendar']==a['calendar']==RESEARCH_CALENDAR and
         plan['planning_start']==epoch(RESEARCH_CALENDAR['planning_start']) and
         plan['planning_end']==epoch(RESEARCH_CALENDAR['planning_end']),'P7 retained calendar')
    need(a['batch']==plan['task_activation'] and a['stage_ledger']==plan['p7']['stage_ledger'] and
         a['predecessor_sha256']==plan['task_budget']['predecessor']['sha256'],'P7 stage binding')
    from reliops.agent.p7_stage import Stage
    stage=Stage(plan['p7']['stage_ledger'])
    try:
        need(stage.policy()=={'version':'p7-stage-v1','policy':POLICY,'authority_sha256':AUTHORITY_SHA256,
             'receipt_utc':RECEIPT,'prior_startups':plan['task_budget']['prior_startups'],
             'prior_running_seconds':plan['task_budget']['prior_running_seconds'],
             'prior_model_commitment_usd':plan['p7']['prior_model_commitment_usd'],
             'predecessor_sha256':a['predecessor_sha256']},'P7 stage predecessor/cash contract differs')
    finally:stage.close()
    need(a['cells']==[{'mechanism':m,'condition':condition,'namespace':n} for (m,condition),n in zip(ORDER,plan['namespaces'])],
         'P7 authorization cells')
    core=dict(plan);core['shared_a']=dict(c);core['shared_a'].pop('approval_sha256',None)
    need(a['candidate']==plan['candidate'] and c['price_sha256']==a['price_sha256']==digest(prices) and
         a['plan_sha256']==digest(core) and c['approval_sha256']==digest(a) and a['owner']==plan['owner'],
         'P7 immutable approval binding')
    return c
