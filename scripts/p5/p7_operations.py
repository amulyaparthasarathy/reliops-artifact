"""Trusted P7 orchestration joins. No implicit retry, authority or clock reset."""
import importlib.util,json,pathlib,time
from reliops.agent.p7_stage import Stage
from reliops.agent.p7_accounting import P7Ledger
from reliops.gateway.contract import digest
from reliops.agent.p7_policy import need
ROOT=pathlib.Path(__file__).resolve().parents[2]

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def activate_stage(plan,path,qualification,successor):
    stage=Stage(plan['p7']['stage_ledger'])
    try:stage.activate(plan['task_activation'],plan['candidate'],digest(path.read_bytes()),qualification['sha256'],successor)
    finally:stage.close()

def start_stage(plan,path,campaign):
    ordinal=plan['campaign_paths'].index(str(campaign))+1
    model=P7Ledger(plan['shared_a']['task_ledger'])
    try:need(model.ready(ordinal) and model.active_campaign()==ordinal,'P7 own campaign readiness required')
    finally:model.close()
    stage=Stage(plan['p7']['stage_ledger'])
    try:stage.start(plan['task_activation'],plan['candidate'],ordinal,plan={'path':str(path),'sha256':digest(path.read_bytes())},
                    path=str(campaign),clock=time.time())
    finally:stage.close()

def settle_stage(plan,campaign,seconds,ended,receipt,kind):
    ordinal=plan['campaign_paths'].index(str(campaign))+1;stage=Stage(plan['p7']['stage_ledger'])
    try:
        rows=[e for e in stage.unsettled_starts() if e['batch']==plan['task_activation'] and e['campaign']==ordinal]
        need(len(rows)==1 and 0<=seconds<=9000,'P7 running settlement')
        stage.append('p7_running_settlement',batch=plan['task_activation'],campaign=ordinal,
                     running_seconds=seconds,stopped_at=ended,proof={'path':str(receipt),'sha256':digest(receipt.read_bytes())},kind=kind)
    finally:stage.close()

def witness_intent(plan,campaign,root):
    ordinal=plan['campaign_paths'].index(str(campaign))+1;stage=Stage(plan['p7']['stage_ledger'])
    try:
        stage.require_batch(plan['task_activation'],plan['candidate'])
        rows=[e for e in stage.events if e['event']=='p7_witness']
        need(len(rows)<12 and sum(e['batch']==plan['task_activation'] for e in rows)<4 and
             not any(e['batch']==plan['task_activation'] and e['campaign']==ordinal for e in rows),'P7 witness allowance')
        stage.append('p7_witness',batch=plan['task_activation'],campaign=ordinal,root=str(root))
    finally:stage.close()

def close_campaign(plan,path,campaign):
    # Running settlement and finite audit are independently required by aggregate.
    module=load('p7_campaign_admit',ROOT/'scripts/p7/admit.py')
    result=module.aggregate(pathlib.Path(plan['batch_root']),plan['candidate'],plan['owner'],plan,partial=True)
    from recovery_stop import save
    output=campaign/'P7_CAMPAIGN_COMPLETE.json';save(output,result)
    ordinal=plan['campaign_paths'].index(str(campaign))+1;stage=Stage(plan['p7']['stage_ledger'])
    try:
        need(not stage.unsettled_starts(),'P7 unsettled startup before admission')
        stage.append('p7_campaign_closed',batch=plan['task_activation'],campaign=ordinal,admitted=True,
                     evidence={'path':str(output),'sha256':digest(output.read_bytes())})
    finally:stage.close()
    model=P7Ledger(plan['shared_a']['task_ledger'])
    try:model.append('p7_campaign_closed',campaign=ordinal,evidence=digest(result))
    finally:model.close()

def verify_successor(plan,previous,record):
    from operational_handoff import bound
    old_path=bound(record,'plan');old=json.loads(old_path.read_bytes())
    need(str(old_path)==previous['plan'] and record['plan']['sha256']==previous['plan_sha256'] and
         record['classification']=='verified_engineering_defect' and
         record['predecessor']==old['candidate'] and record['verified'] is True,'P7 engineering predecessor')
    failure=bound(record,'failure');proof=json.loads(bound(record,'technical_qualification').read_bytes())
    need(proof['reproduced_implementation_defect'] is True and proof['new_candidate']==plan['candidate'] and
         proof['old_candidate']==old['candidate'] and proof['failure_sha256']==digest(failure.read_bytes()) and
         proof['focused_regression_passed'] is True and proof['adverse_outcome_is_not_defect'] is True,
         'P7 engineering correction proof')
    from p7_successor import failed
    failed_record=json.loads(bound(record,'failed_predecessor').read_bytes())
    closed,_,_,_,_=failed(failed_record)
    need(closed['candidate']==old['candidate'] and failed_record['plan']==record['plan'],
         'P7 successor closed predecessor differs')
    from managed_lifecycle import handoff
    need(time.time()>=handoff(plan)[1]['earliest_successor_entry'],'P7 successor safe entry')
