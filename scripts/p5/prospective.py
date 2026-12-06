"""P5 prospective assurance v1. Pure predicates, no I/O or dispatch.

Historical v1-v3 validators remain unchanged. This rule acknowledges only sealed
historical bytes. Service delegation is an explicit owner-reviewed assumption,
never inferred from a display name or a correlation alone.
"""
import copy
import re
import readiness_policy as p

PLAN = 'p5-execution-plan-v6'
VERSION = 'p5-prospective-readiness-v1'
ACTIVITY = 'p5-activity-readiness-v4'
AUDIT = 'p5-audit-finalization-v1'
SLOTS = (300, 1200)
AUDIT_DEADLINE = 1500
AUDIT_CALLS = 12
HISTORY_START = p.epoch('withheld-utc-13')


def contract(plan):
    import historical_supplement as supplement
    v7=plan['version']==supplement.PLAN
    p.need((plan['version'],plan['activity_policy']) in ((PLAN,ACTIVITY),(supplement.PLAN,supplement.ACTIVITY)) and not plan['billing_query'], 'prospective versions/billing')
    from publication_policy import window
    p.need(plan['planning_start']==p.epoch('withheld-utc-11') and plan['planning_end']==window(plan), 'owner planning window changed')
    c=plan['prospective']
    p.need(c['version']==(supplement.VERSION if v7 else VERSION) and c['historical_gap_acknowledged'] is True and
           c['service_delegation_assumption_accepted'] is True and c['history_start']==HISTORY_START,
           'owner prospective contract missing')
    p.need(set(c['gaps'])=={'H1','H2','H3','H4'} and all(re.fullmatch('[0-9a-f]{64}',x) for x in c['gaps'].values()), 'unsealed historical gaps')
    p.need(isinstance(c['subnets'],list) and 0<len(c['subnets'])<=2 and len(set(c['subnets']))==len(c['subnets']), 'reviewed subnet scope')
    events=c['historical_events']
    p.need(len(events)==26 and all(re.fullmatch('[0-9a-f]{64}',v) for v in events.values()), 'exact 26-event historical seal missing')
    a=c['service_actor']
    p.need(set(a)=={'oid','appid','tid'} and a['tid']==plan['tenant_id'] and a['oid']!=a['appid'] and all(a.values()), 'service identity tuple')
    from m12_audit import enabled, contract as audit_contract
    if enabled(plan): audit_contract(plan)
    else:
        p.need(c['audit']=={'version':AUDIT,'slots_seconds':list(SLOTS),'deadline_seconds':AUDIT_DEADLINE,'maximum_cli_invocations':AUDIT_CALLS}, 'audit limits changed')
    p.need(set(c['expected_static'])=={'aks-before','vmss','lb','public-ip','nsg-0','nsg-1'}, 'reviewed static configuration absent')
    if v7:supplement.contract(plan)
    else:p.need('historical_supplement' not in c,'supplement requires v7')
    return c


def canonical(value):
    """Only declared volatile fields are omitted. GUIDs stay identity evidence."""
    if isinstance(value,dict):
        return {k:canonical(v) for k,v in value.items() if k not in ('etag','eTag','provisioningState')}
    if isinstance(value,list):
        rows=[canonical(v) for v in value]
        if rows and all(isinstance(v,dict) and 'id' in v for v in rows):
            p.need(len({v['id'].lower() for v in rows})==len(rows), 'duplicate state ID')
            rows.sort(key=lambda v:v['id'].lower())
        return rows
    return value


def static_state(read,plan=None):
    values={n:copy.deepcopy(read(n)) for n in ('aks-before','vmss','lb','public-ip','nsg-0','nsg-1')}
    values['aks-before'].pop('powerState',None)
    for pool in values['aks-before']['agentPoolProfiles']:pool.pop('powerState',None)
    for vm in values['vmss']:vm['sku'].pop('capacity',None)
    for lb in values['lb']:
        for pool in lb.get('backendAddressPools',[]):pool.pop('backendIPConfigurations',None)
    if plan and 'startup_inputs' in plan:
        from startup_inputs import static_lb
        values['lb']=[static_lb(plan,lb) for lb in values['lb']]
    # NSG security and subnet attachments remain static. NIC back-references
    # describe the current child set and are checked separately below.
    for name in ('nsg-0','nsg-1'):values[name].pop('networkInterfaces',None)
    return canonical(values)


