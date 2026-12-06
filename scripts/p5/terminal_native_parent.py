"""Native stop-child publication may wait; an audit must still prove its parent."""
VERSION='m2-doc-native-stop-parent-publication-v3'


def pending_parent(plan,event,*,rows,transitions,power,now,allow_pending):
    from readiness_policy import need,activity_module,epoch,GROUPS
    if not allow_pending or power!='Stopped':return None
    a=activity_module();stops=[t for t in transitions if t['intent']['action']=='stop' and t['state_verified'] is True]
    if len(stops)!=1 or a.field(event,'operationName').lower()!=a.DELETE_INSTANCES:return None
    if not event.get('httpRequest'):
        # Retain the previously qualified terminal-report-only predicate.
        from terminal_publication import pending_parent as old,PARENT_VERSION
        return old(dict(plan,terminal_publication_policy=PARENT_VERSION),event,rows=rows,
                   transitions=transitions,power=power,now=now,allow_pending=allow_pending)
    intent=stops[0]['intent'];rid=event['resourceId'].lower();corr=event['correlationId']
    if any(x['resourceId'].lower()==a.target(plan) and x['correlationId']==corr
           and a.field(x,'operationName').lower() in (a.START,a.STOP) for x in rows.values()):return None
    related=[x for x in rows.values() if x['resourceId'].lower()==rid and x['correlationId']==corr
             and a.field(x,'operationName').lower()==a.DELETE_INSTANCES]
    need(len(related)==2 and all(x.get('httpRequest') for x in related),
         'unjoined native stop requires exactly one Started/Accepted pair')
    need(intent['candidate']==plan['candidate'] and intent['owner']==plan['owner']
         and intent['cluster_id'].lower()==a.target(plan) and 0<=now-intent['observed_local']<=600,
         'unjoined native stop intent/clock differs')
    for x in related:
        oid,tenant,app,kind=a.principal(x);auth=x.get('authorization') or {}
        need(kind=='app' and {'oid':oid,'tid':tenant,'appid':app}==plan['prospective']['service_actor']
             and tenant==plan['tenant_id'] and x['subscriptionId']==plan['subscription_id']
             and a.known(plan).get(rid)==a.VMSS and a.field(x,'resourceType').lower()==a.VMSS
             and x['resourceGroupName'].lower()==GROUPS[1]
             and a.field(x,'resourceProviderName').lower()=='microsoft.compute'
             and auth.get('scope','').lower()==rid and auth.get('action','').lower()==a.DELETE_INSTANCES
             and a.field(x,'category')=='Administrative'
             and intent['observed_local']<=epoch(x['eventTimestamp'])<=now,
             'unjoined native stop envelope/interval differs')
    from managed_lifecycle import grouped
    result=grouped(related,'POST','/delete',provider_terminal=True,allow_pending=True)
    need(not result['complete'] and len(result['native_event_ids'])==2
         and sorted(a.field(x,'status') for x in related)==['Accepted','Started'],
         'unjoined native stop transition differs')
    return result|{'parent_lifecycle_join':'not_captured','complete':False,
        'publication_pending':'parent_and_provider_terminal_missing','pending_policy':VERSION,
        'resource_id':rid,'operation':a.DELETE_INSTANCES,'correlation_id':corr,
        'phase':'unattributed_post_stop_native_request','effect_attributed_to_owned_stop':False}
