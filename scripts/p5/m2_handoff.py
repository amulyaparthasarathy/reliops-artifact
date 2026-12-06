"""Cold M1-to-M2 handoff; independently admitted targets, then fresh continuity."""
import json
import pathlib
from m12_plan import bound, need, managed_contract
from m2_plan import predecessor
from m12_successor import batch_state
from prospective_io import checked,read
import prospective as v

VERSION='m2-admitted-m1-handoff-v1'


def verify(manifest,*,allow_pending=False):
    need(manifest['version']==VERSION,'M2 handoff version')
    old,result=predecessor(manifest['admitted_m1'])
    state=batch_state(old)
    last=state['campaigns'][-1];campaign=pathlib.Path(old['campaign_paths'][len(state['campaigns'])-1])
    audit=[pathlib.Path(n) for n in last['audit_evidence'] if n.endswith('/audit.json')]
    if audit:
        need(len(audit)==1,'M1 final audit ambiguous')
        prior=checked(audit[0].parent,'audit.json')['activity']['event_hashes']
    else:prior=checked(campaign/'prospective-terminal','phase.json')['activity']['event_hashes']
    from task_budget import audit as account
    from prospective_stop import verify_power_only
    counts=account(old);power=verify_power_only(campaign)
    plan=dict(old)
    plan.update({k:manifest[k] for k in ('managed_lifecycle','task_budget','m12','handoff_history_calendar')})
    managed_contract(plan)
    need(plan['managed_lifecycle']['prior_startups']==counts['cumulative_startups'],'M2 startup carry')
    root=bound(manifest['collection_receipt']).parent;capture=checked(root,'capture.json')
    need(capture['full'] is True or allow_pending,'fresh complete M2 entry required')
    reader=lambda n:read(root,n)
    current=v.current_state(plan,reader,'Stopped')
    activity=v.activity(plan,reader,capture['evaluated'],prior=prior,allow_pending=allow_pending)
    reference=max(power['completed_local'],reader('activity')['finished'],reader('node-activity')['finished'],reader('collection')['finished'])
    return {'version':VERSION,'eligible':activity['audit_complete'],'state_valid':True,'errors':[],
            'state':current,'activity':activity,'activity_complete':activity['audit_complete'],
            'prior_startups':counts['cumulative_startups'],'prior_running_seconds':counts['running_seconds'],
            'power_verified_at':power['completed_local'],'cooldown_reference':reference,
            'earliest_successor_entry':reference+1800,'predecessor_admitted':True,
            'historical_uncertainty_unchanged':True}