def current_state(plan,read,power):
    c=contract(plan);p.need(power in ('Running','Stopped'),'state phase')
    aks=read('aks-before');p.need(aks['powerState']['code']==power and aks['provisioningState']=='Succeeded','current AKS state')
    # Reuse every hosting/resource/cost constraint without changing old semantics.
    normalized=copy.deepcopy(aks);normalized['powerState']['code']='Stopped'
    p.hosting(plan,read('account'),read('user'),normalized)
    vmss=read('vmss');p.need(len(vmss)==1 and vmss[0]['sku']['capacity']==(2 if power=='Running' else 0),'current capacity')
    normalized_vm=copy.deepcopy(vmss);normalized_vm[0]['sku']['capacity']=0
    legacy=copy.deepcopy(plan)
    # Static state below checks all fields, including GUIDs and empty/null distinctions.
    legacy['network_inventory']={n:p.network_projection(read(n)) for n in ('lb','public-ip')}
    p.inventory(legacy,lambda n: normalized_vm if n=='vmss' else read(n))
    for name in ('vmss','lb','public-ip','nsg-0','nsg-1'):
        values=read(name);values=values if isinstance(values,list) else [values]
        p.need(all(x.get('provisioningState')=='Succeeded' for x in values),'unresolved current resource provisioning')
    def settled(value):
        if isinstance(value,list):return all(settled(x) for x in value)
        if isinstance(value,dict):return value.get('provisioningState','Succeeded')=='Succeeded' and all(settled(x) for x in value.values())
        return True
    p.need(all(settled(read(n)) for n in ('aks-before','vmss','lb','public-ip','nsg-0','nsg-1','children','nics')),'nested resource provisioning unresolved')
    expected=copy.deepcopy(c['expected_static'])
    if 'startup_inputs' in plan:
        from startup_inputs import static_lb
        expected['lb']=[static_lb(plan,lb) for lb in expected['lb']]
    observed=static_state(read,plan)
    if plan.get('m2_doc',{}).get('api_access_rebind'):
        from m2_doc_access import expected_static
        expected=expected_static(plan,observed,expected)
    if 'update_operation_accounting' in plan:
        from m2_doc_update import expected_static as update_static
        expected=update_static(plan,expected)
    if plan.get('task_budget',{}).get('version') in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_access import current_static
        import json
        from m12_plan import bound
        from m2_doc_update import expected_static as historical_static
        historical=json.loads(bound(plan['recovery_effects']['historical_plan']).read_bytes())
        expected=historical_static(historical,expected)
        expected=current_static(plan,expected,at=read('collection')['readback_at'])
    p.need(observed==expected,'unapproved static configuration delta')
    vm=vmss[0];p.need(vm.get('orchestrationMode')=='Uniform','unsupported VMSS mode')
    parent=vm['id'].lower();nodes=read('children');nics=read('nics')
    count=2 if power=='Running' else 0
    p.need(len(nodes)==len(nics)==count,'incomplete/unexpected current child set')
    ids=set(); nic_ids=set(); ip_ids=set(); node_nics={}
    pools={x['id'].lower() for lb in read('lb') for x in lb.get('backendAddressPools',[])}
    pool_links={key:set() for key in pools}
    for node in nodes:
        rid=node['id'].lower();parts=rid.split('/')
        p.need(len(parts)==11 and '/'.join(parts[:-2])==parent and parts[-2]=='virtualmachines' and
               re.fullmatch('[a-z0-9_-]+',parts[-1]) and node['instanceId']==parts[-1] and rid not in ids,
               'wrong/duplicate child identity')
        p.need(node['provisioningState']=='Succeeded','child not ready');ids.add(rid)
        refs=node['networkProfile']['networkInterfaces'];p.need(len(refs)==1,'unexpected NIC count')
        nic_ids.add(refs[0]['id'].lower());node_nics[rid]=refs[0]['id'].lower()
    p.need(len(nic_ids)==count and {n['id'].lower() for n in nics}==nic_ids,'NIC membership mismatch')
    for nic in nics:
        p.need(nic['virtualMachine']['id'].lower() in ids and nic['provisioningState']=='Succeeded','NIC VM relationship')
        p.need(nic['id'].lower()==node_nics[nic['virtualMachine']['id'].lower()] and
               re.fullmatch(re.escape(nic['virtualMachine']['id'].lower())+r'/networkinterfaces/[a-z0-9_.-]+',nic['id'].lower()),'NIC canonical parent')
        nsg=nic.get('networkSecurityGroup')
        p.need(not nsg or nsg['id'] in [read('nsg-0')['id'],read('nsg-1')['id']], 'foreign NIC security group')
        p.need(len(nic['ipConfigurations'])==1,'unexpected IP configuration count')
        for ip in nic['ipConfigurations']:
            p.need(re.fullmatch(re.escape(nic['id'].lower())+r'/ipconfigurations/[a-z0-9_.-]+',ip['id'].lower()),'IP canonical parent')
            p.need(ip['subnet']['id'] in c['subnets'],'foreign subnet')
            p.need({x['id'].lower() for x in ip.get('loadBalancerBackendAddressPools',[])}<=pools,'foreign backend')
            p.need(not ip.get('publicIPAddress'),'unexpected child public IP');ip_ids.add(ip['id'].lower())
            for ref in ip.get('loadBalancerBackendAddressPools',[]):pool_links[ref['id'].lower()].add(ip['id'].lower())
    for lb in read('lb'):
        for pool in lb.get('backendAddressPools',[]):
            refs=[x['id'].lower() for x in pool.get('backendIPConfigurations',[])]
            p.need(len(refs)==len(set(refs)) and set(refs)<=ip_ids and set(refs)==pool_links[pool['id'].lower()],'LB references outside current child set')
            if 'startup_inputs' in plan:
                from startup_inputs import backend_addresses
                backend_addresses(pool,set(refs))
    for name in ('nsg-0','nsg-1'):
        nsg=read(name);refs=nsg.get('networkInterfaces',[])
        p.need(isinstance(refs,list) and all(isinstance(x,dict) and 'id' in x and
               set(x)<={'id','resourceGroup'} for x in refs),
               'unknown NSG NIC relationship shape')
        linked=[x['id'].lower() for x in refs]
        p.need(len(linked)==len(set(linked)) and set(linked)<=nic_ids,'NSG references outside current child set')
        p.need(all('resourceGroup' not in x or x['resourceGroup'].lower()==x['id'].split('/')[4].lower()
                   for x in refs),'NSG NIC resource group disagreement')
        for nic in nics:
            if nic['id'].lower() in linked:
                p.need((nic.get('networkSecurityGroup') or {}).get('id','').lower()==nsg['id'].lower(),
                       'NSG NIC relationship disagreement')
    return {'power':power,'children':sorted(ids),'nics':sorted(nic_ids),
            'static_sha256':p.digest(expected if plan.get('m2_doc',{}).get('api_access_rebind') or 'update_operation_accounting' in plan or 'recovery_effects' in plan else c['expected_static']),
            'network_sha256':p.digest(canonical(nics))}


