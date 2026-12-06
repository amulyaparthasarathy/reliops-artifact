"""Read-only recovery handoff verification; never admits a closed experiment.

The manifest binds a failed campaign, a separately authorized stop-only recovery,
and one bounded activity collection. Unsupported events remain failures. This
module does not dispatch commands or create a prospective baseline.
"""
import json
import pathlib
import readiness_policy as p
import prospective as v
from prospective_io import checked,read,transition
from recovery_stop import verify_power,target
from startup_accounting import evidence as credential_evidence


def bound(manifest,key):
    record=manifest[key];path=pathlib.Path(record['path'])
    p.need(path.is_absolute() and not path.is_symlink() and p.sha(path.read_bytes())==record['sha256'],'handoff binding changed: '+key)
    return path


def task_snapshot(plan,manifest,*,development=False):
    """A shared task grows; the closed predecessor's exact prefix cannot change."""
    record=json.loads(bound(manifest,'task_ledger_snapshot').read_bytes())
    source=pathlib.Path(plan['task_budget']['root']);root=pathlib.Path(record['root'])
    p.need(record['source']==str(source) and root.is_relative_to(bound(manifest,'task_ledger_snapshot').parent if development else pathlib.Path(manifest['failed_plan']['path']).parent),
           'task snapshot source/location')
    paths=sorted(root.glob('event-*.json'));live=sorted(source.glob('event-*.json'))
    p.need(paths and {f.name:p.sha(f.read_bytes()) for f in root.iterdir() if f.is_file()}==record['files'] and
           [f.name for f in paths]==[f.name for f in live[:len(paths)]], 'task snapshot membership/prefix')
    for f in paths:
        p.need(not f.is_symlink() and f.read_bytes()==(source/f.name).read_bytes(),'task predecessor prefix changed')
    last=json.loads(paths[-1].read_bytes())
    p.need(last['action']=='settle' and last['data']['campaign']==manifest['failed_campaign'],
           'task snapshot lacks predecessor settlement')
    from task_budget import state
    state(plan)  # Independently validate the growing complete authority/hash chain.
    return root


