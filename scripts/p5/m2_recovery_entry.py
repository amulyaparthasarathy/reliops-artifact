"""Fresh prospective entry after a preserved failed predecessor audit."""
import json
from pathlib import Path
from m12_plan import bound,need,digest
from reliops.experiments.m2_recovery_policy import authority,CALENDAR
from reliops.agent.shared_a_calendar import epoch

VERSION='m2-doc-recovery-handoff-v1'


def verify(manifest):
    authority(manifest['authority'])
    need(manifest['version']==VERSION,'recovery handoff version')
    plan=json.loads(bound(manifest['replay_plan']).read_bytes())
    need(plan['owner_approved'] is False and plan['shared_a']['execution_enabled'] is False,
         'predecessor replay must be disabled')
    from m2_doc_live_authority import verify_disposition
    acceptance=json.loads(bound(manifest['acceptance']).read_bytes())
    verified=verify_disposition(acceptance['authority'])
    need(verified==json.loads(bound(acceptance['verification']).read_bytes())
         and acceptance['owner_approved'] is True and acceptance['synthetic'] is False,
         'recovery exact original acceptance differs')
    from prospective_io import checked,read,credential_evidence,transition
    root=bound(manifest['collection_receipt']).parent;capture=checked(root,'COLLECTION.json')
    need(capture['collection_complete'] is True and capture['authority']==manifest['authority']
         and read(root,'collection')['started']>=epoch(CALENDAR['not_before']), 'recovery fresh complete collection')
    from recovery_stop import verify_power
    old_campaign=Path(manifest['old_campaign']);fallback=Path(manifest['old_fallback'])
    proof=verify_power(plan,fallback)
    stop=read(fallback,'stop-intent')
    cred=credential_evidence(plan,old_campaign)
    transitions=[transition(plan,old_campaign,'start'),{'intent':{'action':'stop','candidate':plan['candidate'],
        'owner':plan['owner'],'cluster_id':stop['target']},'state_verified':True}]
    import prospective
    reader=lambda name:read(root,name)
    current=prospective.current_state(plan,reader,'Stopped')
    activity=prospective.activity(plan,reader,capture['finished'],transitions=transitions,
        prior=cred['baseline_event_hashes'],credential=cred,credential_required=True)
    need(activity['audit_complete'],'current predecessor activity not completely explained')
    reference=max(reader('collection')['finished'],reader('activity')['finished'],reader('node-activity')['finished'])
    return {'version':VERSION,'eligible':True,'state_valid':True,'activity_complete':True,'errors':[],
            'state':current,'activity':activity,'prior_startups':26,'prior_running_seconds':50797.86877322197,
            'power_verified_at':proof['completed']['wall'],'cooldown_reference':reference,
            'earliest_successor_entry':reference+1800,'historical_audit_recertified':False,
            'historical_uncertainty_unchanged':True,'retained_costs_carried_once':True}


def handoff(plan):
    from m2_recovery_contract import managed_contract
    replacement=plan.get('m2_recovery',{}).get('replacement')
    if replacement:
        from m2_recovery_successor import verify as verify_successor
        record=json.loads(bound(replacement).read_bytes());result=verify_successor(plan,record)
        from m2_completion_successor import VERSION as completed_preallocation, activity_reference
        if record['version'] == completed_preallocation:
            return activity_reference(record['collection']),result
        root=bound(record['collection']).parent
        return json.loads((root/'activity.json').read_bytes()),result
    rule=managed_contract(plan);manifest=json.loads(bound(rule['handoff']).read_bytes())
    if plan['task_budget']['version']=='m2-doc-completion-task-budget-v1':
        from m2_completion_entry import grade
        need(manifest['version']=='m2-doc-completion-handoff-v1' and manifest['authority']==rule['authority']
             and manifest['predecessor']==plan['task_budget']['predecessor'], 'completion handoff authority/history')
        from m2_recovery_access import carried_plan
        carried_plan(plan)
        current=grade(plan['m12']['stage_ledger'],manifest['collection_receipt'])
        return json.loads((bound(manifest['collection_receipt']).parent/'activity.json').read_bytes()),current
    need(manifest['authority']==rule['authority'],'recovery handoff authority binding')
    prior=json.loads(bound(manifest['replay_plan']).read_bytes())
    for k in ('subscription_id','tenant_id','user_object_id_sha256','resource_inventory','group_inventory','azure_context'):
        need(plan[k]==prior[k], 'recovery handoff operator/resource mismatch')
    need(manifest['acceptance']==authority(rule['authority'])['historical_acceptance'], 'recovery handoff acceptance differs')
    result=verify(manifest)
    root=bound(manifest['collection_receipt']).parent
    return json.loads((root/'activity.json').read_bytes()),result


