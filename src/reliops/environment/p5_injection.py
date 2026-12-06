"""Trusted one-dispatch selector injection and exact reconstruction."""
import copy
from reliops.gateway.contract import digest


def require(value, reason):
    if not value:
        raise ValueError(reason)


def patched_spec(spec, scenario):
    result = copy.deepcopy(spec)
    require(scenario.selector_key in result.get('selector', {}), 'injection key absent')
    require(result['selector'][scenario.selector_key] != scenario.injected_value, 'injection would be no-op')
    result['selector'][scenario.selector_key] = scenario.injected_value
    return result


def inject(cycle, before):
    cycle.transition('fault_activation', 120)
    scenario = cycle.scenario
    require(not any(e['event'] == 'fault_intent' for e in cycle.ledger.events), 'injection attempt already spent')
    service = cycle.get('service', scenario.service)
    def complete(kind):
        listing = cycle.get(kind)
        require(not listing.get('metadata', {}).get('continue'), 'incomplete activation inventory')
        return listing['items']
    pods = complete('pods')
    healthy = service['spec'].get('selector', {})
    selected = lambda selector: [p for p in pods if selector and all(
        p['metadata'].get('labels', {}).get(k) == v for k, v in selector.items())]
    intended = selected(healthy)
    require(intended and all(p.get('status', {}).get('phase') == 'Running' and
                            p['status'].get('containerStatuses') and
                            all(c.get('ready') is True for c in p['status']['containerStatuses']) for p in intended),
            'healthy intended Pods not established')
    expected = patched_spec(service['spec'], scenario)
    require(not selected(expected['selector']), 'injected selector is not unmatched')
    patch = [{'op': 'test', 'path': '/metadata/uid', 'value': service['metadata']['uid']},
             {'op': 'test', 'path': '/metadata/resourceVersion', 'value': service['metadata']['resourceVersion']},
             {'op': 'replace', 'path': '/spec/selector', 'value': expected['selector']}]
    cycle.ledger.append('fault_intent', mechanism='service_selector_no_match', target=scenario.service,
                        patch=patch, pre_state_sha256=digest(service), protected_sha256=digest(before))
    # No retry after any exception. A possible write remains preserved/invalid.
    cycle.core.patch_namespaced_service(scenario.service, cycle.namespace, patch, _request_timeout=(5, 15))
    observed = cycle.get('service', scenario.service)
    require(observed['metadata']['uid'] == service['metadata']['uid'] and
            observed['metadata']['resourceVersion'] != service['metadata']['resourceVersion'] and
            observed['spec'] == expected, 'selector injection reconciliation failed')
    cycle.ledger.append('fault_confirmed', mechanism='service_selector_no_match', sha256=digest(observed))
    import time
    until = min(cycle.deadline, time.monotonic() + 30)
    while True:
        rows = complete('endpointslices')
        relevant = [r for r in rows if r['metadata'].get('labels', {}).get('kubernetes.io/service-name') == scenario.service]
        require(all(any(o.get('uid') == service['metadata']['uid'] for o in r['metadata'].get('ownerReferences', [])) for r in relevant),
                'EndpointSlice ownership conflicts')
        if not any(r.get('endpoints') for r in relevant):
            break
        require(time.monotonic() + 2 < until, 'selector endpoint reconciliation deadline')
        time.sleep(2)
    # Current absence is checked independently of the patch response.
    pods = complete('pods')
    require(not selected(expected['selector']), 'selector acquired unexpected membership')
    cycle.phase('fault_activation', before, continue_deadline=True)
    cycle.report['setup_valid'] = True
