"""An incomplete owned-stop report can wait for the original finite audit.

This produces no native request attribution and never completes an audit. The
normal reader must independently join the full request when it is published.
"""
VERSION = 'm12-terminal-native-publication-v1'
PARENT_VERSION = 'm12-terminal-parent-publication-v2'


def pending_parent(plan, event, *, rows, transitions, power, now, allow_pending):
    """Retain one post-stop report without inventing its missing parent join.

    Only a stopped terminal pass may defer this join. The complete finite audit
    must regrade the same bytes with the actual parent and native request; no
    pending record becomes carried/authorized evidence merely by being observed.
    """
    from terminal_native_parent import VERSION as NATIVE_PARENT,pending_parent as native_parent
    if plan.get('terminal_publication_policy')==NATIVE_PARENT:
        return native_parent(plan,event,rows=rows,transitions=transitions,power=power,now=now,allow_pending=allow_pending)
    from readiness_policy import need, activity_module, epoch, GROUPS
    if plan.get('terminal_publication_policy') != PARENT_VERSION or not allow_pending or power != 'Stopped':
        return None
    a = activity_module()
    stops = [t for t in transitions if t['intent']['action'] == 'stop' and t['state_verified'] is True]
    if len(stops) != 1 or event.get('httpRequest') or a.field(event, 'operationName').lower() != a.DELETE_INSTANCES:
        return None
    intent = stops[0]['intent']; rid = event['resourceId'].lower()
    # Do not bypass a present but contradictory/nonunique lifecycle record.
    if any(x['resourceId'].lower() == a.target(plan) and x['correlationId'] == event['correlationId']
           and a.field(x, 'operationName').lower() in (a.START, a.STOP) for x in rows.values()):
        return None
    oid, tenant, app, kind = a.principal(event); auth = event.get('authorization') or {}
    stamp = epoch(event['eventTimestamp']); start = intent['observed_local']
    need(intent['candidate'] == plan['candidate'] and intent['owner'] == plan['owner'] and
         intent['cluster_id'].lower() == a.target(plan) and kind == 'app' and
         {'oid': oid, 'tid': tenant, 'appid': app} == plan['prospective']['service_actor'] and
         tenant == plan['tenant_id'] and event['subscriptionId'] == plan['subscription_id'] and
         a.known(plan).get(rid) == a.VMSS and a.field(event, 'resourceType').lower() == a.VMSS and
         event['resourceGroupName'].lower() == GROUPS[1] and
         a.field(event, 'resourceProviderName').lower() == 'microsoft.compute' and
         auth.get('scope', '').lower() == rid and auth.get('action', '').lower() == a.DELETE_INSTANCES and
         a.field(event, 'category') == 'Administrative' and a.field(event, 'status') == 'Succeeded' and
         not a.field(event, 'subStatus') and event.get('operationId') and event.get('correlationId') and
         start <= stamp <= now and 0 <= now-start <= 600,
         'unjoined terminal report envelope/stop interval differs')
    related = [x for x in rows.values() if x['resourceId'].lower() == rid and
               x['correlationId'] == event['correlationId'] and
               a.field(x, 'operationName').lower() == a.DELETE_INSTANCES]
    need(len(related) == 1, 'conflicting unjoined terminal report')
    return {'native_operation_id': None, 'native_event_ids': [],
            'provider_report_ids': [event['eventDataId']], 'provider_operation_ids': [event['operationId']],
            'native_request_join_for_provider_report': 'not_captured', 'parent_lifecycle_join': 'not_captured',
            'complete': False, 'publication_pending': 'parent_and_native_request_missing',
            'pending_policy': PARENT_VERSION, 'resource_id': rid, 'operation': a.DELETE_INSTANCES,
            'correlation_id': event['correlationId'], 'phase': 'unattributed_post_stop_report',
            'effect_attributed_to_owned_stop': False}


def pending(plan, rows, *, action, power, allow_pending):
    from readiness_policy import need, activity_module
    policy = plan.get('terminal_publication_policy')
    if policy is None:
        return None
    from terminal_native_parent import VERSION as NATIVE_PARENT
    need(policy in (VERSION, PARENT_VERSION,NATIVE_PARENT), 'unknown terminal publication policy')
    a = activity_module()
    if (not allow_pending or action != 'stop' or power != 'Stopped' or
            any(e.get('httpRequest') for e in rows) or
            a.field(rows[0], 'operationName').lower() != a.DELETE_INSTANCES):
        return None
    # The enclosing activity reader has already checked the fixed resource,
    # service principal, owned stop correlation and original lifecycle interval.
    need(len(rows) == 1 and a.field(rows[0], 'status') == 'Succeeded' and
         not a.field(rows[0], 'subStatus'), 'conflicting pending terminal report')
    event = rows[0]
    return {'native_operation_id': None, 'native_event_ids': [],
            'provider_report_ids': [event['eventDataId']],
            'provider_operation_ids': [event['operationId']],
            'native_request_join_for_provider_report': 'not_captured',
            'complete': False, 'publication_pending': 'native_request_missing',
            'pending_policy': VERSION}
