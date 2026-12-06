"""Publish one verified read-enabling transition; no candidate or live dispatch."""
import json,time
from pathlib import Path
from m12_plan import bound,need,load,ROOT
from reliops.experiments.m12_stage import Stage
from reliops.experiments.m2_seven_authority import resume


def publish(reference):
    r=json.loads(bound(reference).read_bytes())
    a=json.loads(bound(r['acceptance']).read_bytes())
    review=json.loads(bound(a['operation_review']).read_bytes())
    plan=json.loads(bound(review['plan']).read_bytes())
    from task_budget import locked,audit
    from reliops.agent.shared_a_calendar import plan_remaining
    launcher=load('seven_resume_lease_owner',ROOT/'scripts/m2/launch.py')
    with launcher.leases(plan),locked(plan):
        plan_remaining(plan,'campaign')
        stage=Stage(plan['m12']['stage_ledger'])
        try:
            resume(reference,stage.events)
            need(audit(plan)==r['verified_accounting'],'verified resume current accounting changed')
            need(not any(e['event']=='m2_recovery_resumed' for e in stage.events),'duplicate resume')
            event=stage.append('m2_recovery_resumed',evidence=reference,recorded_at=time.time())
            stage.policy()
            return event
        finally:stage.close()