def events(plan,read,now,*,page_cap=20):
    c=contract(plan);found={}
    for group,label in zip(p.GROUPS,('activity','node-activity')):
        e=read(label);start,end=e['start'],e['end']
        calendar=plan.get('shared_a',{}).get('calendar') or plan.get('handoff_history_calendar')
        if calendar:
            from reliops.agent.shared_a_calendar import history,CALENDAR,RESEARCH_CALENDAR,M2_SUCCESSOR_CALENDAR,M2_DOC_CALENDAR,M2_RECOVERY_CALENDAR,M2_COMPLETION_CALENDAR
            version=plan['managed_lifecycle']['version']
            p.need((version,calendar) in (('shared-a-managed-lifecycle-v1',CALENDAR),
                                         ('shared-a-managed-lifecycle-v2',RESEARCH_CALENDAR),
                                         ('shared-a-managed-lifecycle-v3',RESEARCH_CALENDAR),
                                         ('p7-managed-lifecycle-v1',RESEARCH_CALENDAR),
                                         ('m1-m2-managed-lifecycle-v1',RESEARCH_CALENDAR),
                                         ('m2-successor-managed-lifecycle-v1',M2_SUCCESSOR_CALENDAR),
                                         ('m2-doc-managed-lifecycle-v1',M2_DOC_CALENDAR),('m2-doc-recovery-managed-lifecycle-v1',M2_RECOVERY_CALENDAR),
                                         ('m2-doc-completion-managed-lifecycle-v1',M2_COMPLETION_CALENDAR)),
                   'shared history lifecycle binding')
            history(calendar,start,end)
        else:p.need(0<end-start<=10*86400,'fixed activity interval')
        p.need(e['version']==plan['activity_policy'] and start==c['history_start'],'fixed activity interval')
        p.need(0<=now-end<=120 and e['started']<=end<=e['finished']<=now,'activity local freshness')
        pages=e['pages'];p.need(0<len(pages)<=page_cap,'activity page budget')
        url=p.activity_url(plan['subscription_id'],group,start,end);seen=set()
        for index,page in enumerate(pages):
            p.need(page['url']==url and url not in seen and page['exit_code']==0,'activity page provenance');seen.add(url)
            rows=page['body']['value'];p.need(isinstance(rows,list) and len(rows)<=1000,'activity page shape')
            for event in rows:
                eid=event['eventDataId'];p.need(eid and eid not in found,'duplicate activity event')
                stamp=p.epoch(event['eventTimestamp']);submitted=p.epoch(event['submissionTimestamp'])
                p.need(start<=stamp<=end and stamp<=submitted,'service event timestamps')
                p.need(event['resourceGroupName'].lower()==group,'event/page scope')
                found[eid]=event
            url=page['body'].get('nextLink')
            if url:p.continuation(url,p.activity_url(plan['subscription_id'],group,start,end))
            p.need(bool(url)==(index<len(pages)-1),'activity pagination incomplete')
    return found