def verify_budget(plan):
    from reliops.experiments.m12_stage import Stage
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        stage.policy(historical=True)
        windows=[e for e in stage.events if e['event']=='m2_recovery_window']
        reads=[e for e in stage.events if e['event']=='m2_recovery_read']
        need(len(windows)<=24 and len(reads)<=1440,'recovery total read/window ceiling')
        for ordinal in range(1,5):
            need(sum(e['ordinal']==ordinal for e in windows)<=6 and sum(e['ordinal']==ordinal for e in reads)<=360,
                 'recovery ordinal read/window ceiling')
        return {'windows':len(windows),'dispatched_cli_reads':len(reads),
                'reserved_cli_reads':len(reads),'qualified_candidates':sum(e['event']=='m12_qualified' for e in stage.events)}
    finally:stage.close()


def prior_lifecycle(plan, before_campaign=None):
    """Regrade all completed lifecycle campaigns before the research batch.

The frozen recovery policy forbids a same-candidate repair after a cell was
allocated. Thus this prefix never changes beneath already admitted cells.
"""
    from reliops.experiments.m12_stage import Stage
    from prospective_io import regrade_campaign,checked,read
    from m12_plan import load,ROOT
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        closed={e['campaign'] for e in stage.events if e['event']=='m12_campaign_closed'}
        completion = plan['task_budget']['version'] == 'm2-doc-completion-task-budget-v1'
        lifecycle_receipts = {}
        if completion:
            for e in stage.events:
                if e['event'] == 'm2_recovery_lifecycle_admitted' and e['candidate'] == plan['candidate']:
                    need(e['campaign'] not in lifecycle_receipts, 'duplicate lifecycle prefix admission')
                    lifecycle_receipts[e['campaign']] = e['evidence']
        campaigns=[]
        for e in stage.events:
            if e['event']!='m12_campaign' or e['candidate']!=plan['candidate']:continue
            if e['campaign']==str(before_campaign):break
            if e['kind']=='lifecycle' and e['campaign'] in closed:campaigns.append(e['campaign'])
        if completion and before_campaign is None:
            need(set(campaigns) == set(lifecycle_receipts), 'normal lifecycle prefix membership differs')
    finally:stage.close()
    reference,result=handoff(plan);hashes=result['activity']['event_hashes'];anchor=result['cooldown_reference']
    from m2_recovery_contract import route
    module=load('recovery_prefix_reducer',ROOT/'scripts/m2/campaign_audit.py')
    for campaign in campaigns:
        _,batch=route(plan,campaign);initial,advance=module.for_plan(plan)
        state=initial(plan['candidate'],plan['owner'],True);previous='0'*64
        for index,path in enumerate(sorted(Path(batch).glob('event-*.json')),1):
            e=json.loads(path.read_bytes());body={k:v for k,v in e.items() if k!='sha256'}
            need(e['sequence']==index and e['previous']==previous and digest(body)==e['sha256'],'lifecycle prefix journal')
            state=advance(state,e['action'],clock=e['clock'],**e['data']);need(state==e['state'],'lifecycle prefix replay')
            previous=e['sha256']
        need(not state['closed'] and not state['attempts'] and len(state['campaigns'])==1,'invalid lifecycle prefix')
        if completion:
            receipt_path = bound(lifecycle_receipts[campaign])
            receipt = json.loads(receipt_path.read_bytes())
            need(receipt['candidate'] == plan['candidate'] and receipt['campaign'] == campaign and
                 receipt['batch'] == batch and receipt['normal_lifecycle_admitted'] is True and
                 receipt['journal_sha256'] == previous, 'normal lifecycle prefix receipt differs')
        last=state['campaigns'][0];need(last['audit_status']=='finalized','lifecycle prefix audit incomplete')
        hashes=regrade_campaign(plan,Path(campaign),last,prior=hashes)['event_hashes']
        audit,=[Path(n) for n in last['audit_evidence'] if n.endswith('/audit.json')]
        checked(audit.parent,'audit.json');reference=read(audit.parent,'activity')
        anchor=max(anchor,reference['finished'],last['power_anchor']['wall'])
    return reference,hashes,anchor