def verify(manifest,*,allow_pending=False):
    if manifest['version']=='m2-doc-operational-handoff-v1':
        from m2_doc_contract import handoff
        return handoff(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm2-retired-stage-successor-v1':
        from m2_retired_successor import handoff
        return handoff(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm2-terminal-parent-successor-v1':
        from m2_terminal_successor import handoff
        return handoff(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm12-terminal-publication-successor-v1':
        from m12_terminal_successor import handoff
        return handoff(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm12-result-publication-successor-v1':
        from m12_result_successor import handoff
        return handoff(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm12-retirement-wait-successor-v1':
        from m12_engineering_successor import handoff
        return handoff(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm2-admitted-m1-handoff-v1':
        from m2_handoff import verify as m2_verify
        return m2_verify(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm12-allocated-scientific-successor-v1':
        from m12_scientific_successor import handoff
        return handoff(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm1-m2-operational-handoff-v2':
        from m12_successor import handoff
        return handoff(manifest,allow_pending=allow_pending)
    if manifest['version'] == 'm1-m2-operational-handoff-v1':
        from m12_plan import verify_handoff
        return verify_handoff(manifest,allow_pending=allow_pending)
    if manifest.get('version') in ('p7-operational-handoff-v1','p7-operational-handoff-v2'):
        from p7_handoff import verify as p7_verify
        return p7_verify(manifest,allow_pending=allow_pending)
    if manifest.get('version')=='shared-a-operational-handoff-v1':
        from shared_a_handoff import verify as shared_verify
        return shared_verify(manifest,allow_pending=allow_pending)
    v6=manifest['version']=='p5-operational-handoff-v6'
    p.need(v6 or 'historical_acknowledgement' not in manifest,'acknowledgement requires distinct handoff v6')
    v5=v6 or manifest['version']=='p5-operational-handoff-v5'
    v4=v5 or manifest['version']=='p5-operational-handoff-v4'
    v3=v4 or manifest['version']=='p5-operational-handoff-v3'
    v2=manifest['version']=='p5-operational-handoff-v2'
    p.need(v3 or v2 or manifest['version']=='p5-operational-handoff-v1','handoff version')
    predecessor=None
    if v2 or v3:
        predecessor=verify(json.loads(bound(manifest,'previous').read_bytes()))
        p.need(predecessor['eligible'],'previous operational handoff incomplete')
    plan_path=bound(manifest,'failed_plan');plan=json.loads(plan_path.read_bytes())
    old=pathlib.Path(manifest['failed_campaign']);recovery=pathlib.Path(manifest.get('recovery_root',str(old)))
    inventory_path=bound(manifest,'failed_terminal_inventory')
    inventory=json.loads(inventory_path.read_bytes());base=plan_path.parent
    roots=(old,pathlib.Path(plan['batch_root']),recovery) if v2 else (old,pathlib.Path(plan['batch_root']))
    if v3:
        ledger=task_snapshot(plan,manifest,development=v5) if v4 and 'task_ledger_snapshot' in manifest else pathlib.Path(plan['task_budget']['root'])
        roots=(old,pathlib.Path(plan['batch_root']),ledger)
    completed=[pathlib.Path(x) for x in manifest.get('completed_campaigns',[])] if v5 else []
    if v5:
        p.need(str(old) in plan['campaign_paths'] and completed==[pathlib.Path(x) for x in plan['campaign_paths'][:plan['campaign_paths'].index(str(old))]],'development campaign membership/order')
        roots=tuple(completed)+roots
    actual={(str(f) if v5 else str(f.relative_to(base))) for root in roots
            for f in root.rglob('*') if f.is_file()}
    p.need(actual==set(inventory),'failed terminal inventory membership changed')
    for name,record in inventory.items():
        p.need(pathlib.Path(name).is_absolute() if v5 else not pathlib.Path(name).is_absolute() and '..' not in pathlib.Path(name).parts,'old inventory path')
        f=pathlib.Path(name) if v5 else base/name;p.need(not f.is_symlink() and f.stat().st_size==record['bytes'] and p.sha(f.read_bytes())==record['sha256'],'failed evidence changed')
    if 'shared_a' in plan:
        import importlib.util
        spec=importlib.util.spec_from_file_location('shared_failed_handoff_audit',p.ROOT/'scripts/shared_a/campaign_audit.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        initial,advance=module.initial,module.advance
    else:
        from campaign_audit import initial,advance
    state=initial(plan['candidate'],plan['owner'],True);previous='0'*64
    for i,path in enumerate(sorted(pathlib.Path(plan['batch_root']).glob('event-*.json')),1):
        e=json.loads(path.read_bytes());body={k:x for k,x in e.items() if k!='sha256'}
        p.need(e['sequence']==i and e['previous']==previous and p.digest(body)==e['sha256'],'failed batch chain')
        state=advance(state,e['action'],clock=e['clock'],**e['data']);p.need(state==e['state'],'failed batch replay');previous=e['sha256']
    prior_activity=predecessor['activity']['event_hashes'] if predecessor else None
    completed_seconds=0
    if v5:
        p.need(len(state['campaigns'])==len(completed)+1,'development campaign accounting')
        from prospective_stop import verify_power_only
        from prospective_io import regrade_campaign
        for index,campaign in enumerate(completed):
            prior_activity=regrade_campaign(plan,campaign,state['campaigns'][index],prior=prior_activity)['event_hashes']
            completed_seconds+=verify_power_only(campaign)['completed_local']-p.epoch((campaign/'commands/start.start').read_text().strip())
        from engineering import verify_closed_development
        verify_closed_development(plan,state,manifest)
    elif v4:
        from engineering import verify_failed_pre_fault
        verify_failed_pre_fault(plan,state,manifest)
    else:
        p.need(state['closed'] and len(state['campaigns'])==1 and not state['attempts'] and not state['witnesses'],'handoff requires failed pre-incident batch')
    if v3:
        from prospective_stop import verify_power_only
        p.need(bound(manifest,'recovery_power')==old/'power-proof/power.json','normal power locator')
        normal=verify_power_only(old)
        vm,=[x['id'].lower() for x in plan['resource_inventory']['node-resources'] if x['type'].lower()=='microsoft.compute/virtualmachinescalesets']
        p.need(normal['candidate']==plan['candidate'] and normal['cluster_id']==target(plan).lower() and
               normal['vmss_id']==vm and p.resource_projection(read(old/'power-proof','retained-resources'),plan)==
               p.resource_projection(plan['resource_inventory']['node-resources'],plan),'normal power candidate/target/retained inventory')
        power={'completed':{'wall':normal['completed_local']}}
    else:
        p.need(bound(manifest,'recovery_power')==recovery/'power-proof.json','recovery power locator')
        power=verify_power(plan,recovery)
        authority=bound(manifest,'recovery_authority')
        p.need(read(recovery,'binding')['authority_sha256']==p.sha(authority.read_bytes()) and
               read(recovery,'binding')['plan_sha256']==p.sha(plan_path.read_bytes()),'recovery authority binding')
        a=json.loads(authority.read_bytes())
        p.need(a['owner_approved'] is True and a['owner']==plan['owner'] and a['predecessor']==str(old),'recovery owner/predecessor')
    start=transition(plan,old,'start')
    command=json.loads((old/'commands/start.command.json').read_bytes())
    p.need(command==['az','aks','start','--subscription',plan['subscription_id'],'--resource-group',p.GROUPS[0],'--name',p.CLUSTER,'--no-wait'] and
           int((old/'commands/start.exit').read_text())==0,'failed startup command receipt')
    started=p.epoch((old/'commands/start.start').read_text().strip())
    # Shell command stamps have one-second precision, like credential receipts.
    p.need(int(start['intent']['observed_local'])<=started and started<power['completed']['wall'],'start/recovery order')
    credential=credential_evidence(plan,old)
    p.need(credential and credential['result']['exit_code']==0,'failed startup credential receipt')
    # A Running observation plus successful command/credential receipts is only
    # operational evidence. It never supplies Gate B, activation or reset grades.
    observations=[json.loads(x.read_bytes()) for x in old.glob('aks-poll-*.json')]
    p.need(any(x.get('id','').lower()==target(plan).lower() and x.get('powerState',{}).get('code')=='Running' and x.get('provisioningState')=='Succeeded' for x in observations),'failed startup Running observation absent')
    root=bound(manifest,'collection_receipt').parent;capture=checked(root,'capture.json')
    if 'operational_rule' in manifest:
        # Explicit new rule; old manifest/plan/results remain reproducible.
        plan=dict(plan,managed_lifecycle=manifest['operational_rule'],financial_policy='p5-financial-readiness-v2')
        authority=bound({'authority':plan['managed_lifecycle']['authority']},'authority')
    if v2 or v3:
        from startup_inputs import validate
        plan=dict(plan,startup_inputs=manifest['startup_inputs'],retained_namespace_uids=manifest['retained_namespace_uids'],
                  closure=plan['closure']|manifest['startup_input_files'])
        validate(plan)
    evaluated=capture['evaluated'];reader=lambda n:read(root,n)
    result={'version':manifest['version'],'failed_batch_remains_closed':True,'experimental_admission':False,
        'prior_startups':len(completed)+1+(predecessor['prior_startups'] if predecessor else 0),
        'prior_running_seconds':completed_seconds+power['completed']['wall']-started+(predecessor['prior_running_seconds'] if predecessor else 0),
        'started':started,'power_verified_at':power['completed']['wall'],
        'recovery_power_sha256':manifest['recovery_power']['sha256'],'credential_receipt_sha256':p.digest(credential),
        'state_valid':False,'activity_complete':False,'eligible':False,'errors':[]}
    try:result['state']=v.current_state(plan,reader,'Stopped');result['state_valid']=True
    except (ValueError,KeyError,TypeError) as exc:result['errors'].append({'phase':'current-state','reason':str(exc)})
    if v3:stop=transition(plan,old,'stop')
    else:
        stop_intent=read(recovery,'stop-intent')
        stop={'intent':{'action':'stop','candidate':plan['candidate'],'owner':plan['owner'],
                       'cluster_id':stop_intent['target'],'observed_local':stop_intent['clock']['wall']},'state_verified':True}
    try:
        if v6:
            from exact_activity_ack import acknowledge
            acknowledged=acknowledge(manifest,plan,reader,evaluated,power['completed']['wall'])
            prior_activity=(prior_activity or credential['baseline_event_hashes'])|acknowledged
            result['historical_acknowledgement']={'reference':manifest['historical_acknowledgement'],
                'event_hashes':acknowledged,'historical_operations_certified':False,
                'experimental_mutation_exception':False}
        result['activity']=v.activity(plan,reader,evaluated,transitions=[start,stop],
            prior=prior_activity if predecessor else credential['baseline_event_hashes'],credential=credential,credential_required=True,allow_pending=allow_pending)
        result['activity_complete']=result['activity']['audit_complete']
    except (ValueError,KeyError,TypeError) as exc:result['errors'].append({'phase':'activity','reason':str(exc)})
    result['cooldown_reference']=max(power['completed']['wall'],reader('activity')['finished'],max(reader('node-activity')['finished'],reader('collection')['finished']) if v3 else 0)
    result['earliest_successor_entry']=result['cooldown_reference']+1800
    result['eligible']=result['state_valid'] and result['activity_complete']
    if predecessor:
        p.need(predecessor['power_verified_at']<started and result['prior_startups']==plan['managed_lifecycle']['prior_startups'],
               'operational predecessor order/startup count')
        result['previous_handoff_sha256']=manifest['previous']['sha256']
        result['all_failed_batches_remain_closed']=True
    return result


def cumulative_forecast(plan,prior_running_seconds,remaining_startups=2):
    """Every remaining shared startup slot plus its 30-minute fallback reserve."""
    policy=p.contract(plan);p.number(prior_running_seconds)
    p.need(isinstance(remaining_startups,int) and 0<=remaining_startups<=(plan['m12']['policy']['startups'] if 'm12' in plan else 12 if plan.get('managed_lifecycle',{}).get('version')=='p7-managed-lifecycle-v1' else 4 if plan.get('managed_lifecycle',{}).get('version')=='shared-a-managed-lifecycle-v3' else 6 if plan.get('managed_lifecycle',{}).get('version')=='shared-a-managed-lifecycle-v2' else 8 if plan.get('managed_lifecycle',{}).get('version')=='p5-managed-lifecycle-v5' else 5 if plan.get('managed_lifecycle',{}).get('version')=='p5-managed-lifecycle-v4' else 3 if 'startup_publication' in plan else 2),'remaining startup allowance')
    future_hours=remaining_startups*policy['hours_per_campaign']
    fallback_hours=remaining_startups*.5
    compute=2*policy['node_hour']*(prior_running_seconds/3600+future_hours+fallback_hours)
    retained=policy['planning_hours']*(policy['load_balancer_hour']+policy['ipv4_hour'])
    transfer=policy['transfer_allowance_gb']*policy['transfer_and_processing_gb']
    incremental=round((compute+retained+transfer+policy['fixed_uncertainty_usd'])*policy['multiplier'],6)
    aggregate=round(plan['commitments']['project_bound_usd']+plan['commitments']['other_commitments_usd']+incremental,6)
    stage={}
    if plan.get('managed_lifecycle',{}).get('version')=='p7-managed-lifecycle-v1':
        prior=plan['task_budget']['prior_running_seconds']
        stage_bound=round(2*policy['node_hour']*((prior_running_seconds-prior)/3600+future_hours+fallback_hours)*policy['multiplier'],6)
        p.need(0<=stage_bound<=40,'P7 Azure stage commitment ceiling')
        stage={'p7_incremental_compute_bound_usd':stage_bound,'p7_azure_ceiling_usd':40,'retained_costs_carried_once':True}
    if 'm12' in plan:
        prior=plan['task_budget']['prior_running_seconds']
        stage_bound=round(2*policy['node_hour']*((prior_running_seconds-prior)/3600+future_hours+fallback_hours)*policy['multiplier'],6)
        successor=plan['m12']['policy']['version']=='m2-successor-stage-v1'
        extension=96*(policy['load_balancer_hour']+policy['ipv4_hour'])*policy['multiplier'] if successor else 0
        ceiling=40 if successor or plan['m12']['policy']['version'] in ('m2-doc-recovery-stage-v1','m2-doc-completion-stage-v1') else 35
        p.need(0<=stage_bound+extension<=ceiling,'M1/M2 Azure stage commitment ceiling')
        stage={'m12_incremental_compute_bound_usd':stage_bound,'m12_azure_ceiling_usd':ceiling,
               'retained_costs_carried_once':True}
        if successor:stage.update(retained_extension_usd=round(extension,6),successor_stage_azure_bound_usd=round(stage_bound+extension,6))
    return stage|{'prior_running_seconds':prior_running_seconds,'future_campaign_hours':future_hours,
        'future_fallback_hours':fallback_hours,'incremental_bound_usd':incremental,'aggregate_bound_usd':aggregate,
        'incremental_ceiling_usd':policy['task_ceiling_usd'],'aggregate_ceiling_usd':policy['project_allocation_usd'],
        'eligible':incremental<=policy['task_ceiling_usd'] and aggregate<=policy['project_allocation_usd'],
        'billing':None,'forecast_is_not_invoice':True,'transfer_allowance_is_not_network_quota':True}
