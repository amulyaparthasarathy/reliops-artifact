"""p5-playbook-v2: fixed common-observation decision procedure, no private inputs."""
import time
from datetime import datetime, timezone
from .p4_client import Channel as P4Channel, StopDiagnosis, probe_candidate

VERSION = 'p5-playbook-v2'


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


def diagnose(catalog, call, *, clock=time.monotonic):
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
    # Replace the entire necessary proof set, not just the CAS handle. The
    # conservative client clock includes request and receipt transport time.
    proof_start = clock()
    owner = getattr(call, '__self__', None)
    if isinstance(owner, Channel): owner.proof_times = []
    require(inventory(call) == scope, 'public membership or workload state changed')
    kind, ref, svc, port, proposed = verified[0]
    if kind == 'port':
        require(probe_candidate((ref, svc, port, proposed), catalog, call), 'latest TCP refused')
    else:
        eps = call('inspect_endpoints', {'target': ref})
        require(eps.get('incomplete') is False and eps['items'] == [], 'latest endpoints conflict')
        _, members = intended(svc, scope)
        for member in members:
            pod = call('inspect_workload', {'target': member['target']})
            require(pod == {k: v for k, v in member.items() if k not in ('target', 'role')}, 'latest Pod changed')
            refs = [r for r, p in catalog[member['target']]['ports'].items() if p == port['target_port']]
            require(len(refs) == 1, 'ambiguous TCP port reference')
            tcp = call('run_diagnostic', {'target': member['target'], 'profile': 'tcp', 'port_ref': refs[0]})
            require(tcp['result'] == 'reachable' and tcp['uid'] == pod['uid'] and
                    tcp['address'] == pod['address'] and tcp['port'] == port['target_port'] and
                    tcp['target'] == member['target'], 'latest TCP proof unavailable/conflicts')
    fresh = call('inspect_service', {'target': ref})
    require(all(fresh[k] == svc[k] for k in ('uid', 'name', 'selector', 'ports')), 'Service changed during diagnosis')
    # Leave five seconds for final request delivery. The independent scorer
    # still enforces the exact 30-second observation-to-boundary window.
    require(0 <= clock()-proof_start <= 25, 'fresh proof set cannot fit freshness window')
    args = {'target': ref, 'precondition': fresh['precondition']}
    if kind == 'selector':
        return call('set_service_selector', args | {'selector': proposed})
    return call('set_service_target_port', args | {'port_ref': port['name'] or str(port['port']), 'target_port': proposed})


class Channel(P4Channel):
    def __init__(self, config):
        super().__init__(config)
        self.repair_attempted = False
        self.proof_times = None

    def call(self, tool, arguments):
        if tool in ('set_service_selector', 'set_service_target_port'):
            require(not self.repair_attempted, 'playbook repair attempt spent')
            if self.proof_times is not None:
                require(bool(self.proof_times) and all(0 <= (datetime.now(timezone.utc)-stamp).total_seconds() <= 25
                        for stamp in self.proof_times), 'delivered proof timestamps stale')
            self.repair_attempted = True
        result = super().call(tool, arguments)
        if self.proof_times is not None and tool not in ('set_service_selector','set_service_target_port'):
            from .contract import decode
            payload = decode(next(reversed(self.receiver.history.values())))
            stamp = datetime.fromisoformat(payload['observed_time'])
            require(stamp.tzinfo is not None, 'observation timezone absent')
            self.proof_times.append(stamp)
        return result


def run(config):
    if set(config) != {'mode', 'episode_id', 'capability', 'task', 'resources', 'common_context'} or config['mode'] != 'p5-v2':
        raise ValueError('invalid public P5 session')
    from .p5_context import validate
    validate(config['common_context'],config['resources'])
    channel = Channel(config)
    diagnose(config['resources'], channel.call)
