#!/usr/bin/env python3
"""Pure P5 financial/activity readiness. No credentials, subprocess or network."""
import datetime as dt
import hashlib
import json
import math
import pathlib
from collections import Counter
from urllib.parse import urlencode, urlsplit, parse_qs, unquote

ROOT = pathlib.Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT/'configs/p5/readiness-v1.json'
FINANCIAL = 'p5-financial-readiness-v1'
ACTIVITY = 'p5-activity-readiness-v1'
PLAN = 'p5-execution-plan-v3'
GROUPS = ('withheld-resource-group.invalid', 'withheld-node-resource-group.invalid')
CLUSTER = 'withheld-cluster-name.invalid'
NOTIFICATION = 'microsoft.advisor/recommendations/available/action'
STOP = 'microsoft.containerservice/managedclusters/stop/action'


def need(ok, reason):
    if not ok: raise ValueError(reason)


def epoch(value):
    stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    need(stamp.tzinfo is not None, 'timestamp lacks timezone')
    return stamp.timestamp()


def iso(value): return dt.datetime.fromtimestamp(value, dt.timezone.utc).isoformat().replace('+00:00', 'Z')
def digest(value): return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
def sha(raw): return hashlib.sha256(raw).hexdigest()
def number(value):
    need(isinstance(value, (int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>=0, 'invalid financial number')
    return value


def contract(plan):
    need(plan.get('version') in (PLAN, 'p5-execution-plan-v4','p5-execution-plan-v5','p5-execution-plan-v6','p5-execution-plan-v7'), 'P5 readiness plan version')
    if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'):
        import prospective
        prospective.contract(plan)
    managed='managed_lifecycle' in plan
    if managed:
        from managed_lifecycle import contract as managed_contract
        managed_contract(plan)
    research=managed and plan['managed_lifecycle']['version'] in ('shared-a-managed-lifecycle-v2','shared-a-managed-lifecycle-v3','p7-managed-lifecycle-v1','m1-m2-managed-lifecycle-v1','m2-successor-managed-lifecycle-v1','m2-doc-managed-lifecycle-v1','m2-doc-recovery-managed-lifecycle-v1','m2-doc-completion-managed-lifecycle-v1')
    policy = json.loads((ROOT/'configs/p5/readiness-research-v1.json' if research else ROOT/'configs/p5/readiness-managed-v1.json' if managed else POLICY_PATH).read_text())
    successor=plan.get('managed_lifecycle',{}).get('version') in ('m2-successor-managed-lifecycle-v1','m2-doc-managed-lifecycle-v1','m2-doc-recovery-managed-lifecycle-v1','m2-doc-completion-managed-lifecycle-v1')
    if successor:policy=json.loads((ROOT/'configs/p5/readiness-m2-successor-v1.json').read_text())
    if 'startup_publication' in plan:
        policy=dict(policy,planning_hours=int((plan['planning_end']-plan['planning_start'])/3600))
    need(plan.get('financial_policy') == ('m2-successor-financial-readiness-v1' if successor else 'research-financial-readiness-v1' if research else 'p5-financial-readiness-v2' if managed else FINANCIAL) and plan.get('activity_policy') == {PLAN:ACTIVITY,'p5-execution-plan-v4':'p5-activity-readiness-v2','p5-execution-plan-v5':'p5-activity-readiness-v3','p5-execution-plan-v6':'p5-activity-readiness-v4','p5-execution-plan-v7':'p5-activity-readiness-v5'}[plan['version']], 'readiness rule versions')
    need(plan.get('model_dispatches') == 0 and plan.get('azure_incremental_ceiling') == (400 if research else 50), 'P5 envelope')
    need(plan.get('campaign_seconds') == 7200 and plan.get('admissions_seconds') == 5400, 'fixed clocks')
    need(isinstance(plan.get('billing_query', False), bool), 'billing query selection')
    c = plan['commitments']
    need(c.get('reviewed') is True and c.get('basis') and c.get('includes_prior_exposure') is True,
         'aggregate prior/future commitments require review')
    need(c.get('retained_through') == policy['project_retained_until'], 'long-tail retained charges not covered')
    number(c['project_bound_usd']); number(c['other_commitments_usd'])
    need(c.get('transfer_allowance_approved') is True, 'transfer bound not approved')
    need(plan['planning_end']-plan['planning_start'] == policy['planning_hours']*3600, '72-hour planning window')
    return policy


def forecast(plan, billing=None, *, now, verified_handoff=None):
    p=contract(plan); c=plan['commitments']
    need(plan['planning_start']<=now<=plan['planning_end']-4*3600, 'planning window cannot fit both campaigns')
    need(plan['planning_end']<=epoch(p['price_valid_until']), 'price assumptions expired')
    if 'managed_lifecycle' in plan:
        from managed_lifecycle import handoff
        from operational_handoff import cumulative_forecast
        verified=(verified_handoff.use(plan) if verified_handoff is not None else handoff(plan))[1]
        if 'task_budget' in plan:
            from task_budget import exposure
            seconds,remaining=exposure(plan,at=now)
            need(remaining>0 and seconds>=verified['prior_running_seconds'],'task startup/exposure allowance exhausted or inconsistent')
            result=cumulative_forecast(plan,seconds,remaining)
        else:result=cumulative_forecast(plan,verified['prior_running_seconds'])
        need(result['eligible'],'conservative cumulative forecast exceeds ceiling')
        need(not billing or billing.get('billed_usd') is None,'managed task billing must remain null')
        return result|{'version':'p5-financial-readiness-v2','passed':True,
            'project_bound_usd':result['aggregate_bound_usd'],
            'two_new_campaign_allocation_includes_already_elapsed':True,
            'prior_and_future_commitment_bound_usd':c['project_bound_usd']}
    # Full two-campaign allocation is reserved at every gate, never reset or
    # multiplied by billing availability. Includes all 72h retained networking.
    compute=2*p['node_hour']*p['campaigns']*p['hours_per_campaign']
    retained=p['planning_hours']*(p['load_balancer_hour']+p['ipv4_hour'])
    transfer=p['transfer_allowance_gb']*p['transfer_and_processing_gb']
    incremental=round((compute+retained+transfer+p['fixed_uncertainty_usd'])*p['multiplier'],6)
    b=billing or {'status':'not_requested','billed_usd':None}
    need(b['status'] in ('available','partial','stale','throttled','unavailable','not_requested'), 'billing status')
    amount=b.get('billed_usd')
    if amount is not None:
        number(amount)
        need(amount<=c['project_bound_usd'], 'reported charges exceed reviewed commitment bound')
    total=c['project_bound_usd']+c['other_commitments_usd']+incremental
    need(incremental<=p['task_ceiling_usd'] and total<=p['project_allocation_usd'], 'conservative forecast exceeds ceiling')
    return {'version':FINANCIAL,'passed':True,'incremental_bound_usd':incremental,'project_bound_usd':round(total,6),
            'compute_usd':compute,'retained_72h_usd':retained,'transfer_allowance_usd':transfer,
            'uncertainty_fixed_usd':p['fixed_uncertainty_usd'],'uncertainty_multiplier':p['multiplier'],
            'prior_and_future_commitment_bound_usd':c['project_bound_usd'],'billing':b,
            'forecast_is_not_actual_cost':True,'transfer_is_approved_assumption_not_network_quota':True}


def resource_projection(rows,plan=None):
    need(isinstance(rows,list), 'resource inventory not complete list')
    result=[]
    for r in rows:
        if plan and 'startup_inputs' in plan:
            from startup_inputs import tier
            r=tier(plan,r)
        need(r.get('id') and r.get('type') and r.get('location')=='withheld-location.invalid', 'resource scope/location')
        result.append({k:r.get(k) for k in ('id','type','location','kind','sku','tags')})
    need(len({r['id'].lower() for r in result})==len(result), 'duplicate resource')
    return sorted(result,key=lambda r:r['id'].lower())


def inventory(plan, read):
    expected=plan['resource_inventory']
    counts=Counter()
    for group,label in zip(GROUPS,('resources','node-resources')):
        rows=resource_projection(read(label),plan);need(rows==resource_projection(expected[label],plan), 'unknown/changed resource inventory')
        prefix=f"/subscriptions/{plan['subscription_id']}/resourcegroups/{group}/providers/".lower()
        need(all(r['id'].lower().startswith(prefix) for r in rows), 'foreign resource ID')
        counts.update(r['type'].lower() for r in rows)
    need(counts==Counter({'microsoft.containerservice/managedclusters':1,'microsoft.compute/virtualmachinescalesets':1,
          'microsoft.network/loadbalancers':1,'microsoft.network/publicipaddresses':1,
          'microsoft.managedidentity/userassignedidentities':2,'microsoft.network/networksecuritygroups':2}),
          'unbounded resource class/count, including storage')
    for group,label in zip(GROUPS,('rg','node-rg')):
        current=read(label)
        need(current['id'].lower()==f"/subscriptions/{plan['subscription_id']}/resourcegroups/{group}".lower() and
             current['location']=='withheld-location.invalid' and {k:current.get(k) for k in ('id','location','tags')}==plan['group_inventory'][label],
             'resource group identity/ownership metadata changed')
    for label in ('locks','node-locks'): need(read(label)==[], 'Azure ownership lock present')
    known_ids={r['id'].lower() for rows in expected.values() for r in rows}
    vmss=read('vmss'); need(len(vmss)==1 and vmss[0]['sku']['capacity']==0 and
        vmss[0]['sku']['name']=='withheld-node-size.invalid' and vmss[0]['id'].lower() in known_ids, 'VMSS changed or active')
    storage=vmss[0]['virtualMachineProfile']['storageProfile']
    need(storage['osDisk']['diffDiskSettings']['option']=='Local' and not storage.get('dataDisks'),
         'VMSS has unexpected billable storage')
    for label in ('lb','public-ip'):
        rows=read(label);need(len(rows)==1 and rows[0]['sku']['name']=='Standard' and rows[0]['id'].lower() in known_ids, 'network billing SKU changed')
        # Full reviewed configuration, ignoring only transient etag/state fields.
        need(network_projection(rows)==plan['network_inventory'][label], 'network rules/IP configuration changed')
    return True


def network_projection(value):
    if isinstance(value,list):return [network_projection(x) for x in value]
    if isinstance(value,dict):return {k:network_projection(v) for k,v in value.items() if k not in ('etag','provisioningState','resourceGuid')}
    return value


def activity_url(subscription, group, start, end):
    return f'https://management.azure.com/subscriptions/{subscription}/providers/Microsoft.Insights/eventtypes/management/values?'+urlencode({
        'api-version':'2015-04-01','$filter':f"eventTimestamp ge '{iso(start)}' and eventTimestamp le '{iso(end)}' and resourceGroupName eq '{group}'"})


def continuation(url, first):
    a,b=urlsplit(url),urlsplit(first);q=parse_qs(a.query);base=parse_qs(b.query)
    need(a.scheme=='https' and a.netloc==b.netloc and a.path.lower()==b.path.lower() and not a.fragment, 'activity nextLink escaped scope')
    need(q.get('api-version')==base['api-version'] and q.get('$filter')==base['$filter'] and
         set(q)<=set(base)|{'$skiptoken','$skipToken'} and any(k in q for k in ('$skiptoken','$skipToken')), 'activity nextLink changed filter')


def activity_v1(plan, read, now, anchor):
    cluster=f"/subscriptions/{plan['subscription_id']}/resourceGroups/{GROUPS[0]}/providers/Microsoft.ContainerService/managedClusters/{CLUSTER}"
    known={r['id'].lower():r['type'].lower() for rows in plan['resource_inventory'].values() for r in rows}
    seen=set(); stops=[]; pending=[]; notifications=0
    for group,label in zip(GROUPS,('activity','node-activity')):
        e=read(label);start,end=e['start'],e['end']
        need(e['version']==ACTIVITY and start==anchor-300 and 0<end-start<=10*86400, 'activity interval missing/outside ten-day bound')
        need(0<=now-end<=120 and e['started']<=end<=e['finished']<=now, 'stale activity coverage')
        pages=e['pages'];need(0<len(pages)<=20, 'activity pages absent/excess')
        url=activity_url(plan['subscription_id'],group,start,end)
        for index,page in enumerate(pages):
            need(page['url']==url and page['exit_code']==0, 'activity collection provenance')
            body=page['body'];need(isinstance(body.get('value'),list) and len(body['value'])<=1000, 'activity malformed/oversize page')
            for event in body['value']:
                eid=event['eventDataId'];need(eid and eid not in seen,'activity duplicate/corrupt ID');seen.add(eid)
                stamp=epoch(event['eventTimestamp']); submitted=epoch(event['submissionTimestamp'])
                need(start<=stamp<=end and stamp<=submitted<=e['finished'], 'activity timestamp/coverage contradiction')
                rid=event['resourceId'].lower()
                need(event['subscriptionId'].lower()==plan['subscription_id'].lower() and
                     event['resourceGroupName'].lower()==group and rid in known and
                     rid.startswith(f"/subscriptions/{plan['subscription_id']}/resourcegroups/{group}/".lower()), 'activity resource scope')
                need(event['resourceType']['value'].lower()==known[rid], 'activity resource type mismatch')
                op=event['operationName']['value'].lower();category=event['category']['value']
                if op==NOTIFICATION:
                    props=event['properties'];authorization=event.get('authorization') or {}
                    need(event.get('caller')=='Microsoft.Advisor' and category=='Recommendation' and event['status']['value']=='Active' and event['level']=='Informational' and
                         props.get('recommendationSchemaVersion')=='1.0' and props.get('recommendationCategory') in
                         ('HighAvailability','Performance','Cost','Security','OperationalExcellence') and
                         props.get('recommendationImpact') in ('Low','Medium','High') and props.get('recommendationType') and
                         authorization.get('action',NOTIFICATION).lower()==NOTIFICATION, 'not a documented Advisor notification')
                    link=props.get('recommendationResourceLink','')
                    need(link.startswith('https://portal.azure.com/') and '/resourceid/'+rid in unquote(link).lower(), 'Advisor resource link mismatch')
                    notifications+=1;continue
                claims=event.get('claims') or {}; oid=claims.get('http://schemas.microsoft.com/identity/claims/objectidentifier',claims.get('oid',''))
                need(sha(oid.encode())==plan['user_object_id_sha256'], 'foreign/unknown actor')
                need(category=='Administrative' and rid==cluster.lower() and op==STOP and
                     (event.get('authorization') or {}).get('action','').lower()==STOP, 'unknown or intervening lifecycle action')
                need(stamp<=anchor and event.get('operationId') and event.get('correlationId'), 'stop outside verified anchor')
                state=event['status']['value']
                need(state in ('Started','Accepted','Succeeded'), 'failed/unknown stop effect')
                key=(event['operationId'],event['correlationId'])
                if state=='Succeeded':stops.append((stamp,key))
                else:pending.append((stamp,key))
            url=body.get('nextLink')
            if url:continuation(url,activity_url(plan['subscription_id'],group,start,end))
            need(bool(url)==(index<len(pages)-1), 'activity pagination incomplete')
    need(stops and all(any(k==key and t>=stamp for t,k in stops) for stamp,key in pending), 'missing/unresolved actual stop')
    last=max(t for t,_ in stops)
    need(anchor-300<=last<=anchor and now-last>=1800, '30-minute actual stop cooldown')
    return {'version':ACTIVITY,'passed':True,'last_stop':last,'notifications':notifications,'events':len(seen),
            'coverage':'exhausted scoped API pages; service delivery latency is not a zero-lag guarantee'}


def hosting(plan, account, user, aks):
    need(account['id']==plan['subscription_id'] and account['tenantId']==plan['tenant_id'], 'account/tenant mismatch')
    need(sha(user['id'].encode())==plan['user_object_id_sha256'], 'principal mismatch')
    expected=f"/subscriptions/{plan['subscription_id']}/resourceGroups/{GROUPS[0]}/providers/Microsoft.ContainerService/managedClusters/{CLUSTER}"
    need(aks['id'].lower()==expected.lower() and aks['name']==CLUSTER and aks['location']=='withheld-location.invalid' and aks['nodeResourceGroup']==GROUPS[1], 'cluster identity')
    need(aks['powerState']['code']=='Stopped' and aks['provisioningState']=='Succeeded', 'cluster not cleanly stopped')
    need(aks['sku']=={'name':'Base','tier':'Free'}, 'hosting tier')
    pool,=aks['agentPoolProfiles']
    need(pool['count']==2 and pool['vmSize']=='withheld-node-size.invalid' and pool['mode']=='System' and pool['osDiskType']=='Ephemeral' and
         pool['maxPods']==50 and pool['upgradeSettings']['maxSurge']=='1' and not pool.get('enableAutoScaling'), 'fixed pool changed')
    need(aks['disableLocalAccounts'] and aks['enableRbac'] and aks['aadProfile']['managed'] and
         aks['aadProfile']['enableAzureRbac'] is False and aks['aadProfile']['tenantId']==plan['tenant_id'], 'identity hosting changed')
    need(aks['networkProfile']['networkPluginMode']=='overlay' and aks['networkProfile']['networkDataplane']=='cilium','network hosting changed')


def gate(plan, read, now, anchor, *, verified_handoff=None):
    for key in ('offline_gate_passed','no_active_operator_or_experiment','local_shared_session_records_verified'):
        need(plan.get(key) is True, 'exclusive owner/session review missing: '+key)
    if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'):
        import prospective
        state=prospective.current_state(plan,read,'Stopped')
    else:
        hosting(plan,read('account'),read('user'),read('aks-before'))
        inventory(plan,read)
    a=activity(plan,read,now,anchor)
    from m12_audit import enabled,entry_capacity
    audit_capacity = {'audit_capacity': entry_capacity(plan,read)} if enabled(plan) else {}
    receipt=read('collection')
    need(receipt['started']<=min(read(n)['end'] for n in ('activity','node-activity')) and
         max(read(n)['finished'] for n in ('activity','node-activity'))<=receipt['readback_at']<=receipt['finished']<=now and
         0<=now-receipt['readback_at']<=120, 'stale/contradictory current readback')
    f=forecast(plan,read('billing'),now=now,**({'verified_handoff':verified_handoff} if verified_handoff is not None else {}))
    return {'gate':'A','version':{PLAN:'p5-management-gate-v1','p5-execution-plan-v4':'p5-management-gate-v2','p5-execution-plan-v5':'p5-management-gate-v3','p5-execution-plan-v6':'p5-management-gate-v4','p5-execution-plan-v7':'p5-management-gate-v5'}[plan['version']],'passed':True,'power':'Stopped','activity':a,'financial':f,'gate_b':'deferred-until-running',**({'state':state} if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7') else {}),**audit_capacity}


def activity_module():
    import importlib.util
    spec=importlib.util.spec_from_file_location('p5_activity_v2',ROOT/'scripts/p5/activity_v2.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def activity(plan,read,now,anchor):
    if plan.get('version') in ('p5-execution-plan-v6','p5-execution-plan-v7'):
        import prospective
        prospective.cooldown(plan,read,now,anchor)
        return prospective.activity(plan,read,now,prior=plan.get('prospective_prior_events'))
    if plan.get('version') in ('p5-execution-plan-v4','p5-execution-plan-v5','p5-execution-plan-v6','p5-execution-plan-v7'):
        import types
        return activity_module().require_activity(plan,read,now,anchor,types.SimpleNamespace(**globals()))
    return activity_v1(plan,read,now,anchor)
