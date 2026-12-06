"""M2 production gates: admitted common targets, exact memories and one order."""
import json
import pathlib
import re
from m12_plan import bound, need, digest, ROOT, load, task_contract, managed_contract, calendar
from reliops.agent.m2_protocol import PROFILE, ORDER
from reliops.agent.m2_policy import valid_policy
from reliops.environment.shared_a_campaign import COMPONENTS, SETUP_RESERVATION
from reliops.memory.verified import validate_pairing, assigned_memory


def predecessor(record):
    from m12_successor import sealed_inventory
    old=json.loads(bound(record['plan']).read_bytes())
    seal=sealed_inventory(record['inventory'])
    need(old.get('m12',{}).get('write_contract',{}).get('version')=='m12-delayed-write-v1',
         'M2 requires newly admitted common target contract')
    result=load('m2_admitted_m1',ROOT/'scripts/p5/admit.py').aggregate(old['batch_root'],old['candidate'],old['owner'],old)
    saved=json.loads(bound(record['admission']).read_bytes())
    need(result==saved and result['targets_admitted']==2 and result['cycles']==6 and
         result['same_candidate_cycles_per_target']==3,'M2 predecessor independent admission differs')
    for ref in (record['plan'],record['admission']):
        relative=str(pathlib.Path(ref['path']).relative_to(seal['root']))
        need(seal['files'][relative]['sha256']==ref['sha256'],'M1 admission outside terminal seal')
    return old,result


def validate_structure(plan):
    c=plan['shared_a'];m=plan['m2']
    need(plan['version']=='p5-execution-plan-v7' and 'm1' not in plan and 'p7' not in plan and
         m['version']=='m2-development-plan-v1' and c['version']=='m2-model-plan-v1' and
         c['profile'] in (PROFILE,'m2-doc-six-condition-v1') and valid_policy(c['policy']), 'M2 separate production profile')
    need((c['profile']=='m2-doc-six-condition-v1') == (plan['task_budget']['version'] in ('m2-doc-task-budget-v1','m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1')) and
         (c['policy']['version']=='m2-doc-budget-v1') == (c['profile']=='m2-doc-six-condition-v1'), 'M2 documentation profile/authority binding')
    task_contract(plan);managed_contract(plan);calendar(plan)
    need(m['order']==[list(x) for x in ORDER] and m['historical_controls_reused'] is False and
         m['lifecycle_route']=='ordinary','M2 frozen matrix/ordinary route')
    need(c['lifecycle_components']==COMPONENTS and c['setup_reservation_seconds']==SETUP_RESERVATION and
         plan['campaign_seconds']==7200 and plan['admissions_seconds']==5400 and plan['model_dispatches']==0,
         'M2 unchanged lifecycle reserves')
    need(len(plan['namespaces'])==12 and len(plan['witness_namespaces'])==len(plan['campaign_paths'])==c['policy']['campaigns_per_batch'] and
         len(set(plan['namespaces']+plan['witness_namespaces']))==12+c['policy']['campaigns_per_batch'] and
         all(re.fullmatch('reliops-p4-[0-9a-f]{20}',n) for n in plan['namespaces']+plan['witness_namespaces']),
         'M2 finite opaque slots')
    from campaign_audit import FAILED_CLOSEOUT
    need(m['failed_closeout_audit']==FAILED_CLOSEOUT,'M2 failed-closeout audit required')
    return c


def cells(plan):
    m=plan['m2'];assignments=json.loads(bound(m['assignments']).read_bytes())
    targets={name:json.loads(pathlib.Path(plan[name+'_scenario']).read_bytes())['scenario_id'] for name in ('selector','numeric')}
    validate_pairing(assignments,list(targets.values()))
    return [{'namespace':namespace,'cell_id':digest({'target':targets[name],'condition':condition}),
             'evidence_on':condition in ('B','D+','D-'),
             'memory_utf8':assigned_memory(assignments,targets[name],condition).decode(),
             'memory_sha256':digest(assigned_memory(assignments,targets[name],condition))}
            for (name,condition),namespace in zip(ORDER,plan['namespaces'])]


