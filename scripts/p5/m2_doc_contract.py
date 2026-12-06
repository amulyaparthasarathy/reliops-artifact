"""M2-DOC stage joins; original M2 authority and receipts remain retired."""
import json
import pathlib
import time
from m12_plan import bound, need, digest, ROOT
from reliops.experiments.m2_doc_policy import POLICY, CALENDAR, authority, history
from reliops.agent.shared_a_calendar import epoch

TASK = 'm2-doc-task-budget-v1'
MANAGED = 'm2-doc-managed-lifecycle-v1'
HANDOFF = 'm2-doc-operational-handoff-v1'


def task_contract(plan):
    c = plan['task_budget']
    need(c['version'] == TASK and plan['m12']['policy'] == POLICY and 'm2' in plan
         and 'm1' not in plan and 'p7' not in plan
         and (c['maximum_activations'], c['maximum_additional_startups'], c['maximum_replacements']) == (4, 16, 3),
         'M2-DOC task ceilings')
    authority(c['authority'])
    previous = history(json.loads(bound(c['predecessor']).read_bytes()))
    need(c['authority'] == plan['managed_lifecycle']['authority']
         and (c['prior_startups'], c['prior_running_seconds'], plan['m12']['prior_model_commitment_usd']) ==
             (previous['startups'], previous['running_seconds'], previous['model_usd'])
         and pathlib.Path(c['root']).is_absolute(), 'M2-DOC history/task binding')
    need(plan['m12']['calendar'] == CALENDAR and plan['planning_start'] == epoch(CALENDAR['planning_start'])
         and plan['planning_end'] == epoch(CALENDAR['planning_end']), 'M2-DOC calendar')
    return c


def managed_contract(plan):
    task_contract(plan)
    c = plan['managed_lifecycle']
    prior=22
    if 'engineering_successor' in plan.get('m2_doc',{}):
        record=json.loads(bound(plan['m2_doc']['engineering_successor']).read_bytes())
        prefix=json.loads(bound(record['task_prefix']).read_bytes())
        need(prefix['root']==plan['task_budget']['root'],'M2-DOC managed task prefix')
        for reference in prefix['events']:bound(reference)
        from task_budget import state
        consumed,_=state(plan,at=prefix['through_epoch'])
        need(all(x['campaign'] in consumed['settlements'] for x in consumed['starts']),'M2-DOC managed predecessor unsettled')
        prior+=len(consumed['starts'])
    need(c['version'] == MANAGED and (c['prior_startups'], c['additional_startups'], c['cumulative_startups']) == (prior, 38-prior, 38)
         and c['delegation_and_transient_limits_accepted'] is True and c['fallback_seconds_per_campaign'] == 1800
         and c['aggregate_ceiling_usd'] == 400 and c['transient_public_ip_name'] == 'aks-managed-temp-outbound-ip',
         'M2-DOC managed limits')
    return c


def previous(plan):
    h = history(json.loads(bound(plan['task_budget']['predecessor']).read_bytes()))
    return json.loads(bound(h['anchors']['plan']).read_bytes()), h


def predecessor(plan, record):
    old, h = previous(plan)
    need(record == old['m2']['m1'], 'M2-DOC M1 predecessor substituted')
    replay = json.loads(bound(plan['m2_doc']['predecessor_replay']).read_bytes())
    need(replay['passed'] is True and replay['plan'] == h['anchors']['plan']
         and replay['admission'] == h['anchors']['admission']
         and replay['result'] == json.loads(bound(h['anchors']['admission']).read_bytes()),
         'M2-DOC predecessor admission replay binding')
    return json.loads(bound(record['plan']).read_bytes()), json.loads(bound(record['admission']).read_bytes())


