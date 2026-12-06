"""Versioned operational successor; the scientific DOC profile is unchanged."""
import json
from pathlib import Path
from m12_plan import bound, need, digest, ROOT
from reliops.experiments.m2_recovery_policy import history
from reliops.agent.shared_a_calendar import epoch

TASK = 'm2-doc-recovery-task-budget-v1'
MANAGED = 'm2-doc-recovery-managed-lifecycle-v1'
ROUTE = 'm2-doc-zero-model-lifecycle-v1'


def enabled(plan):
    return plan.get('task_budget',{}).get('version') in (TASK, 'm2-doc-completion-task-budget-v1')


def candidate_ordinal(plan,stage=None):
    """Qualification slots count even when an earlier candidate never activated."""
    from reliops.experiments.m12_stage import Stage
    owned=stage is None
    if owned:stage=Stage(plan['m12']['stage_ledger'])
    try:
        matches=[e for e in stage.events if e['event']=='m12_qualified' and e['candidate']==plan['candidate']]
        need(len(matches)==1,'supplemental operational reads require a qualified candidate ordinal')
        return matches[0]['ordinal']
    finally:
        if owned:stage.close()


def plan_binding(plan):
    """Generated authority receipts exclude their own reference and model seal."""
    core={k:v for k,v in plan.items() if k!='attribution_containment'}
    core['shared_a']={k:v for k,v in plan['shared_a'].items() if k!='approval_sha256'}
    return digest(core)


def routes(plan):
    r = plan['m2_recovery']
    need(r['version'] == ROUTE and r['model_requests'] == r['evaluated_cells'] == 0
         and r['readiness_requests'] == 0 and r['maximum_campaigns'] == 2,
         'zero-model lifecycle route differs')
    lifecycle = r['campaigns']
    need(len(lifecycle) == 2 and all(set(x) == {'campaign','batch'} for x in lifecycle),
         'two lifecycle campaign routes required')
    paths = plan['campaign_paths'] + [x['campaign'] for x in lifecycle]
    batches = [plan['batch_root']] + [x['batch'] for x in lifecycle]
    need(len(paths) == len(set(paths)) == 6 and len(set(batches)) == 3
         and all(Path(x).is_absolute() for x in paths+batches)
         and not set(paths)&set(batches), 'typed campaign path collision')
    return lifecycle


def route(plan, campaign):
    if not enabled(plan):
        need(str(campaign) in plan['campaign_paths'], 'unbound research campaign')
        return 'research', plan['batch_root']
    lifecycle = routes(plan)
    if str(campaign) in plan['campaign_paths']:return 'research', plan['batch_root']
    matches = [r for r in lifecycle if r['campaign'] == str(campaign)]
    need(len(matches) == 1, 'unbound lifecycle/research campaign')
    return 'lifecycle', matches[0]['batch']


def lifecycle(plan, campaign):
    return enabled(plan) and route(plan, campaign)[0] == 'lifecycle'


def all_campaigns(plan):
    return plan['campaign_paths'] + [r['campaign'] for r in routes(plan)]


def task_contract(plan):
    c = plan['task_budget']
    from reliops.experiments import m2_completion_policy, m2_recovery_policy
    selected = m2_completion_policy if c['version'] == m2_completion_policy.TASK else m2_recovery_policy
    expected_task = m2_completion_policy.TASK if selected is m2_completion_policy else TASK
    need(c['version'] == expected_task and plan['m12']['policy'] == selected.POLICY and 'm2' in plan
         and 'm1' not in plan and 'p7' not in plan and
         (c['maximum_activations'],c['maximum_additional_startups'],c['maximum_replacements']) == (4,20,3),
         'recovery task ceilings')
    owner = selected.authority(c['authority']); h = selected.history(json.loads(bound(c['predecessor']).read_bytes()))
    need(c['authority'] == plan['managed_lifecycle']['authority'] and
         (c['prior_startups'],c['prior_running_seconds'],plan['m12']['prior_model_commitment_usd']) ==
         (h['startups'],h['running_seconds'],h['model_usd']) and Path(c['root']).is_absolute(),
         'recovery task history binding')
    if selected is m2_completion_policy:
        root = Path(c['authority']['path']).parent
        need(Path(c['root']) == root/'task-budget' and Path(plan['m12']['stage_ledger']) == root/'stage.jsonl'
             and c['prior_activations'] == 14 and owner['retirement'] == h['anchors']['retirement']
             and plan['system_release_snapshot_policy'] == 'system-helm-adjacent-snapshot-v1'
             and plan['terminal_publication_policy'] == 'm2-doc-native-stop-parent-publication-v3',
             'completion paths, history or selected corrections differ')
        need(plan['handoff_budget'] == plan['m12']['stage_ledger'] and
             plan['handoff_budget_policy'] == 'm2-doc-completion-entry-v1' and
             plan['owner_provenance_sha256'] == m2_completion_policy.SUBMISSION,
             'completion handoff or owner identity differs')
        from m12_audit import COMPLETION_POLICY
        need(plan['prospective']['audit'] == COMPLETION_POLICY, 'completion finite audit differs')
    calendar = selected.CALENDAR
    need(plan['m12']['calendar'] == calendar and plan['planning_start'] == epoch(calendar['planning_start'])
         and plan['planning_end'] == epoch(calendar['planning_end']), 'recovery absolute calendar')
    routes(plan)
    return c