def validate_bindings(plan, *, historical=False):
    c=validate_structure(plan);m=plan['m2']
    if plan['task_budget']['version'] in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_contract import predecessor as recovery_predecessor
        old,admitted=recovery_predecessor(plan,m['m1'])
    elif plan['task_budget']['version']=='m2-doc-task-budget-v1':
        from m2_doc_contract import predecessor as documented_predecessor
        old,admitted=documented_predecessor(plan,m['m1'])
    else:old,admitted=predecessor(m['m1'])
    need(old['m12']['write_contract']==plan['m12']['write_contract'] and
         all(pathlib.Path(plan[k]).read_bytes()==pathlib.Path(old[k]).read_bytes()
             for k in ('selector_scenario','numeric_scenario')), 'M2 target/common contract changed')
    from m12_delayed_plan import validate as write_contract
    write_contract(plan,historical_m2=historical)
    sources=json.loads(bound(m['sources']).read_bytes())
    need(len(sources['sources'])==2 and sources['source_live_reruns']==0,'M2 historical sources changed')
    for source in sources['sources']:
        for ref in source['artifacts'].values(): bound(ref)
        need(source['source_verified'] is True and source['split']=='development' and
             source['lineage']=='p4-dev-routing-001' and 'deterministic playbook' in source['authorship'],
             'M2 historical source provenance differs')
        bound(source['memory'])
    need({s['memory']['sha256'] for s in sources['sources']}=={
        '36ea92be903a1d700454567673ef245c94cc8e86cb8b84e63bdaeaac9e2ec48c',
        '795e2e47b7f4c3f0842bdb1770c99cd89d31c6fa5a5bd26dff8f6479f2649d24'},'M2 historical memory bytes changed')
    assignments=json.loads(bound(m['assignments']).read_bytes())
    for assignment in assignments:
        need(assignment['m1_candidate']==old['candidate'] and assignment['target_lineage']=='p4-dev-routing-001' and
             assignment['source_lineage']=='p4-dev-routing-001' and assignment['split']=='development' and
             assignment['independent_diversity_claimed'] is False,'M2 causal/lineage eligibility')
        bound(assignment['memory']);bound(assignment['source_provenance'])
        need(assignment['memory'] in [s['memory'] for s in sources['sources']],'M2 memory outside verified source set')
    from reliops.agent.authorization import read
    from reliops.agent.m2_policy import price
    prices=price(json.loads(pathlib.Path(c['price_inventory']).read_bytes()),live=not historical)
    if historical:
        # Independent replay verifies the frozen authorization without treating
        # its expired dispatch window as permission for another native request.
        import os,stat
        from reliops.agent.m2_policy import authorization
        fd=os.open(c['readiness'],os.O_RDONLY|os.O_NOFOLLOW)
        try:
            info=os.fstat(fd)
            need(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode)==0o600 and
                 info.st_uid==os.getuid() and info.st_nlink==1 and info.st_size<=65536,
                 'M2 historical authorization file')
            a=authorization(json.loads(os.read(fd,65537)),live=False)
        finally:os.close(fd)
        need(a['owner_approved'] is True and a['synthetic'] is False and
             prices['synthetic'] is False and prices['reviewed'] is True,
             'M2 historical production authorization')
    else:a=read(c['readiness'],plan['candidate'],digest(prices))
    core=dict(plan);core['shared_a']=dict(c);core['shared_a'].pop('approval_sha256',None)
    need(a['cells']==cells(plan) and a['candidate']==plan['candidate'] and
         a['plan_sha256']==digest(core) and c['approval_sha256']==digest(a) and
         a['price_sha256']==c['price_sha256']==digest(prices) and
         a['m1_admission_sha256']==m['m1']['admission']['sha256'] and
         a['authority_sha256']==plan['task_budget']['authority']['sha256'] and
         a['calendar']==plan['m12']['calendar'] and a['stage_ledger']==plan['m12']['stage_ledger'] and
         a['campaign_paths']==plan['campaign_paths'],'M2 immutable authorization binding')
    for ref in [m['assignments'],m['sources'],*m['m1'].values()]:
        bound(ref)
        need(plan['closure'].get(ref['path'],{}).get('sha256')==ref['sha256'],'M2 evidence outside closure')
    return c


def validate(plan,*,live=True):
    c=validate_structure(plan)
    if live:
        need(plan['owner_approved'] is True and c['execution_enabled'] is True and
             plan['no_active_operator_or_experiment'] is True and plan['local_shared_session_records_verified'] is True,
             'M2 live prerequisites')
        validate_bindings(plan)
        from m12_plan import audit_capacity
        audit_capacity(plan)
    return c
