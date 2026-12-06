"""Durable M2 activation and independently closed serial campaigns."""
import json
import pathlib
import time
from m12_plan import bound,need,digest,load,ROOT
from reliops.experiments.m12_stage import Stage
from reliops.agent.m2_accounting import M2Ledger


def activate(plan,path,replacement_record=None):
    if plan['task_budget']['version'] in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        need(replacement_record is None,'replacement is frozen in recovery plan')
        from m2_recovery_contract import activate as recovery
        return recovery(plan,path)
    if plan['task_budget']['version']=='m2-doc-task-budget-v1':
        need(replacement_record is None,'M2-DOC unexpected replacement')
        from m2_doc_contract import activate as documented
        return documented(plan,path)
    from m2_plan import validate,predecessor
    from m2_production import verify_receipt
    from managed_lifecycle import handoff
    from reliops.agent.shared_a_calendar import plan_remaining
    import task_budget as task
    validate(plan);qualification=verify_receipt(plan,path)
    old,result=predecessor(plan['m2']['m1'])
    plan_remaining(plan,'activate')
    need(time.time()>=handoff(plan)[1]['earliest_successor_entry'],'M2 stopped cooldown incomplete')
    with task.locked(plan):
        state,_=task.state(plan)
        need(plan['task_activation']==len(state['activations'])+1 and
             all(x['campaign'] in state['settlements'] for x in state['starts']),'M2 ordinal/unsettled exposure')
        successor=plan.get('task_budget',{}).get('version')=='m2-successor-task-budget-v1'
        if successor:
            need(replacement_record is None, 'unexpected retired-stage replacement record')
            if state['activations']:
                from m2_prestartup_successor import verify,record_entry,FIELD
                replacement=verify(plan,state['activations'][-1]);entry=plan[FIELD]
            else:
                need('m2_engineering_replacement' not in plan,'initial candidate has a replacement record')
                from m2_retired_successor import verify
                replacement=verify(plan);entry=plan['engineering_successor']
            stage=Stage(plan['m12']['stage_ledger'])
            try:
                stage.activate(plan['candidate'],'M2',{'path':str(path),'sha256':digest(path.read_bytes())},
                               predecessor_closeout=entry)
                if state['activations']:record_entry(stage,plan,replacement)
            finally:stage.close()
            task.append(plan,'activate',{'ordinal':plan['task_activation'],'plan':str(path),'plan_sha256':digest(path.read_bytes()),
                'candidate':plan['candidate'],'batch':plan['batch_root'],'campaigns':plan['campaign_paths'],
                'replacement_verified':True,'progression':('verified_M2_prestartup_successor' if state['activations'] else 'new_M2_only_stage_after_retirement'),
                'engineering_verification_sha256':digest(replacement),'production_qualification':qualification})
            return
        progression=state['activations'][-1]['candidate']==old['candidate']
        replacement=None
        if progression:
            need(replacement_record is None,'unexpected M1 progression replacement')
        else:
            from m2_terminal_successor import verify,VERSION
            reference=plan.get('engineering_successor')
            need(reference is not None,'M2 replacement requires verified engineering defect')
            record=json.loads(bound(reference).read_bytes())
            need(record['version']==VERSION and (replacement_record is None or replacement_record==record),
                 'M2 replacement requires verified engineering defect')
            replacement=verify(plan,state['activations'][-1],record)
        stage=Stage(plan['m12']['stage_ledger'])
        try:
            admitted=[e for e in stage.events if e['event']=='m12_m1_admitted']
            if progression:
                need(not admitted,'duplicate M1 admission')
                stage.append('m12_m1_admitted',candidate=old['candidate'],evidence=plan['m2']['m1']['admission'],
                             assignments=plan['m2']['assignments'])
            else:
                need(len(admitted)==1 and admitted[0]['candidate']==old['candidate'] and
                     admitted[0]['evidence']==plan['m2']['m1']['admission'] and
                     admitted[0]['assignments']==plan['m2']['assignments'],'M2 successor changes M1 admission/assignments')
            stage.activate(plan['candidate'],'M2',{'path':str(path),'sha256':digest(path.read_bytes())},
                           predecessor_closeout=plan['m2']['m1'] if progression else plan['engineering_successor'])
            if replacement is not None:
                stage.failed_campaign_successor(plan['candidate'],plan['engineering_successor'],replacement)
        finally:stage.close()
        task.append(plan,'activate',{'ordinal':plan['task_activation'],'plan':str(path),'plan_sha256':digest(path.read_bytes()),
            'candidate':plan['candidate'],'batch':plan['batch_root'],'campaigns':plan['campaign_paths'],
            'replacement_verified':True,'progression':'independently_admitted_M1' if progression else 'verified_M2_engineering_successor',
            **({'engineering_verification_sha256':digest(replacement)} if replacement else {}),
            'production_qualification':qualification})


def close_campaign(plan,path,campaign):
    from m2_recovery_contract import lifecycle
    if lifecycle(plan,campaign):
        from m2_recovery_lifecycle import close
        return close(plan,campaign)
    from recovery_stop import save
    result=load('m2_campaign_admission',ROOT/'scripts/m2/admit.py').aggregate(
        plan['batch_root'],plan['candidate'],plan['owner'],plan,partial=True)
    output=campaign/'M2_CAMPAIGN_COMPLETE.json';save(output,result)
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        need(not any(e['event']=='m12_campaign_closed' and e['campaign']==str(campaign) for e in stage.events),'duplicate M2 campaign closeout')
        stage.append('m12_campaign_closed',candidate=plan['candidate'],campaign=str(campaign),admitted=True,
                     evidence={'path':str(output),'sha256':digest(output.read_bytes())})
    finally:stage.close()
    model=M2Ledger(plan['shared_a']['task_ledger'])
    try:model.append('m2_campaign_closed',campaign=plan['campaign_paths'].index(str(campaign))+1,evidence=digest(result))
    finally:model.close()
