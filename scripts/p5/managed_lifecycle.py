"""Versioned owner-authorized managed effects; no I/O or dispatch in activity().

Request operations and terminal-only provider reports remain distinct evidence.
Acceptance combines pinned actors, exact managed scope, own lifecycle, request
relationships and bounded state. It does not reconstruct Azure-internal effects.
"""
import copy
import json
import pathlib
import re
from urllib.parse import urlsplit,parse_qs
import readiness_policy as p

VERSION='p5-managed-lifecycle-v1'
CONTINUATION='p5-managed-lifecycle-v2'
PUBLICATION='p5-managed-lifecycle-v3'
ENGINEERING='p5-managed-lifecycle-v4'
DEVELOPMENT='p5-managed-lifecycle-v5'
SHARED='shared-a-managed-lifecycle-v1'
RESEARCH='shared-a-managed-lifecycle-v2'
RECOVERY='shared-a-managed-lifecycle-v3'
P7='p7-managed-lifecycle-v1'
M12='m1-m2-managed-lifecycle-v1'
M2_SUCCESSOR='m2-successor-managed-lifecycle-v1'
M2_DOC='m2-doc-managed-lifecycle-v1'
M2_RECOVERY='m2-doc-recovery-managed-lifecycle-v1'
M2_COMPLETION='m2-doc-completion-managed-lifecycle-v1'
GROUP='microsoft.resources/subscriptions/resourcegroups'
VALIDATE='microsoft.resources/deployments/validate/action'
PIP_DELETE='microsoft.network/publicipaddresses/delete'
AUDIT='microsoft.authorization/policies/audit/action'


def contract(plan):
    rule=plan['managed_lifecycle']
    if rule['version'] in (M12,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION):
        from m12_plan import managed_contract
        return managed_contract(plan)
    limits=(rule['prior_startups'],rule['additional_startups'],rule['cumulative_startups'])
    p.need((rule['version']==VERSION and limits==(1,2,3) or
            rule['version']==CONTINUATION and limits in ((2,2,4),(3,1,4)) or
            rule['version']==PUBLICATION and limits in ((3,3,6),(4,2,6)) or
            rule['version']==ENGINEERING and limits in tuple((n,9-n,9) for n in range(4,9)) or
            rule['version']==DEVELOPMENT and limits in tuple((n,14-n,14) for n in range(6,14)) or
            rule['version']==SHARED and limits in ((7,2,9),(8,1,9)) or
            rule['version']==RESEARCH and limits in tuple((n,13-n,13) for n in range(7,13)) or
            rule['version']==RECOVERY and limits in tuple((n,13-n,13) for n in range(9,13)) or
            rule['version']==P7 and limits in tuple((n,plan['task_budget']['prior_startups']+12-n,plan['task_budget']['prior_startups']+12)
                for n in range(plan['task_budget']['prior_startups'],plan['task_budget']['prior_startups']+12))) and
           rule['delegation_and_transient_limits_accepted'] is True and
           rule['fallback_seconds_per_campaign']==1800 and rule['aggregate_ceiling_usd']==(400 if rule['version'] in (RESEARCH,RECOVERY,P7,M12,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION) else 320),
           'managed lifecycle owner limits')
    p.need(rule['transient_public_ip_name']=='aks-managed-temp-outbound-ip','unreviewed transient resource role')
    p.need(set(rule['authority'])=={'path','sha256'} and len(rule['authority']['sha256'])==64,'managed authority binding')
    return rule


def body(event,key):
    value=(event.get('properties') or {}).get(key)
    if isinstance(value,str):value=json.loads(value)
    p.need(isinstance(value,dict),'missing managed request/response body: '+key)
    return value