def managed_contract(plan):
    task_contract(plan); r = plan['managed_lifecycle']
    from reliops.experiments import m2_completion_policy as completion
    new = plan['task_budget']['version'] == completion.TASK
    initial = 31 if new else 26
    total = initial + 20
    need(r['version'] == (completion.MANAGED if new else MANAGED) and initial <= r['prior_startups'] < total
         and r['additional_startups'] == total-r['prior_startups'] and r['cumulative_startups'] == total
         and r['delegation_and_transient_limits_accepted'] is True
         and r['fallback_seconds_per_campaign'] == 1800 and r['aggregate_ceiling_usd'] == 400
         and r['transient_public_ip_name'] == 'aks-managed-temp-outbound-ip', 'recovery managed limits')
    from task_budget import state
    consumed,_=state(plan)
    need(r['prior_startups']==initial+sum(x['activation']<plan['task_activation'] for x in consumed['starts']),
         'recovery managed predecessor startup count')
    return r


def previous(plan):
    from reliops.experiments import m2_completion_policy as completion
    if plan['task_budget']['version'] == completion.TASK:
        prior = completion.history(completion.read(plan['task_budget']['predecessor']))
        return previous(completion.read(prior['anchors']['plan']))
    h = history(json.loads(bound(plan['task_budget']['predecessor']).read_bytes()))
    last = json.loads(bound(h['anchors']['plan']).read_bytes())
    from m2_doc_contract import previous as original
    return original(last)


def predecessor(plan, record):
    old,h = previous(plan)
    need(record == old['m2']['m1'], 'recovery M1 predecessor substituted')
    replay = json.loads(bound(plan['m2_doc']['predecessor_replay']).read_bytes())
    need(replay['passed'] is True and replay['plan'] == h['anchors']['plan']
         and replay['admission'] == h['anchors']['admission']
         and replay['result'] == json.loads(bound(h['anchors']['admission']).read_bytes()),
         'recovery original M2 admission replay differs')
    return json.loads(bound(record['plan']).read_bytes()),json.loads(bound(record['admission']).read_bytes())