def activity(plan,read,now,*,transitions=(),prior=None,allow_pending=False,page_cap=20,credential=None,credential_required=False):
    """Only exact sealed history or recorded own transitions can explain mutations.

    transitions contain durable owner intent plus independently checked state;
    callers build them from immutable receipts, never from evaluated output.
    """
    if 'managed_lifecycle' in plan:
        from managed_lifecycle import activity as managed
        return managed(plan,read,now,transitions=transitions,prior=prior,allow_pending=allow_pending,page_cap=page_cap,credential=credential,credential_required=credential_required)
    c=contract(plan);v=p.activity_module();all_events=events(plan,read,now,page_cap=page_cap)
    prior=prior or {};hashes={k:p.digest(e) for k,e in all_events.items()}
    p.need(all(k in hashes and hashes[k]==h for k,h in (c['historical_events']|prior).items()),'lost/changed historical or carried event')
    import historical_supplement as supplement
    v7=plan['version']==supplement.PLAN
    extra=supplement.acknowledge(plan,all_events) if v7 else {}
    credential_ids=set();credential_result=None;credential_pending=[]
    if v7:
        from startup_accounting import evaluate
        baseline=credential['baseline_event_hashes'] if credential else c['historical_events']|extra|prior
        p.need(all(hashes.get(k)==h for k,h in baseline.items()),'credential baseline lost/changed')
        credential_ids,credential_pending,credential_result=evaluate(plan,all_events,credential,baseline,required=credential_required)
    groups={};group_actions={};pending=list(credential_pending);notifications=0;history=0
    for eid,e in all_events.items():
        if eid in extra or eid in credential_ids:continue
        old=eid in c['historical_events'];rid=e['resourceId'].lower();typ=v.field(e,'resourceType').lower();op=v.field(e,'operationName').lower()
        category=v.field(e,'category');group=e['resourceGroupName'].lower()
        inventory=v.known(plan);parts=rid.split('/')
        child=typ==v.VM and len(parts)==11 and parts[-2]=='virtualmachines' and re.fullmatch('[a-z0-9_-]+',parts[-1]) and inventory.get('/'.join(parts[:-2]))==v.VMSS
        # Reuse the historical classifier for exact notification semantics only.
        if category in ('Recommendation','ResourceHealth'):
            q=copy.deepcopy(plan)
            if child and category=='ResourceHealth':
                q['resource_inventory']['node-resources'].append({'id':rid,'type':typ})
            result=v.classify(q,e,group,read('aks-before'))
            p.need(result['kind']=='notification','notification/mutation confusion');notifications+=1;continue
        oid,tenant,app,kind=v.principal(e)
        p.need(e['subscriptionId']==plan['subscription_id'] and group in p.GROUPS and rid in inventory and inventory[rid]==typ and
               v.field(e,'resourceProviderName').lower()==typ.split('/')[0], 'mutation resource scope')
        auth=e.get('authorization') or {}
        p.need(category=='Administrative' and auth.get('scope','').lower()==rid and auth.get('action','').lower()==op and
               tenant==plan['tenant_id'] and e.get('operationId') and e.get('correlationId'),'mutation identity/action')
        human=kind=='user' and p.sha((oid or '').encode())==plan['user_object_id_sha256']
        service=kind=='app' and {'oid':oid,'tid':tenant,'appid':app}==c['service_actor']
        if v7 and eid in prior:
            from startup_accounting import ACTION
            if human and rid==v.target(plan) and op==ACTION:
                p.need(v.field(e,'status') in ('Started','Accepted','Succeeded'),'carried credential status')
                continue # only independently regraded prior events, not an acknowledgment input
        p.need((human and rid==v.target(plan) and op in (v.START,v.STOP)) or
               (service and ((typ==v.VMSS and op in (v.VMSS+'/write',v.DELETE_INSTANCES)) or (typ=='microsoft.network/loadbalancers' and op==v.LB_WRITE))),
               'foreign actor or unsupported managed action')
        p.need(v.field(e,'status') in ('Started','Accepted','Succeeded'),'failed/unknown operation status')
        if old:history+=1;continue # exact acknowledged bytes only; no historical pass is asserted
        matches=[t for t in transitions if t['intent']['action'] in ('start','stop') and
                 t['intent']['candidate']==plan['candidate'] and t['intent']['cluster_id'].lower()==v.target(plan) and
                 t['intent']['owner']==plan['owner'] and t['state_verified'] is True and
                 (not human or op==(v.START if t['intent']['action']=='start' else v.STOP)) and
                 (op!=v.DELETE_INSTANCES or t['intent']['action']=='stop') and
                 (op!=v.VMSS+'/write' or t['intent']['action']=='start')]
        # Prior fully reviewed events are still reclassified, but need not be
        # re-associated with a different campaign's intent.
        if eid in prior:continue
        if v7 and len(matches)>1:
            # With no completed startup seal, closeout can carry both intents.
            # Assign an otherwise allowed LB event only to one bounded phase
            # on the service clock, never to both or from correlation alone.
            starts={}
            for t in matches:
                action=t['intent']['action'];human_op=v.START if action=='start' else v.STOP
                stamps=[p.epoch(x['eventTimestamp']) for k,x in all_events.items()
                        if k not in c['historical_events'] and k not in extra and k not in prior and
                        x['resourceId'].lower()==v.target(plan) and v.field(x,'operationName').lower()==human_op and
                        v.field(x,'status')=='Started']
                if len(stamps)==1:starts[action]=stamps[0]
            stamp=p.epoch(e['eventTimestamp'])
            matches=[t for t in matches if t['intent']['action'] in starts and
                     starts[t['intent']['action']]<=stamp<=starts[t['intent']['action']]+7200 and
                     not any(starts[t['intent']['action']]<other<=stamp for other in starts.values())]
        p.need(len(matches)==1,'unowned/nonunique operation association')
        key=(rid,op,oid,app,e['correlationId']);groups.setdefault(key,[]).append(e)
        if v7:
            action=matches[0]['intent']['action']
            p.need(key not in group_actions or group_actions[key]==action,'operation crosses own lifecycle phases')
            group_actions[key]=action
    for key,rows in groups.items():
        states=[v.field(e,'status') for e in sorted(rows,key=lambda e:p.epoch(e['eventTimestamp']))]
        if states in (['Started'],['Started','Accepted']):pending.append(list(key))
        else:p.need(states in (['Started','Succeeded'],['Started','Accepted','Succeeded']),'missing/contradictory operation transitions')
    for t in transitions:
        if not t.get('require_terminal',True):continue
        operation=v.START if t['intent']['action']=='start' else v.STOP
        matching=[e for e in all_events.values() if e['eventDataId'] not in c['historical_events'] and e['eventDataId'] not in extra and
                  e['eventDataId'] not in prior and e['resourceId'].lower()==v.target(plan) and v.field(e,'operationName').lower()==operation]
        p.need(len({e['correlationId'] for e in matching})<=1,'multiple human lifecycle operations for one intent')
        if not matching:pending.append(['unpublished-own-'+t['intent']['action']])
        human_starts=[p.epoch(e['eventTimestamp']) for e in matching if v.field(e,'status')=='Started']
        for key,rows in groups.items():
            if key[0]==v.target(plan):continue
            if v7 and group_actions[key]!=t['intent']['action']:continue
            if not human_starts:
                pending.append(['managed-operation-awaiting-own-start',*key]);continue
            # Compare only Azure event clocks. No local/Azure skew assertion.
            # A late historical/boundary-crossing operation cannot acquire a new
            # owner intent just because its record appeared during this phase.
            p.need(len(human_starts)==1 and all(0<=p.epoch(e['eventTimestamp'])-human_starts[0]<=7200 for e in rows),
                   'managed operation outside own service-event transition window')
    p.need(allow_pending or not pending,'audit terminal publication pending')
    return {'version':plan['activity_policy'],'event_hashes':hashes,'pending':pending,'audit_complete':not pending,
            'notifications':notifications,'historical_records_acknowledged':history,'historical_operations_certified':False,**({'supplemental_records_acknowledged':len(extra),'supplemental_policy_evaluations':1,'supplemental_policy_compliance_certified':False,'credential_accounting':credential_result} if v7 else {})}


def cooldown(plan,read,now,anchor):
    reference=read('stop-observation');c=contract(plan);v=p.activity_module()
    p.need(p.digest(reference)==plan['stop_observation']['digest'],'stop observation changed')
    terminal=[e for page in reference['pages'] for e in page['body']['value'] if e['resourceId'].lower()==v.target(plan) and v.field(e,'operationName').lower()==v.STOP and v.field(e,'status')=='Succeeded']
    recent=[e for e in terminal if e['eventDataId'] not in c['historical_events']]
    if recent:terminal=recent
    if 'managed_lifecycle' in plan and terminal:
        latest=max(p.epoch(e['eventTimestamp']) for e in terminal)
        terminal=[e for e in terminal if p.epoch(e['eventTimestamp'])==latest]
    p.need(len(terminal)==1,'missing/nonunique terminal stop reference')
    current=events(plan,read,now)
    p.need(current.get(terminal[0]['eventDataId'])==terminal[0],'stop reference not in fresh interval')
    p.need(reference['started']<=reference['finished']<=min(read(n)['started'] for n in ('activity','node-activity')) and now-max(anchor,reference['finished'])>=1800,'observed stop cooldown')