def network(value):
    """Known LB wire envelope projection; unknown material fields still compare."""
    if isinstance(value,list):
        rows=[network(x) for x in value]
        if rows and all(isinstance(x,dict) and 'id' in x for x in rows):rows.sort(key=lambda x:x['id'])
        return rows
    if not isinstance(value,dict):
        return value.lower() if isinstance(value,str) and value.startswith('/subscriptions/') else value
    props=value.get('properties',{});p.need(isinstance(props,dict),'LB properties shape')
    base={k:x for k,x in value.items() if k!='properties'}
    p.need(not set(base)&set(props),'conflicting LB envelope')
    result={k:network(x) for k,x in (base|props).items() if k not in ('etag','eTag','provisioningState','resourceGroup')}
    # The newer Network API publishes this exact default; the pinned CLI omits
    # it. Other allocation policies are material and never normalized away.
    if 'allocationPolicy' in result:
        p.need('/outboundrules/' in result.get('id','').lower() and
               result['allocationPolicy']=={'onDemandAllocation':False,'portReuse':'FirstAvailable'},'changed outbound allocation policy')
        del result['allocationPolicy']
    # Backend child links are the already-authorized 0/2 membership delta.
    if '/backendaddresspools/' in result.get('id','').lower():result.pop('backendIPConfigurations',None)
    return result


def lb_body(plan,reader,event,key):
    raw=body(event,key);rid=event['resourceId'].lower()
    expected=[x for x in reader('lb') if x['id'].lower()==rid]
    p.need(len(expected)==1,'LB request outside retained inventory')
    observed=network(raw);current=network(expected[0])
    if 'startup_inputs' in plan:
        from startup_inputs import static_lb,backend_addresses
        pools={x['id'].lower():x for x in current.get('backendAddressPools',[])}
        for pool in observed.get('backendAddressPools',[]):
            p.need(pool['id'].lower() in pools,'unknown LB body backend pool')
            refs={x['networkInterfaceIPConfiguration']['id'].lower() for x in pools[pool['id'].lower()].get('loadBalancerBackendAddresses',[])}
            actual=pool.get('loadBalancerBackendAddresses',[])
            # A start/stop request may describe the empty side of the bounded
            # 0/2 membership transition. Nonempty references must match the
            # current independently checked NIC graph, never merely its scope.
            backend_addresses(pool,refs if actual else set())
        observed=static_lb(plan,observed);current=static_lb(plan,current)
    p.need(observed.get('tags')==current.get('tags') or observed.get('tags')=='******','LB ownership body changed')
    observed.pop('tags',None);current.pop('tags',None)
    p.need(observed==current,'LB request/response changes material configuration')
    return observed


def request(event,method,suffix=''):
    http=event.get('httpRequest') or {};rid=event['resourceId'].lower()
    u=urlsplit(http.get('uri',''));query=parse_qs(u.query)
    p.need(http.get('method')==method and http.get('clientRequestId') and
           u.scheme=='https' and u.netloc in ('withheld-location.invalid.management.azure.com','management.azure.com') and
           u.path.lower()==rid+suffix and (set(query)=={'api-version'} or
               (suffix=='/delete' and set(query)=={'api-version','forceDeletion'} and query['forceDeletion']==['true'])) and
           len(query['api-version'])==1 and re.fullmatch(r'20\d\d-\d\d-\d\d',query['api-version'][0]) and
           not u.fragment and not u.username,'managed HTTP request relationship')
    return event['operationId'],http['clientRequestId'],method,u.path.lower(),query['api-version'][0]


