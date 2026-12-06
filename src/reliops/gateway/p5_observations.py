"""Current common fields only. No healthy state, scenario or scorer imports."""
from . import sanitize

VERSION = "p5-common-v1"
EXCLUSION = "hidden-pods-have-no-public-label-keys-v1"


def require(value):
    if not value:
        raise ValueError("current public scope cannot be established")


def full_labels(raw, binding):
    projected = sanitize.labels(raw, binding)
    require(all(projected.get(k) == v for k, v in raw.items() if k in binding.public_label_keys))
    return projected


def workload(raw, binding):
    result = sanitize.workload(raw, binding)
    require(not raw['metadata'].get('deletionTimestamp'))
    result['labels'] = full_labels(raw['metadata'].get('labels', {}), binding)
    if raw['kind'] == 'Deployment':
        selector = raw['spec']['selector']
        require(set(selector) <= {'matchLabels', 'matchExpressions'} and not selector.get('matchExpressions'))
        match = selector.get('matchLabels', {})
        require(match and set(match) <= set(binding.public_label_keys))
        result['match_labels'] = full_labels(match, binding)
        result['template_labels'] = full_labels(raw['spec']['template']['metadata'].get('labels', {}), binding)
    else:
        result['address'] = raw.get('status', {}).get('podIP')
    result['version'] = VERSION
    return result


def inventory(engine):
    b = engine.b
    results = {}
    for kind in ('Deployment', 'Pod'):
        rows, incomplete = engine.api.listing(kind)
        require(not incomplete)
        bound = {r.name: (ref, r) for ref, r in b.resources.items() if r.kind == kind}
        seen, projected = set(), []
        for raw in rows:
            meta = raw['metadata']
            require(raw['kind'] == kind and meta.get('namespace') == b.namespace)
            if meta['name'] not in bound:
                # The only excluded current objects are helpers with NO public
                # selection keys. Identities and labels never enter the payload.
                require(kind == 'Pod' and meta.get('labels', {}).get('reliops-role') in ('fixture', 'diagnostic'))
                require(not set(meta.get('labels', {})) & set(b.public_label_keys))
                continue
            ref, r = bound[meta['name']]
            require(ref not in seen and meta['uid'] == r.uid)
            if kind == 'Pod':
                require(raw.get('status', {}).get('podIP') == r.address)
            seen.add(ref)
            projected.append({'target': ref, 'role': r.role, **workload(raw, b)})
        require(seen == {ref for ref, _ in bound.values()})
        results['items' if kind == 'Deployment' else 'pods'] = sorted(projected, key=lambda p: p['target'])
    return dict(results, version=VERSION, incomplete=False, pod_scope='complete-public-application',
                exclusion_invariant=EXCLUSION)


def observe(engine, tool, args):
    if tool == 'list_workloads':
        return inventory(engine)
    r = engine.resource(args['target'], {'Service'} if tool == 'inspect_service' else {'Pod', 'Deployment'})
    raw = engine.current(r)
    if tool == 'inspect_service':
        selector = raw['spec'].get('selector', {})
        require(selector and set(selector) <= set(engine.b.public_label_keys))
        result = sanitize.service(raw, engine.b, engine.precondition(raw))
        require(result['selector'] == selector and not raw['metadata'].get('deletionTimestamp'))
        return dict(result, version=VERSION)
    return workload(raw, engine.b)
