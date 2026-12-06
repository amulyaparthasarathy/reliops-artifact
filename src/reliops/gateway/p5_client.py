"""p5-playbook-v1: fixed common-observation decision procedure, no private inputs."""
from .p4_client import Channel as P4Channel, StopDiagnosis, probe_candidate

VERSION = 'p5-playbook-v1'


def require(value, reason):
    if not value:
        raise StopDiagnosis(reason)


def selected(selector, pods):
    return [p for p in pods if selector and all(p['labels'].get(k) == v for k, v in selector.items())]


def inventory(call):
    view = call('list_workloads', {})
    require(view.get('version') == 'p5-common-v1' and view.get('incomplete') is False and
            view.get('pod_scope') == 'complete-public-application' and
            view.get('exclusion_invariant') == 'hidden-pods-have-no-public-label-keys-v1', 'incomplete public scope')
    return view


def intended(service, scope):
    matches = [d for d in scope['items'] if d['name'] == service['name'] and d['role'] == 'stateless']
    require(len(matches) == 1, 'same-name fixture relation is not unique')
    dep = matches[0]
    selector = dep['match_labels']
    require(selector and all(dep['template_labels'].get(k) == v for k, v in selector.items()), 'Deployment relation conflicts')
    pods = selected(selector, scope['pods'])
    require(pods and len(pods) == dep['desired_replicas'] == dep['ready_replicas'], 'missing or unready intended backend')
    for pod in pods:
        require(pod['role'] == 'stateless' and pod['phase'] == 'Running' and pod['containers'] and
                all(c['ready'] is True for c in pod['containers']) and
                all(pod['labels'].get(k) == v for k, v in dep['template_labels'].items()), 'backend identity/readiness conflicts')
        owners = [d for d in scope['items'] if selected(d['match_labels'], [pod])]
        require(len(owners) == 1 and owners[0]['uid'] == dep['uid'], 'overlapping workload selection')
    return dep, pods


def diagnose(catalog, call):
    scope = inventory(call)
    # Catalog supplies names, roles and probe references, never repair answers.
    require({p['target'] for p in scope['pods']} == {r for r, p in catalog.items() if p['kind'] == 'Pod'}, 'catalog Pod scope differs')
    candidates = []
    for ref, resource in sorted(catalog.items()):
        if resource['kind'] != 'Service' or resource['role'] != 'stateless':
            continue
        svc = call('inspect_service', {'target': ref})
        require(svc.get('version') == 'p5-common-v1' and svc['name'] == resource['name'], 'Service contract differs')
        dep, pods = intended(svc, scope)
        require(len(svc['ports']) == 1, 'multiple Service destinations')
        port = svc['ports'][0]
        require(type(port['target_port']) is int and port['protocol'] == 'TCP', 'unsupported destination')
        declared = {p for c in dep['containers'] for p in c['ports']}
        require(len(declared) == 1, 'ambiguous declared destination')
        proposed = next(iter(declared))
        current = selected(svc['selector'], scope['pods'])
        if not current:
            require(port['target_port'] == proposed, 'selector and destination both conflict')
            candidates.append(('selector', ref, svc, port, dep['match_labels'], pods))
        else:
            require({p['uid'] for p in current} == {p['uid'] for p in pods}, 'Service selects a different backend')
            if port['target_port'] != proposed:
                candidates.append(('port', ref, svc, port, proposed, pods))
    verified = []
    for kind, ref, svc, port, proposed, pods in candidates:
        if kind == 'port':
            if probe_candidate((ref, svc, port, proposed), catalog, call):
                verified.append((kind, ref, svc, port, proposed))
            continue
        eps = call('inspect_endpoints', {'target': ref})
        require(eps.get('incomplete') is False and eps['items'] == [], 'no-match endpoints not complete and empty')
        positive = True
        for member in pods:
            pod = call('inspect_workload', {'target': member['target']})
            require(pod == {k: v for k, v in member.items() if k not in ('target', 'role')}, 'current Pod changed')
            require(port['target_port'] in {p for c in pod['containers'] for p in c['ports']}, 'undeclared unchanged destination')
            refs = [r for r, p in catalog[member['target']]['ports'].items() if p == port['target_port']]
            require(len(refs) == 1, 'ambiguous TCP port reference')
            tcp = call('run_diagnostic', {'target': member['target'], 'profile': 'tcp', 'port_ref': refs[0]})
            require(tcp['uid'] == pod['uid'] and tcp['address'] == pod['address'] and
                    tcp['port'] == port['target_port'] and tcp['target'] == member['target'], 'TCP identity conflicts')
            require(tcp['result'] in ('reachable', 'refused'), 'TCP unavailable')
            positive = positive and tcp['result'] == 'reachable'
        if positive:
            verified.append((kind, ref, svc, port, proposed))
    require(len(verified) == 1, 'no unique positively verified routing anomaly')
    # Refresh the COMPLETE scope after probing. Any membership/state change stops.
    require(inventory(call) == scope, 'public membership or workload state changed')
    kind, ref, svc, port, proposed = verified[0]
    fresh = call('inspect_service', {'target': ref})
    require(all(fresh[k] == svc[k] for k in ('uid', 'name', 'selector', 'ports')), 'Service changed during diagnosis')
    args = {'target': ref, 'precondition': fresh['precondition']}
    if kind == 'selector':
        return call('set_service_selector', args | {'selector': proposed})
    return call('set_service_target_port', args | {'port_ref': port['name'] or str(port['port']), 'target_port': proposed})


class Channel(P4Channel):
    def __init__(self, config):
        super().__init__(config)
        self.repair_attempted = False

    def call(self, tool, arguments):
        if tool in ('set_service_selector', 'set_service_target_port'):
            require(not self.repair_attempted, 'playbook repair attempt spent')
            self.repair_attempted = True
        return super().call(tool, arguments)


def run(config):
    if set(config) != {'mode', 'episode_id', 'capability', 'task', 'resources'} or config['mode'] != 'p5':
        raise ValueError('invalid public P5 session')
    channel = Channel(config)
    diagnose(config['resources'], channel.call)