def vmss_body(reader,event):
    """Compare delivered model evidence despite explicit ARM/CLI envelopes."""
    def envelope(value,extension=False):
        props=value.get('properties',{});base={k:x for k,x in value.items() if k!='properties'}
        if extension and 'type' in base:
            p.need(base.pop('type').lower()=='microsoft.compute/virtualmachinescalesets/extensions','VMSS extension envelope type')
        p.need(not set(base)&set(props),'conflicting VMSS envelope')
        return base|props
    raw=envelope(body(event,'responseBody'));profile=raw['virtualMachineProfile']
    for nic in profile['networkProfile']['networkInterfaceConfigurations']:
        wrapped=envelope(nic);nic.clear();nic.update(wrapped)
        nic['ipConfigurations']=[envelope(x) for x in nic['ipConfigurations']]
    profile['extensionProfile']['extensions']=[envelope(x,True) for x in profile['extensionProfile']['extensions']]
    current=copy.deepcopy(reader('vmss')[0])
    extensions={x['name']:x for x in current['virtualMachineProfile']['extensionProfile']['extensions']}
    for extension in profile['extensionProfile']['extensions']:
        if extension.get('settings')=='******':
            p.need(extension['name'] in extensions,'masked settings on unknown extension')
            # Masked audit payload is not configuration proof. The full current
            # settings were independently compared with frozen static state.
            extension['settings']=copy.deepcopy(extensions[extension['name']]['settings'])
    # The observed newer Compute API exposes this exact existing default,
    # omitted by the pinned CLI. Any different security setting still blocks.
    if 'securityProfile' in profile and 'securityProfile' not in current['virtualMachineProfile']:
        p.need(profile['securityProfile']=={'securityType':'Standard'},'VMSS security setting differs')
        del profile['securityProfile']
    p.need(raw['sku']['capacity']==2 and raw['provisioningState'] in ('Updating','Succeeded'),'VMSS startup body capacity/state')
    raw['sku']['capacity']=current['sku']['capacity']
    def canonical(value):
        if isinstance(value,list):return [canonical(x) for x in value]
        if isinstance(value,dict):return {k:canonical(x) for k,x in value.items() if k not in ('etag','eTag','resourceGroup','provisioningState')}
        return value.lower() if isinstance(value,str) and value.startswith('/subscriptions/') else value
    p.need(canonical(raw)==canonical(current),'VMSS response changes material model')


def grouped(rows,method,suffix='',*,provider_terminal=False,lb=False,allow_pending=False):
    """Verify one native request, retaining a distinct asynchronous report.

    No event-ID deduplication or operation-ID collapse. A terminal-only report
    cannot supply a missing request start. LB request completion and subsequent
    managed terminal reporting are recorded separately, not asserted identical.
    """
    v=p.activity_module();ordered=sorted(rows,key=lambda e:p.epoch(e['eventTimestamp']))
    native=[e for e in ordered if e.get('httpRequest')]
    reports=[e for e in ordered if not e.get('httpRequest')]
    p.need(native,'managed operation lacks native start evidence')
    bindings={request(e,method,suffix) for e in native}
    p.need(len(bindings)==1,'multiple/conflicting native managed operations')
    states=[v.field(e,'status') for e in native]
    p.need(states in (['Started'],['Started','Accepted'],['Started','Succeeded']), 'native operation transition conflict')
    for event in native:
        status=v.field(event,'status');sub=v.field(event,'subStatus')
        allowed={''} if status=='Started' else ({'Accepted','OK'} if method=='PUT' else {'Accepted'}) if status=='Accepted' else {'NoContent'} if method=='DELETE' else {'OK'}
        p.need(sub in allowed and
               (event.get('properties') or {}).get('statusCode',sub)==sub,'native status/substatus conflict')
    done=states[-1]=='Succeeded'
    if reports:
        p.need(provider_terminal and len(reports)==1,'unexpected provider terminal report')
        terminal=reports[0]
        p.need(v.field(terminal,'status')=='Succeeded' and not v.field(terminal,'subStatus') and
               terminal['operationId']!=native[0]['operationId'] and
               p.epoch(terminal['eventTimestamp'])>=p.epoch(native[-1]['eventTimestamp']),
               'provider terminal conflicts with native request')
        p.need((lb and done) or (not lb and states==['Started','Accepted']), 'unanchored provider terminal')
        done=True
    p.need(done or allow_pending,'managed operation terminal publication pending')
    return {'native_operation_id':native[0]['operationId'],'native_event_ids':[e['eventDataId'] for e in native],
            'provider_report_ids':[e['eventDataId'] for e in reports],
            'provider_operation_ids':[e['operationId'] for e in reports],
            'native_request_join_for_provider_report':'not_captured' if reports else 'not_applicable',
            'complete':done}