def scientific_contract(plan):
    old, h = previous(plan)
    need(all(plan['m2'][k] == old['m2'][k] for k in ('m1','assignments','sources','order','lifecycle_route'))
         and plan['m12']['write_contract'] == old['m12']['write_contract']
         and all(pathlib.Path(plan[k]).read_bytes() == pathlib.Path(old[k]).read_bytes()
                 for k in ('selector_scenario','numeric_scenario')), 'M2-DOC scientific controls differ')
    from reliops.agent.common_tool_docs import VERSION, GUIDE, documented_functions
    need(plan['m2_doc']['documentation'] == {'version': VERSION, 'guide_sha256': digest(GUIDE.encode()),
                                            'tools_sha256': digest(documented_functions())},
         'M2-DOC common documentation differs')
    unchanged = ('src/reliops/agent/m2_protocol.py','src/reliops/agent/p7_protocol.py',
                 'src/reliops/agent/protocol.py','src/reliops/agent/direct_profile.py',
                 'src/reliops/gateway/p5_context.py','src/reliops/evaluation/p5_support_v2.py',
                 'src/reliops/evaluation/delayed_write_recovery.py',
                 'src/reliops/environment/delayed_write.py','src/reliops/environment/delayed_write_ledger.py',
                 'src/reliops/environment/terminal_store.py','src/reliops/environment/write_retirement.py',
                 'src/reliops/environment/p6_reset.py','scripts/m12/controller.py','scripts/m12/evidence.py')
    for name in unchanged:
        need(digest((ROOT/name).read_bytes()) == old['closure'][str(ROOT/name)]['sha256'],
             'M2-DOC unchanged scientific implementation differs: ' + name)
    from reliops.experiments.m12_stage import Stage
    stage = Stage(plan['m12']['stage_ledger'])
    try:
        stage.policy(historical=True)
        need(stage.events[0]['prerequisites'] == {
            'm1':plan['m2']['m1']['admission'],'assignments':plan['m2']['assignments'],
            'sources':plan['m2']['sources'],'admission':h['anchors']['admission']}, 'M2-DOC stage prerequisites differ')
    finally: stage.close()
    for reference in [plan['task_budget']['authority'], plan['task_budget']['predecessor'],
                      plan['m2_doc']['predecessor_replay'],plan['m2_doc']['historical_source'],
                      *plan['m12']['write_contract'].values()]:
        if not isinstance(reference,dict) or 'path' not in reference: continue
        bound(reference)
        need(plan['closure'].get(reference['path'],{}).get('sha256') == reference['sha256'],
             'M2-DOC bound reference outside closure')
    if 'engineering_successor' in plan['m2_doc']:
        from m2_doc_successor import bind_plan
        bind_plan(plan)
    if 'api_access_rebind' in plan['m2_doc']:
        from m2_doc_access import contract
        rule=contract(plan)
        for reference in [*rule['egress_evidence'],rule['curl']]:
            need(plan['closure'].get(reference['path'],{}).get('sha256')==reference['sha256'],
                 'API access evidence outside closure')
    return plan['m12']['write_contract']


