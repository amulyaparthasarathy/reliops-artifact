"""Independent zero-model normal-lifecycle admission; fallback never passes."""
import json
from pathlib import Path
from m12_plan import need, digest, load, ROOT
from m2_recovery_contract import route, lifecycle


def aggregate(plan, campaign):
    campaign = Path(campaign)
    need(lifecycle(plan,campaign), 'lifecycle admission requires typed route')
    kind,batch = route(plan,campaign)
    reducer = load('recovery_lifecycle_reducer',ROOT/'scripts/m2/campaign_audit.py')
    initial,advance = reducer.for_plan(plan)
    state = initial(plan['candidate'],plan['owner'],True); previous = '0'*64
    files = sorted(Path(batch).glob('event-*.json'))
    need(files, 'lifecycle journal missing')
    for index,path in enumerate(files,1):
        event = json.loads(path.read_bytes()); unsigned = {k:v for k,v in event.items() if k!='sha256'}
        need(not path.is_symlink() and event['sequence']==index and event['previous']==previous
             and digest(unsigned)==event['sha256'], 'lifecycle journal integrity')
        need(event['action'] not in ('attempt','witness','inject'), 'incident allocation on lifecycle route')
        state = advance(state,event['action'],clock=event['clock'],**event['data'])
        need(state==event['state'], 'lifecycle independent replay differs'); previous=event['sha256']
    need(not state['closed'] and not state['pending_reset'] and not state['attempts'] and not state['witnesses']
         and len(state['campaigns'])==1, 'lifecycle failure/incident allocation')
    record = state['campaigns'][0]
    need(record['shutdown_verified'] and record['audit_status']=='finalized'
         and record['publication_status']=='ready', 'normal lifecycle publication/power/audit incomplete')
    from prospective_stop import verify_power
    from prospective_io import checked,regrade_campaign
    need(verify_power(campaign)==record['shutdown_evidence'], 'lifecycle normal power proof differs')
    for name,h in record['audit_evidence'].items():
        path=Path(name)
        need(path.is_relative_to(campaign) and not path.is_symlink() and digest(path.read_bytes())==h,
             'lifecycle finite audit evidence changed')
        if path.name=='audit.json':checked(path.parent,'audit.json')
    from m2_recovery_entry import prior_lifecycle
    activity = regrade_campaign(plan,campaign,record,prior=prior_lifecycle(plan,campaign)[1])
    need(activity['audit_complete'], 'lifecycle independent activity incomplete')
    from task_budget import audit as task_audit,state as task_state
    task_audit(plan); task,_=task_state(plan)
    activation,=[x for x in task['activations'] if x['candidate']==plan['candidate']]
    from m12_plan import bound
    need(json.loads(bound({'path':activation['plan'],'sha256':activation['plan_sha256']}).read_bytes())==plan,
         'lifecycle activated source/plan binding differs')
    start,=[x for x in task['starts'] if x['campaign']==str(campaign)]
    need(start['activation']==activation['ordinal'] and task['settlements'][str(campaign)]['kind']=='normal',
         'lifecycle original-power settlement missing')
    from reliops.experiments.m12_stage import Stage
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        stage.policy(historical=True)
        allocation,=[e for e in stage.events if e['event']=='m12_campaign' and e['campaign']==str(campaign)]
        need(allocation['candidate']==plan['candidate'] and allocation['kind']=='lifecycle',
             'lifecycle stage allocation differs')
        need(not any(e['event']=='m12_model_hold' and e.get('campaign')==str(campaign)
                     or e['event']=='m12_cell' and e.get('root','').startswith(str(campaign)+'/')
                     for e in stage.events), 'lifecycle has model/cell allocation')
    finally:stage.close()
    need(not list(campaign.glob('incident-*')) and not list(campaign.glob('witness-*')),
         'lifecycle contains incident evidence')
    return {'version':'m2-doc-recovery-lifecycle-admission-v1','candidate':plan['candidate'],
            'campaign':str(campaign),'batch':batch,'journal_sha256':previous,
            'normal_lifecycle_admitted':True,'fallback_only':False,'model_requests':0,
            'evaluated_cells':0,'activity':activity,'normal_audit_recertification_of_predecessor':False}


def close(plan, campaign):
    from production_preactivation import save,ref
    result=aggregate(plan,campaign)
    path=Path(campaign)/'LIFECYCLE_ADMITTED.json';save(path,result)
    from reliops.experiments.m12_stage import Stage
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        need(not any(e['event']=='m12_campaign_closed' and e['campaign']==str(campaign) for e in stage.events),
             'lifecycle campaign already closed')
        stage.append('m12_campaign_closed',candidate=plan['candidate'],campaign=str(campaign),admitted=True,evidence=ref(path))
        stage.append('m2_recovery_lifecycle_admitted',candidate=plan['candidate'],campaign=str(campaign),evidence=ref(path))
    finally:stage.close()
    return result