def activity(plan,reader,now,*,transitions=(),prior=None,allow_pending=False,page_cap=20,credential=None,credential_required=False):
    import prospective as v
    import historical_supplement as supplement
    from startup_accounting import evaluate,ACTION
    rule=contract(plan);c=v.contract(plan);a=p.activity_module()
    rows=v.events(plan,reader,now,page_cap=page_cap);hashes={k:p.digest(e) for k,e in rows.items()}
    prior=prior or {};history=c['historical_events'];extra=supplement.acknowledge(plan,rows)
    p.need(all(hashes.get(k)==h for k,h in (history|extra|prior).items()),'lost/changed carried managed evidence')
    from m12_owner_observation import acknowledge as owner_observations
    owner_events=owner_observations(plan,rows)
    from m2_credential_ack import acknowledge as credential_acknowledgement, disposition
    acknowledged_credentials=credential_acknowledgement(plan,rows)
    p.need(not set(owner_events)&set(acknowledged_credentials),'overlapping historical credential dispositions')
    owner_events=owner_events|acknowledged_credentials
    baseline=credential['baseline_event_hashes'] if credential else history|extra|prior
    credential_ids,pending,credential_result=evaluate(plan,rows,credential,baseline,required=credential_required,acknowledged=owner_events)
    access_ids=set();access_result=None
    if plan.get('m2_doc',{}).get('api_access_rebind'):
        from m2_doc_access import evaluate as access_evaluate
        access_ids,access_pending,access_result=access_evaluate(plan,rows,now)
        pending.extend(access_pending)
    update_result=None
    if 'update_operation_accounting' in plan or 'recovery_effects' in plan:
        if plan.get('recovery_effects'):
            from m2_recovery_effects import evaluate as update_evaluate
        else:
            from m2_doc_update import evaluate as update_evaluate
        update_ids,update_pending,update_result=update_evaluate(plan,rows,reader,now,allow_pending=allow_pending)
        access_ids |= update_ids
        pending.extend(update_pending)
    repair_result=None
    if plan.get('task_budget',{}).get('version') in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_access import evaluate as repair_evaluate
        repair_ids,repair_pending,repair_result=repair_evaluate(plan,rows,reader,now,allow_pending=allow_pending)
        access_ids |= repair_ids; pending.extend(repair_pending)
    power=reader('aks-before')['powerState']['code']
    state=v.current_state(plan,reader,power)
    target=a.target(plan);node_group=plan['group_inventory']['node-rg'];group_id=node_group['id'].lower()
    rg=reader('node-rg')
    p.need(rg['id'].lower()==group_id and rg.get('managedBy','').lower()==target and
           rg['location']==node_group['location'] and rg['tags']==node_group['tags'],'managed group ownership/configuration')
    carried=set(history)|set(extra)|set(prior)|set(owner_events)|access_ids;new={k:e for k,e in rows.items() if k not in carried and k not in credential_ids}
    human={};transition_by_correlation={};groups={};policy=[];notifications=0;reports=[]
    for t in transitions:
        intent=t['intent'];action=intent['action']
        p.need(action in ('start','stop') and intent['candidate']==plan['candidate'] and intent['owner']==plan['owner'] and
               intent['cluster_id'].lower()==target and t['state_verified'] is True,'managed lifecycle intent binding')
        op=a.START if action=='start' else a.STOP
        matched=[e for e in new.values() if e['resourceId'].lower()==target and a.field(e,'operationName').lower()==op]
        p.need(len({e['correlationId'] for e in matched})<=1,'multiple owner lifecycle operations')
        if not matched:pending.append(['unpublished-own-'+action]);continue
        correlation=matched[0]['correlationId'];p.need(correlation not in transition_by_correlation,'shared start/stop correlation')
        starts=[e for e in matched if a.field(e,'status')=='Started'];p.need(len(starts)==1,'missing/nonunique owner lifecycle start')
        transition_by_correlation[correlation]=(action,p.epoch(starts[0]['eventTimestamp']))
        human[correlation]=matched
    # A later collection may publish the terminal-only report for a native
    # request already independently regraded in startup. Carry that request's
    # evidence, not a new mutation permission or an editable event exemption.
    carried_correlations=set();unjoined_terminal=set()
    for e in list(new.values()):
        if e['eventDataId'] in unjoined_terminal:continue
        if a.field(e,'category') in ('Recommendation','ResourceHealth'):continue
        corr=e['correlationId']
        if corr in transition_by_correlation:continue
        starts=[x for eid,x in rows.items() if eid in prior and x['resourceId'].lower()==target and
                x['correlationId']==corr and a.field(x,'status')=='Started' and
                a.field(x,'operationName').lower() in (a.START,a.STOP)]
        if len(starts)!=1:
            from terminal_publication import pending_parent
            report=pending_parent(plan,e,rows=rows,transitions=transitions,power=power,now=now,allow_pending=allow_pending)
            if report is not None:
                p.need(not unjoined_terminal,'multiple unjoined terminal reports')
                unjoined_terminal.update(report['native_event_ids']+report['provider_report_ids']);reports.append(report)
                pending.append(['unjoined-terminal-report',e['eventDataId']]);continue
        p.need(len(starts)==1,'new managed evidence lacks regraded lifecycle start')
        if a.field(e,'category')!='Policy':
            p.need(a.field(e,'status')=='Succeeded' and any(eid in prior and x.get('httpRequest') and
                   x['resourceId'].lower()==e['resourceId'].lower() and x['correlationId']==corr and
                   a.field(x,'operationName').lower()==a.field(e,'operationName').lower() and
                   a.field(x,'status')=='Started' for eid,x in rows.items()),'new request after sealed lifecycle')
        start=starts[0];action='start' if a.field(start,'operationName').lower()==a.START else 'stop'
        transition_by_correlation[corr]=(action,p.epoch(start['eventTimestamp']));carried_correlations.add(corr)
    # Validate every newly published record even when another record introduced
    # the carried correlation first.
    for e in list(new.values()):
        if e.get('correlationId') in carried_correlations and a.field(e,'category') not in ('Policy','Recommendation','ResourceHealth'):
            p.need(a.field(e,'status')=='Succeeded' and any(eid in prior and x.get('httpRequest') and
                   x['resourceId'].lower()==e['resourceId'].lower() and x['correlationId']==e['correlationId'] and
                   a.field(x,'operationName').lower()==a.field(e,'operationName').lower() and
                   a.field(x,'status')=='Started' for eid,x in rows.items()),'new request after sealed lifecycle')
    for eid,e in rows.items():
        if eid in prior and e.get('correlationId') in carried_correlations and a.field(e,'operationName').lower()!=ACTION:
            new[eid]=e
    boundaries=[p.epoch(e['eventTimestamp']) for eid,e in rows.items() if (eid in prior or e.get('correlationId') in transition_by_correlation) and
                e['resourceId'].lower()==target and a.field(e,'operationName').lower() in (a.START,a.STOP) and a.field(e,'status')=='Started']
    inventory=a.known(plan)
    for eid,e in new.items():
        if eid in unjoined_terminal:continue
        category=a.field(e,'category');rid=e['resourceId'].lower();typ=a.field(e,'resourceType').lower();op=a.field(e,'operationName').lower();group=e['resourceGroupName'].lower()
        if category in ('Recommendation','ResourceHealth'):
            q=copy.deepcopy(plan);parts=rid.split('/')
            if category=='ResourceHealth' and typ==a.VM and len(parts)==11 and parts[-2]=='virtualmachines' and re.fullmatch('[a-z0-9_-]+',parts[-1]) and inventory.get('/'.join(parts[:-2]))==a.VMSS:
                q['resource_inventory']['node-resources'].append({'id':rid,'type':typ})
            if op=='microsoft.resourcehealth/healthevent/resolved/action':
                props=e.get('properties') or {}
                p.need(category=='ResourceHealth' and a.known(q).get(rid)==typ and typ in (a.VMSS,a.VM) and
                       e['subscriptionId'].lower()==plan['subscription_id'].lower() and group==p.GROUPS[1] and
                       a.field(e,'resourceProviderName').lower()=='microsoft.compute' and
                       a.field(e,'status')=='Resolved' and not e.get('authorization') and not e.get('claims') and
                       not e.get('caller') and not e.get('httpRequest') and props.get('currentHealthStatus')=='Available' and
                       props.get('previousHealthStatus') in ('Unavailable','Degraded','Unknown') and
                       props.get('cause') in ('UserInitiated','PlatformInitiated','Unknown') and
                       props.get('type') in ('Downtime','Unknown') and e.get('level')=='Informational',
                       'invalid resolved Resource Health notification')
            else:p.need(a.classify(q,e,group,reader('aks-before'))['kind']=='notification','notification semantics')
            notifications+=1;continue
        oid,tenant,app,kind=a.principal(e);auth=e.get('authorization') or {}
        is_human=kind=='user' and p.sha((oid or '').encode())==plan['user_object_id_sha256']
        service=kind=='app' and {'oid':oid,'tid':tenant,'appid':app}==c['service_actor']
        p.need(e['subscriptionId']==plan['subscription_id'] and tenant==plan['tenant_id'] and group in p.GROUPS and
               a.field(e,'resourceProviderName').lower()==typ.split('/')[0] and auth.get('scope','').lower()==rid and
               e.get('operationId') and e.get('correlationId'),'managed actor/resource envelope')
        corr=e['correlationId'];p.need(corr in transition_by_correlation,'managed effect without own lifecycle')
        action,started=transition_by_correlation[corr];stamp=p.epoch(e['eventTimestamp'])
        crossed=any(started<other<=stamp for other in boundaries)
        late_report=False
        if crossed and rule['version'] in (CONTINUATION,PUBLICATION,ENGINEERING,DEVELOPMENT,SHARED,RESEARCH,RECOVERY,P7,M12,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION) and op==a.LB_WRITE and not e.get('httpRequest') and a.field(e,'status')=='Succeeded':
            native=sorted([x for x in new.values() if x.get('httpRequest') and x['resourceId'].lower()==rid and
                           x['correlationId']==corr and a.field(x,'operationName').lower()==op],key=lambda x:p.epoch(x['eventTimestamp']))
            # Reporting after a subsequent stop is not a new resource effect.
            # Only an already completed native PUT pair can anchor this report;
            # grouping below still checks request/operation IDs and all bytes.
            late_report=[a.field(x,'status') for x in native]==['Started','Succeeded'] and all(
                0<=p.epoch(x['eventTimestamp'])-started<=7200 and
                not any(started<other<=p.epoch(x['eventTimestamp']) for other in boundaries) for x in native)
        p.need(0<=stamp-started<=7200 and (not crossed or late_report),'managed effect outside own phase')
        if is_human:
            p.need(category=='Administrative' and rid==target and op==(a.START if action=='start' else a.STOP) and auth.get('action','').lower()==op,'unexplained human operation')
        else:
            p.need(service and group==p.GROUPS[1],'foreign managed actor/group')
            if category=='Policy':
                props=e.get('properties') or {};policies=props.get('policies')
                if isinstance(policies,str):policies=json.loads(policies)
                p.need(action=='start' and typ==a.VMSS and inventory.get(rid)==a.VMSS and op==AUDIT and
                       auth.get('action','').lower()==a.VMSS+'/write' and a.field(e,'status')=='Succeeded' and
                       e.get('level')=='Warning' and props.get('isComplianceCheck')=='False' and
                       props.get('entity','').lower()==rid and props.get('resourceLocation')=='withheld-location.invalid' and
                       isinstance(policies,list) and policies and all(x.get('policyDefinitionEffect')=='Audit' for x in policies),'unsupported Policy effect')
                policy.append(e);continue
            p.need(category=='Administrative' and auth.get('action','').lower()==op,'managed administrative action mismatch')
            allowed=(typ==inventory.get(rid)==a.VMSS and op==(a.VMSS+'/write' if action=='start' else a.DELETE_INSTANCES)) or (typ==inventory.get(rid)=='microsoft.network/loadbalancers' and op==a.LB_WRITE)
            if action=='start':
                allowed=allowed or (rid==group_id and typ==GROUP and op==GROUP+'/write') or (typ=='microsoft.resources/deployments' and op==VALIDATE and re.fullmatch(re.escape(group_id)+r'/providers/microsoft.resources/deployments/[a-z0-9_.()-]+',rid)) or (typ=='microsoft.network/publicipaddresses' and op==PIP_DELETE and rid==group_id+'/providers/microsoft.network/publicipaddresses/'+rule['transient_public_ip_name'])
            p.need(allowed,'unsupported managed action/target')
        p.need(a.field(e,'status') in ('Started','Accepted','Succeeded'),'failed/unknown managed status')
        groups.setdefault((rid,op,corr),[]).append(e)
    for (rid,op,corr),events in groups.items():
        action,_=transition_by_correlation[corr]
        method='POST' if op in (a.START,a.STOP,a.DELETE_INSTANCES,VALIDATE) else 'DELETE' if op==PIP_DELETE else 'PUT'
        suffix='/'+action if op in (a.START,a.STOP) else '/delete' if op==a.DELETE_INSTANCES else '/validate' if op==VALIDATE else ''
        from terminal_publication import pending as terminal_pending
        report=terminal_pending(plan,events,action=action,power=power,allow_pending=allow_pending)
        if report is None:
            report=grouped(events,method,suffix,provider_terminal=op in (a.START,a.STOP,a.DELETE_INSTANCES,a.VMSS+'/write',a.LB_WRITE),lb=op==a.LB_WRITE,allow_pending=allow_pending)
        report.update(resource_id=rid,operation=op,correlation_id=corr,phase=action);reports.append(report)
        if not report['complete']:pending.append([rid,op,corr])
        if op==GROUP+'/write':
            for e in events:
                key='requestbody' if a.field(e,'status')=='Started' else 'responseBody';b=body(e,key)
                p.need(b.get('location')==node_group['location'] and b.get('managedBy','').lower()==target and b.get('tags')==node_group['tags'],'managed group write changes ownership/configuration')
                p.need(set(b)<= {'id','name','type','location','managedBy','tags','properties'} and
                       set(b.get('properties',{}))<= {'provisioningState'} and
                       b.get('properties',{}).get('provisioningState','Succeeded')=='Succeeded' and
                       ('id' not in b or b['id'].lower()==group_id) and
                       ('name' not in b or b['name'].lower()==p.GROUPS[1]) and
                       ('type' not in b or b['type'].lower()=='microsoft.resources/resourcegroups'),'unexpected group write fields')
        if op==a.LB_WRITE:
            for e in events:
                if e.get('httpRequest'):lb_body(plan,reader,e,'requestbody' if a.field(e,'status')=='Started' else 'responseBody')
        if op==a.VMSS+'/write':
            for e in events:
                if e.get('httpRequest') and a.field(e,'status') in ('Accepted','Succeeded'):vmss_body(reader,e)
        if op==PIP_DELETE:
            protected={x['id'].lower() for x in reader('public-ip')}
            p.need(rid not in inventory and rid not in protected and all((x.get('publicIPAddress') or {}).get('id','').lower()!=rid for lb in reader('lb') for x in lb['frontendIPConfigurations']),'protected/unrelated public IP deletion')
            # Group iteration follows source order; check the full event set too.
            related_events=[e for (resource,operation,correlation),es in groups.items() if operation==a.LB_WRITE and correlation==corr for e in es if e.get('httpRequest')]
            p.need(related_events and any(a.field(e,'status')=='Succeeded' and p.epoch(e['eventTimestamp'])<=min(p.epoch(x['eventTimestamp']) for x in events) for e in related_events),'transient deletion lacks preceding protected LB handoff')
            report['limitation']='prior full transient PIP configuration unavailable; exact managed request scope and protected retained frontend verified under delegated-effects assumption'
    for e in policy:
        matches=[x for (rid,op,corr),es in groups.items() if rid==e['resourceId'].lower() and op==a.VMSS+'/write' and corr==e['correlationId'] for x in es if x['operationId']==e['operationId'] and a.field(x,'status')=='Started']
        p.need(len(matches)==1 and p.epoch(e['eventTimestamp'])>=p.epoch(matches[0]['eventTimestamp']),'Policy audit lacks triggering VMSS request')
    if rule['version'] in (PUBLICATION,ENGINEERING,DEVELOPMENT,SHARED,RESEARCH,RECOVERY,P7,M12,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION) and any(t['intent']['action']=='start' for t in transitions):
        if not any(x['operation']==a.VMSS+'/write' and x['phase']=='start' for x in reports):
            pending.append(['unpublished-own-vmss-write'])
    p.need(allow_pending or not pending,'managed terminal publication pending')
    return {**({'recovery_access':repair_result} if repair_result is not None else {}),**({'api_access_rebinding':access_result} if access_result is not None else {}),
            **({'update_operation_accounting':update_result} if update_result is not None else {}),
            **({'exact_credential_acknowledgement':disposition()} if acknowledged_credentials else {}),
            'version':plan['activity_policy'],'managed_lifecycle_version':rule['version'],'event_hashes':hashes,'pending':pending,'audit_complete':not pending,
            'notifications':notifications,'historical_records_acknowledged':len(history),'historical_operations_certified':False,
            'supplemental_records_acknowledged':len(extra),'supplemental_policy_compliance_certified':False,
            'credential_accounting':credential_result,'managed_operations':reports,'policy_evaluation_ids':[e['eventDataId'] for e in policy],
            'bounded_state':state,'internal_transient_effects_fully_observed':False}