def handoff(manifest, *, allow_pending=False):
    need(manifest['version'] == HANDOFF, 'M2-DOC handoff version')
    plan = manifest['entry_plan']
    managed_contract(plan)
    old, h = previous(plan)
    engineering=plan.get('m2_doc',{}).get('engineering_successor')
    if engineering:
        from m2_doc_successor import verify_record
        verified=verify_record(engineering);record=json.loads(bound(engineering).read_bytes())
        old=json.loads(bound(record['plan']).read_bytes())
        inventory=json.loads(bound(record['inventory']).read_bytes())
    else:
        inventory = json.loads(bound(h['anchors']['inventory']).read_bytes())
    for name, item in inventory['files'].items():
        path = pathlib.Path(name)
        need(not path.is_symlink() and path.stat().st_size == item['bytes']
             and digest(path.read_bytes()) == item['sha256'], 'sealed predecessor evidence changed')
    state = json.loads(sorted(pathlib.Path(old['batch_root']).glob('event-*.json'))[-1].read_bytes())['state']
    final = state['campaigns'][-1]
    paused=bool(engineering and record['version']=='m2-doc-pause-successor-v1')
    if paused:
        power_at=verified['power_verified_at']
        audit={'activity':verified['current_activity']}
    else:
        need(final['shutdown_verified'] and final['audit_status']=='finalized', 'M2-DOC predecessor closeout')
        power_at = final['power_anchor']['wall']
    need(manifest['power_verified_at'] == power_at, 'M2-DOC original power anchor differs')
    from prospective_io import checked, read
    if not paused:
        audit_path, = [pathlib.Path(p) for p in state['campaigns'][-1]['audit_evidence'] if p.endswith('/audit.json')]
        audit = checked(audit_path.parent,'audit.json')
    root = bound(manifest['collection_receipt']).parent
    capture = checked(root,'capture.json')
    need(capture['full'] is True and read(root,'collection')['started'] >= max(power_at,epoch(CALENDAR['not_before'])),
         'M2-DOC fresh complete entry required')
    if paused:
        approval=json.loads(bound(record['authority']).read_bytes())
        need(read(root,'collection')['started']>=epoch(approval['received']), 'pause entry must follow approval')
    import prospective
    reader = lambda name:read(root,name)
    current = prospective.current_state(plan,reader,'Stopped')
    activity = prospective.activity(plan,reader,capture['evaluated'],prior=audit['activity']['event_hashes'],
                                    allow_pending=allow_pending)
    reference = max(reader('collection')['finished'],reader('activity')['finished'],reader('node-activity')['finished'])
    return {'version':HANDOFF,'eligible':activity['audit_complete'],'state_valid':True,
            'activity_complete':activity['audit_complete'],'errors':[],'state':current,'activity':activity,
            'prior_startups':verified['accounting']['cumulative_startups'] if engineering else h['startups'],
            'prior_running_seconds':verified['accounting']['running_seconds'] if engineering else h['running_seconds'],
            'power_verified_at':power_at,'cooldown_reference':reference,
            'earliest_successor_entry':reference+1800,'predecessor_admitted':not bool(engineering),
            **({'engineering_verification_sha256':digest(verified),'present_cleanup_required':True} if engineering else {}),
            'historical_stage_retired':True,'failed_audit_recertified':False,
            'historical_uncertainty_unchanged':True}


def activate(plan, path):
    from m2_plan import validate
    from m2_production import verify_receipt
    from managed_lifecycle import handoff as current_handoff
    from reliops.agent.shared_a_calendar import plan_remaining
    from reliops.experiments.m12_stage import Stage
    import task_budget as task
    validate(plan);qualification = verify_receipt(plan,path);plan_remaining(plan,'activate')
    need(time.time() >= current_handoff(plan)[1]['earliest_successor_entry'], 'M2-DOC stopped cooldown')
    with task.locked(plan):
        state,_ = task.state(plan)
        need(plan['task_activation']==len(state['activations'])+1 and
             all(x['campaign'] in state['settlements'] for x in state['starts']), 'M2-DOC ordinal/unsettled exposure')
        engineering=plan.get('m2_doc',{}).get('engineering_successor')
        if state['activations']:
            from m2_doc_successor import bind_plan,verify_record
            record=bind_plan(plan);verified=verify_record(engineering)
            need(record['plan']=={'path':state['activations'][-1]['plan'],'sha256':state['activations'][-1]['plan_sha256']}
                 and verified['previous_candidate']!=plan['candidate'],'M2-DOC replacement candidate binding')
            fresh=current_handoff(plan)[1]
            need(fresh['eligible'] and fresh['engineering_verification_sha256']==digest(verified),'M2-DOC replacement fresh entry')
        else:need(engineering is None,'unexpected initial M2-DOC replacement')
        stage=Stage(plan['m12']['stage_ledger'])
        try:
            stage.activate(plan['candidate'],'M2',{'path':str(path),'sha256':digest(path.read_bytes())},predecessor_closeout=engineering)
            if engineering:
                if verified['version']=='m2-doc-api-access-successor-v1':
                    stage.doc_access_successor(plan['candidate'],engineering,verified)
                elif verified['version']=='m2-doc-pause-successor-v1':
                    stage.doc_pause_successor(plan['candidate'],engineering,verified)
                else:stage.doc_failed_campaign_successor(plan['candidate'],engineering,verified)
        finally:stage.close()
        task.append(plan,'activate',{'ordinal':plan['task_activation'],'plan':str(path),'plan_sha256':digest(path.read_bytes()),
            'candidate':plan['candidate'],'batch':plan['batch_root'],'campaigns':plan['campaign_paths'],
            'replacement_verified':bool(engineering),'progression':'verified_M2_DOC_engineering_successor' if engineering else 'new_M2_DOC_stage_after_admitted_M2',
            'production_qualification':qualification})
