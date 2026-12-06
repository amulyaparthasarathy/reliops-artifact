"""Fresh P7 baseline from a sealed, independently admitted shared-A checkpoint."""
import importlib.util,json,pathlib,copy
import readiness_policy as p
from operational_handoff import bound
from prospective_io import checked,read,regrade_campaign
from prospective_stop import verify_power_only
import prospective as v

# Reuse pure predecessor computation only after rehashing every sealed private
# byte and every file in its execution closure. Fresh state/activity is never
# cached. This avoids repeatedly replaying the historical graph inside Gate A.
_PREDECESSOR_CACHE={}
INVENTORY_SHA256='40dd91d45b7804468cf48bafdce8d1504c7f8a4022b3125e748317a48f4f8fa0'

def predecessor_key(old,manifest):
    inventory_path=bound(manifest,'shared_checkpoint').parent/'FINAL_INVENTORY.json'
    raw=inventory_path.read_bytes();p.need(p.sha(raw)==INVENTORY_SHA256,'P7 predecessor inventory changed')
    inventory=json.loads(raw)['files'];actual={}
    for name,expected in inventory.items():
        path=pathlib.Path(name);p.need(not path.is_symlink(),'P7 predecessor evidence symlink')
        actual[name]=p.sha(path.read_bytes());p.need(actual[name]==expected,'P7 sealed predecessor evidence changed')
    for name in old['closure']:
        path=pathlib.Path(name)
        if path.exists():actual[name]=p.sha(path.read_bytes())
        else:actual[name]=None
    for path in pathlib.Path(old['task_budget']['root']).glob('event-*.json'):actual[str(path)]=p.sha(path.read_bytes())
    return p.digest(actual)

def predecessor(old,manifest,completion):
    key=predecessor_key(old,manifest)
    if key in _PREDECESSOR_CACHE:return copy.deepcopy(_PREDECESSOR_CACHE[key])
    spec=importlib.util.spec_from_file_location('p7_predecessor_admit',p.ROOT/'scripts/shared_a/admit.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    result=module.aggregate(pathlib.Path(old['batch_root']),old['candidate'],old['owner'],old)
    p.need(result==completion['admission'] and result['data_collection_complete'],'P7 predecessor regrade differs')
    state=json.loads(sorted(pathlib.Path(old['batch_root']).glob('event-*.json'))[-1].read_bytes())['state']
    # aggregate independently regraded these exact audit bytes above.
    final=state['campaigns'][-1]
    names=[name for name in final['audit_evidence'] if name.endswith('/audit.json')]
    if names:
        p.need(len(names)==1,'P7 predecessor final audit ambiguous');prior=json.loads(pathlib.Path(names[0]).read_bytes())['activity']['event_hashes']
    else:prior=checked(pathlib.Path(old['campaign_paths'][len(state['campaigns'])-1])/'prospective-terminal','phase.json')['activity']['event_hashes']
    from task_budget import audit
    counts=audit(old)
    power=verify_power_only(pathlib.Path(old['campaign_paths'][len(state['campaigns'])-1]))
    _PREDECESSOR_CACHE.clear();_PREDECESSOR_CACHE[key]=(prior,counts,power)
    return copy.deepcopy((prior,counts,power))

def verify(manifest,*,allow_pending=False):
    if manifest['version']=='p7-operational-handoff-v2':
        from p7_successor import handoff
        return handoff(manifest,allow_pending=allow_pending)
    old_path=bound(manifest,'admitted_plan');old=json.loads(old_path.read_bytes())
    completion=json.loads(bound(manifest,'task_complete').read_bytes())
    checkpoint=json.loads(bound(manifest,'shared_checkpoint').read_bytes())
    p.need(p.sha(old_path.read_bytes())=='6a4f08f7bd89fb7d47bc0c457f4d220a1b41b64e4bffbac8025d91599a5772da' and
           old['candidate']=='d6b3f9ae7ff384eb19180f98667bdbb2674d14ef931472d1e588a783da2464f2' and
           completion['execution_authority_ended'] is True and checkpoint['passed'] is True and
           checkpoint['A_candidate']==old['candidate'],'P7 completed predecessor binding')
    prior,counts,power=predecessor(old,manifest,completion)
    rule=manifest['operational_rule']
    p.need(rule['version']=='p7-managed-lifecycle-v1' and rule['prior_startups']==counts['cumulative_startups'],
           'P7 handoff consumption')
    from reliops.agent.p7_policy import AUTHORITY_SHA256,PROFILE,POLICY
    p.need(p.sha(bound({'authority':rule['authority']},'authority').read_bytes())==AUTHORITY_SHA256,'P7 submission binding')
    plan=dict(old,managed_lifecycle=rule,task_budget=manifest['prospective_task_budget'],p7=manifest['prospective_stage'],
              startup_inputs=manifest['startup_inputs'],retained_namespace_uids=manifest['retained_namespace_uids'],
              closure=old['closure']|manifest['startup_input_files'])
    plan['shared_a']=dict(old['shared_a'],version='p7-plan-v1',profile=PROFILE,policy=POLICY)
    plan.pop('historical_acknowledgement',None)
    from startup_inputs import validate
    validate(plan)
    root=bound(manifest,'collection_receipt').parent;capture=checked(root,'capture.json')
    p.need(capture.get('full') is True or allow_pending,'P7 full handoff collection required')
    reader=lambda n:read(root,n)
    current=v.current_state(plan,reader,'Stopped')
    activity=v.activity(plan,reader,capture['evaluated'],prior=prior,allow_pending=allow_pending)
    reference=max(power['completed_local'],reader('activity')['finished'],reader('node-activity')['finished'],reader('collection')['finished'])
    return {'version':manifest['version'],'eligible':activity['audit_complete'],'state_valid':True,
            'activity_complete':activity['audit_complete'],'errors':[],'state':current,'activity':activity,
            'prior_startups':counts['cumulative_startups'],'prior_running_seconds':counts['running_seconds'],
            'power_verified_at':power['completed_local'],'cooldown_reference':reference,
            'earliest_successor_entry':reference+1800,'predecessor_admitted':True,
            'predecessor_authority_retired':True,'historical_uncertainty_unchanged':True}
