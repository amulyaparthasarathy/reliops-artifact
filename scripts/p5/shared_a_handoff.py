"""Fresh read-only handoff from the admitted P5 checkpoint, never a reopened batch."""
import importlib.util,json,pathlib
import readiness_policy as p
from operational_handoff import bound
from prospective_io import checked,read,regrade_campaign
from prospective_stop import verify_power_only
import prospective as v


def verify(manifest,*,allow_pending=False):
    old_path=bound(manifest,'admitted_plan');old=json.loads(old_path.read_bytes())
    completion=json.loads(bound(manifest,'task_complete').read_bytes())
    p.need(old['candidate']=='930783be806b43fc6fd05d44e1d02acd9867d72a33a293fc2b05a679991b91ec' and
           p.sha(old_path.read_bytes())=='873c3ef153aa3c75b5cdd752d9832fa9682c1d6aa4e7f9a064f2f0b1d9ec3086' and
           completion['candidate']==old['candidate'] and completion['execution_authority_ended'] is True and
           completion['additional_startups_permitted']==0,'admitted predecessor/retired authority differs')
    root=pathlib.Path(old['batch_root'])
    spec=importlib.util.spec_from_file_location('shared_predecessor_admit',p.ROOT/'scripts/p5/admit.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    result=module.aggregate(root,old['candidate'],old['owner'],old)
    p.need(result['selector_lab_admitted'] and result['numeric_playbook_regression'],'predecessor admission absent')
    batch_state=json.loads(sorted(root.glob('event-*.json'))[-1].read_bytes())['state']
    prior=None
    for index,campaign in enumerate(batch_state['campaigns']):
        prior=regrade_campaign(old,pathlib.Path(old['campaign_paths'][index]),campaign,prior=prior)['event_hashes']
    from task_budget import audit
    counts=audit(old)
    p.need(counts['cumulative_startups']==7 and abs(counts['running_seconds']-12046.620823144913)<.000001,'historical accounting differs')
    rule=manifest['operational_rule']
    p.need(rule['version'] in ('shared-a-managed-lifecycle-v1','shared-a-managed-lifecycle-v2') and rule['prior_startups']==7,'new bounded operational rule required')
    bound({'authority':rule['authority']},'authority')
    plan=dict(old,managed_lifecycle=rule,startup_inputs=manifest['startup_inputs'],
              retained_namespace_uids=manifest['retained_namespace_uids'],closure=old['closure']|manifest['startup_input_files'])
    from reliops.agent.shared_a_calendar import CALENDAR,RESEARCH_CALENDAR
    plan['handoff_history_calendar']=RESEARCH_CALENDAR if rule['version']=='shared-a-managed-lifecycle-v2' else CALENDAR
    from startup_inputs import validate
    validate(plan)
    capture_root=bound(manifest,'collection_receipt').parent;capture=checked(capture_root,'capture.json')
    p.need(capture.get('full') is True or allow_pending,'shared handoff requires fresh full state')
    reader=lambda n:read(capture_root,n)
    state=v.current_state(plan,reader,'Stopped')
    activity=v.activity(plan,reader,capture['evaluated'],prior=prior,allow_pending=allow_pending)
    power=verify_power_only(pathlib.Path(old['campaign_paths'][len(batch_state['campaigns'])-1]))
    reference=max(power['completed_local'],reader('activity')['finished'],reader('node-activity')['finished'],reader('collection')['finished'])
    return {'version':manifest['version'],'eligible':activity['audit_complete'],'state_valid':True,
            'activity_complete':activity['audit_complete'],'errors':[],'state':state,'activity':activity,
            'prior_startups':7,'prior_running_seconds':counts['running_seconds'],
            'power_verified_at':power['completed_local'],
            'cooldown_reference':reference,'earliest_successor_entry':reference+1800,
            'predecessor_admitted':True,'predecessor_authority_retired':True,'historical_uncertainty_unchanged':True}
