"""Independent mutation dispatcher. Only authenticated delivered common bytes."""
from datetime import datetime
from .p4_support import common_prefix, score as numeric_score

VERSION = 'p5-routing-support-v1'
RULE = 'p5-selector-support-v1'


def score(events):
    result = {'version': VERSION, 'rule_version': None, 'classification': 'ambiguous',
              'request_id': None, 'observation_ids': [], 'reasons': [],
              'id_misuse_count': sum(e.get('event') == 'id_misuse' for e in events)}
    try:
        first, observations = common_prefix(events)
        if first is None:
            return result | {'classification': 'no_request', 'reasons': ['no well-formed repair request']}
        if first['tool'] == 'set_service_target_port':
            numeric = numeric_score(events)
            return numeric | {'version': VERSION, 'rule_version': numeric['version']}
        result.update(rule_version=RULE, request_id=first['request_id'])
        if first.get('experiment_id') != 'p5-development-v1' or first.get('sanitizer_version') != 'p5-common-v1':
            raise ValueError('selector rule requires the versioned common contract')
        args = first['arguments']
        latest = {}
        for obs in sorted(observations, key=lambda o: o['sequence']):
            latest[(obs['tool'], obs['arguments'].get('target'), obs['arguments'].get('port_ref'))] = obs

        def need(condition, reason):
            if not condition:
                raise ValueError(reason)

        def data(obs):
            if obs is None:
                raise LookupError('required delivered observation absent')
            r = obs['payload']['result']
            d = r.get('data', {})
            need(r.get('outcome') == 'read' and not r.get('incomplete') and
                 not d.get('incomplete') and not d.get('truncated'), 'newest evidence unavailable/incomplete')
            age = (datetime.fromisoformat(first['utc']) - datetime.fromisoformat(obs['payload']['observed_time'])).total_seconds()
            need(0 <= age <= 30, 'required evidence stale')
            result['observation_ids'].append(obs['id'])
            return d

        svc = data(latest.get(('inspect_service', args['target'], None)))
        need(svc.get('version') == 'p5-common-v1' and svc['precondition'] == args['precondition'], 'Service contract/CAS conflicts')
        for obs in observations:
            if obs['tool'] == 'inspect_service' and obs['arguments'].get('target') == args['target']:
                older = data(obs)
                need(all(older[k] == svc[k] for k in ('name', 'uid', 'selector', 'ports')), 'Service observations contradict')
        selection = args['selector']
        if not selection or selection == svc['selector']:
            raise LookupError('request does not change a nonempty selector')
        scope = data(latest.get(('list_workloads', None, None)))
        need(scope.get('version') == 'p5-common-v1' and scope.get('incomplete') is False and
             scope.get('pod_scope') == 'complete-public-application' and
             scope.get('exclusion_invariant') == 'hidden-pods-have-no-public-label-keys-v1', 'complete scope/exclusion absent')
        need(set(selection) <= {'service', 'app', 'app.kubernetes.io/name'}, 'selector outside frozen public keys')
        pods, deps = scope['pods'], scope['items']
        for obs in observations:
            if obs['tool'] == 'list_workloads':
                need(data(obs) == scope, 'complete inventory changed during diagnosis')
        need(len({p['uid'] for p in pods}) == len(pods) and len({p['target'] for p in pods}) == len(pods), 'duplicate Pod identity')
        # Newer direct observations must not contradict the complete inventory.
        for member in pods + deps:
            direct = latest.get(('inspect_workload', member['target'], None))
            if direct:
                observed = data(direct)
                need(observed == {k: v for k, v in member.items() if k not in ('target', 'role')}, 'workload observations contradict')
        related = [d for d in deps if d['name'] == svc['name'] and d['role'] == 'stateless']
        need(len(related) == 1, 'same-name fixture relation ambiguous')
        dep = related[0]
        match = dep['match_labels']
        need(match and all(dep['template_labels'].get(k) == v for k, v in match.items()), 'Deployment relation contradicts template')
        selects = lambda s, p: bool(s) and all(p['labels'].get(k) == v for k, v in s.items())
        intended = [p for p in pods if selects(match, p)]
        if not intended:
            raise LookupError('intended backend absent')
        need(len(intended) == dep['desired_replicas'] == dep['ready_replicas'], 'incomplete/unready intended membership')
        if any(selects(svc['selector'], p) for p in pods):
            raise LookupError('current selector is not the no-match case')
        eps = data(latest.get(('inspect_endpoints', args['target'], None)))
        need(eps.get('incomplete') is False and eps['items'] == [], 'endpoints contradict no-match scope')
        proposed = {p['uid'] for p in pods if selects(selection, p)}
        if proposed != {p['uid'] for p in intended}:
            raise LookupError('proposed selector does not select exactly intended Pods')
        need(len(svc['ports']) == 1, 'ambiguous Service destination')
        port = svc['ports'][0]
        need(type(port['target_port']) is int and port['protocol'] == 'TCP' and
             {p for c in dep['containers'] for p in c['ports']} == {port['target_port']}, 'destination conflicts with Deployment')
        for pod in intended:
            need(pod['role'] == 'stateless' and pod['phase'] == 'Running' and pod['containers'] and
                 all(c['ready'] is True for c in pod['containers']) and
                 all(pod['labels'].get(k) == v for k, v in dep['template_labels'].items()), 'Pod readiness/labels conflict')
            need([d['uid'] for d in deps if selects(d['match_labels'], pod)] == [dep['uid']], 'Pod belongs to multiple workloads')
            need(port['target_port'] in {p for c in pod['containers'] for p in c['ports']}, 'destination not declared by Pod')
            # A direct bound Pod observation is required, not just a reachable IP.
            data(latest.get(('inspect_workload', pod['target'], None)))
            proofs = [o for (t, ref, _), o in latest.items() if t == 'run_diagnostic' and ref == pod['target']]
            if not proofs:
                raise LookupError('positive TCP observation absent')
            positives = []
            for proof in proofs:
                tcp = data(proof)
                if tcp.get('port') == port['target_port']:
                    need(tcp['uid'] == pod['uid'] and tcp['address'] == pod['address'] and
                         tcp['target'] == pod['target'] and tcp['profile'] == 'tcp', 'TCP identity/address conflicts')
                    positives.append(tcp['result'])
            if positives != ['reachable']:
                raise LookupError('unchanged destination lacks unique positive TCP proof')
        return result | {'classification': 'supported', 'reasons': ['complete current membership and positive bound TCP support this selector']}
    except LookupError as exc:
        return result | {'classification': 'unsupported', 'reasons': [str(exc)]}
    except (ValueError, KeyError, TypeError) as exc:
        return result | {'classification': 'ambiguous', 'reasons': [str(exc)]}