def scientific_contract(plan):
    old,h = previous(plan)
    need(all(plan['m2'][k] == old['m2'][k] for k in ('m1','assignments','sources','order','lifecycle_route'))
         and plan['m12']['write_contract'] == old['m12']['write_contract']
         and all(Path(plan[k]).read_bytes() == Path(old[k]).read_bytes() for k in ('selector_scenario','numeric_scenario')),
         'recovery scientific controls changed')
    from reliops.agent.common_tool_docs import VERSION, GUIDE, documented_functions
    need(plan['m2_doc']['documentation'] == {'version':VERSION,'guide_sha256':digest(GUIDE.encode()),
         'tools_sha256':digest(documented_functions())},'recovery common documentation changed')
    unchanged = ('src/reliops/agent/m2_protocol.py','src/reliops/agent/p7_protocol.py',
                 'src/reliops/agent/protocol.py','src/reliops/agent/direct_profile.py',
                 'src/reliops/gateway/p5_context.py','src/reliops/evaluation/p5_support_v2.py',
                 'src/reliops/evaluation/delayed_write_recovery.py','src/reliops/environment/delayed_write.py',
                 'src/reliops/environment/delayed_write_ledger.py','src/reliops/environment/terminal_store.py',
                 'src/reliops/environment/write_retirement.py','src/reliops/environment/p6_reset.py',
                 'scripts/m12/controller.py','scripts/m12/evidence.py')
    for name in unchanged:
        need(digest((ROOT/name).read_bytes()) == old['closure'][str(ROOT/name)]['sha256'],
             'recovery scientific implementation changed: '+name)
    from reliops.experiments.m12_stage import Stage
    s = Stage(plan['m12']['stage_ledger'])
    try:
        first = s.policy(historical=True)
        need(first['prerequisites'] == {'m1':plan['m2']['m1']['admission'],'assignments':plan['m2']['assignments'],
             'sources':plan['m2']['sources'],'admission':h['anchors']['admission']},'recovery prerequisite binding')
    finally:s.close()
    for reference in (plan['task_budget']['authority'],plan['task_budget']['predecessor'],
                      plan['m2_doc']['predecessor_replay'],plan['m2_doc']['historical_source']):
        bound(reference)
        need(plan['closure'].get(reference['path'],{}).get('sha256') == reference['sha256'],
             'recovery reference outside closure')
    if plan['task_budget']['version']=='m2-doc-completion-task-budget-v1':
        witness = json.loads(bound(plan['completion_retired_witness']).read_bytes())
        need(witness['root'] == plan['shared_a']['retired_witness']
             and plan['closure'].get(plan['completion_retired_witness']['path'],{}).get('sha256')
             == plan['completion_retired_witness']['sha256'], 'completion first reset witness binding')
        for member in witness['members']:
            need(bound(member).is_relative_to(witness['root']) and
                 plan['closure'].get(member['path'],{}).get('sha256') == member['sha256'],
                 'completion first reset evidence outside closure')
    if plan.get('seven_record_acceptance'):
        from m2_seven_effects import bindings
        bindings(plan)
        resume=json.loads(bound(plan['seven_record_resume']).read_bytes())
        need(resume['acceptance']==plan['seven_record_acceptance'],'recovery acceptance/resume join differs')
        for name in ('seven_record_acceptance','seven_record_resume'):
            reference=plan[name];bound(reference)
            need(plan['closure'].get(reference['path'],{}).get('sha256')==reference['sha256'],
                 'recovery supplemental authority outside closure')
    return plan['m12']['write_contract']


def activate(plan,path):
    import time
    from m2_plan import validate
    from m2_production import verify_receipt
    from m2_recovery_entry import handoff
    from reliops.agent.shared_a_calendar import plan_remaining
    from reliops.experiments.m12_stage import Stage
    import task_budget as task
    validate(plan);qualification=verify_receipt(plan,path);plan_remaining(plan,'activate')
    need(time.time()>=handoff(plan)[1]['earliest_successor_entry'],'recovery stopped cooldown')
    with task.locked(plan):
        state,_=task.state(plan)
        need(plan['task_activation']==len(state['activations'])+1 and
             all(x['campaign'] in state['settlements'] for x in state['starts']), 'recovery activation ordinal/unsettled exposure')
        replacement=plan['m2_recovery'].get('replacement')
        if state['activations']:
            need(replacement is not None,'recovery replacement needs independently verified failed-closeout successor')
            record=json.loads(bound(replacement).read_bytes())
            need(record['previous_plan']=={'path':state['activations'][-1]['plan'],'sha256':state['activations'][-1]['plan_sha256']}
                 and plan['closure'].get(replacement['path'],{}).get('sha256')==replacement['sha256'],
                 'recovery replacement predecessor/defect binding')
            # This version does not accept an editable safe-state boolean.
            # A replacement must carry a separately qualified independent reader.
            from m2_recovery_successor import verify
            verified=verify(plan,record)
        else:need(replacement is None,'unexpected first-candidate replacement')
        from m2_completion_successor import VERSION as preallocation, no_research
        preallocated_failure = bool(replacement and record['version'] == preallocation)
        stage=Stage(plan['m12']['stage_ledger'])
        try:
            if preallocated_failure:
                old = json.loads(bound(record['previous_plan']).read_bytes())
                no_research(old,stage.events)
            stage.activate(plan['candidate'],'M2',{'path':str(path),'sha256':digest(path.read_bytes())},
                           predecessor_closeout=replacement)
            if replacement and not preallocated_failure:
                closed={e['campaign'] for e in stage.events if e['event']=='m12_campaign_closed'}
                for e in list(stage.events):
                    if e['event']=='m12_campaign' and e['campaign'] not in closed:
                        stage.append('m12_failed_campaign_successor',candidate=plan['candidate'],campaign=e['campaign'],
                                     evidence=replacement,replay_sha256=digest(verified),historical_audit_recertified=False)
        finally:stage.close()
        task.append(plan,'activate',{'ordinal':plan['task_activation'],'plan':str(path),'plan_sha256':digest(path.read_bytes()),
            'candidate':plan['candidate'],'batch':plan['batch_root'],'campaigns':all_campaigns(plan),
            'replacement_verified':bool(replacement),'progression':'new_recovery_stage',
            'production_qualification':qualification})