def research_entry(plan, collection_reference):
    """Independently grade a complete stopped collection after normal lifecycle."""
    from prospective_io import checked,read
    from reliops.experiments.m12_stage import Stage
    from reliops.experiments.m2_recovery_policy import lifecycle_admitted
    from m2_recovery_lifecycle import aggregate
    stage=Stage(plan['m12']['stage_ledger'])
    try:admitted=lifecycle_admitted(stage,plan['candidate'])
    finally:stage.close()
    need(aggregate(plan,admitted['campaign'])==json.loads(bound(admitted['evidence']).read_bytes()),
         'independent normal lifecycle admission differs')
    _,prior,anchor=prior_lifecycle(plan)
    root=bound(collection_reference).parent;c=checked(root,'COLLECTION.json')
    need(c['collection_complete'] and c['authority']==plan['task_budget']['authority']
         and c['origin']['sha256']==digest(bound(c['origin']).read_bytes())
         and json.loads(bound(c['origin']).read_bytes())==plan
         and read(root,'collection')['started']>anchor
         and c['egress']['sources_agree'] and c['egress']['matches_saved_binding'],
         'fresh post-lifecycle complete entry/binding required')
    from m12_audit import completion
    if completion(plan):
        from m2_completion_capture import verify
        verify(plan,root)
    import prospective
    reader=lambda name:read(root,name)
    state=prospective.current_state(plan,reader,'Stopped')
    activity=prospective.activity(plan,reader,c['finished'],prior=prior)
    need(activity['audit_complete'],'post-lifecycle activity incomplete')
    reference=max(reader('collection')['finished'],reader('activity')['finished'],reader('node-activity')['finished'])
    return {'version':'m2-doc-recovery-research-entry-v1','candidate':plan['candidate'],
            'lifecycle':admitted['evidence'],'collection':collection_reference,
            'state':state,'activity':activity,'earliest_entry':reference+1800}


def publish_research_entry(plan, collection_reference, output):
    from production_preactivation import save,ref
    from reliops.experiments.m12_stage import Stage
    result=research_entry(plan,collection_reference);save(Path(output),result)
    stage=Stage(plan['m12']['stage_ledger'])
    try:stage.append('m2_recovery_research_entry',candidate=plan['candidate'],evidence=ref(output))
    finally:stage.close()
    return result


def require_research_entry(plan):
    import time
    from reliops.experiments.m12_stage import Stage
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        entries=[e for e in stage.events if e['event']=='m2_recovery_research_entry' and e['candidate']==plan['candidate']]
        need(entries,'fresh complete post-lifecycle entry missing')
        record=json.loads(bound(entries[-1]['evidence']).read_bytes())
    finally:stage.close()
    need(record==research_entry(plan,record['collection']) and time.time()>=record['earliest_entry'],
         'post-lifecycle entry differs or stopped cooldown pending')
    return record