def handoff(plan):
    if plan.get('task_budget',{}).get('version') in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_entry import handoff as recovery_handoff
        return recovery_handoff(plan)
    """Independent read-only entry provenance, never an editable hash allowlist."""
    from operational_handoff import bound,verify
    rule=contract(plan);record=rule['handoff'];path=bound({'handoff':record},'handoff')
    p.need(plan['closure'].get(str(path),{}).get('sha256')==record['sha256'],'handoff outside execution closure')
    authority=bound({'authority':rule['authority']},'authority')
    p.need(plan['closure'].get(str(authority),{}).get('sha256')==rule['authority']['sha256'],'managed authority outside execution closure')
    manifest=json.loads(path.read_bytes());p.need(manifest['operational_rule']=={k:x for k,x in rule.items() if k!='handoff'},'handoff rule differs')
    from m2_credential_ack import FIELD,bind_plan as bind_credential_acknowledgement
    p.need(manifest.get(FIELD)==plan.get(FIELD),'handoff exact credential acknowledgement differs')
    bind_credential_acknowledgement(plan)
    if manifest['version']=='p5-operational-handoff-v6':
        from exact_activity_ack import bind_plan
        bind_plan(plan,manifest)
    else:p.need('historical_acknowledgement' not in plan,'acknowledgement requires re-entry handoff v6')
    if rule['version'] in (CONTINUATION,PUBLICATION,ENGINEERING,DEVELOPMENT,SHARED,RESEARCH,RECOVERY,P7,M12,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION):
        from startup_inputs import validate
        validate(plan)
        p.need(manifest['startup_inputs']==plan['startup_inputs'] and
               manifest['retained_namespace_uids']==plan['retained_namespace_uids'],'handoff startup inputs differ')
    result=verify(manifest);p.need(result['eligible'],'operational handoff incomplete')
    p.need(result['prior_startups']==rule['prior_startups'],'handoff cumulative startup count differs')
    root=bound(manifest,'collection_receipt').parent
    return json.loads((root/'activity.json').read_bytes()),result
