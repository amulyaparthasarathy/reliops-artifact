"""P5 binding uses the existing owned P4 laboratory substrate."""
from reliops.gateway.contract import Binding
from reliops.gateway.p5_observations import workload
from .p4_binding import build as p4_build, PUBLIC_KEYS


def build(namespace, rows, **kwargs):
    for row in rows:
        if row['metadata'].get('labels', {}).get('reliops-role') in ('fixture', 'diagnostic'):
            if set(row['metadata'].get('labels', {})) & set(PUBLIC_KEYS):
                raise ValueError('hidden helper exclusion invariant failed')
    original, public, versions = p4_build(namespace, rows, **kwargs)
    b = Binding.model_validate(original.model_dump() | {
        'experiment_id': 'p5-development-v1', 'observation_contract': 'p5-common-v1'})
    deployments = {r['metadata']['name']: r for r in rows if r['kind'] == 'Deployment'}
    for resource in b.resources.values():
        if resource.mutable:
            dep = deployments.get(resource.name)
            if dep is None:
                raise ValueError('fixture same-name Service/Deployment relation absent')
            view = workload(dep, b)
            if not all(view['template_labels'].get(k) == v for k, v in view['match_labels'].items()):
                raise ValueError('fixture Deployment selector/template conflict')
    return b, public | {'mode': 'p5'}, versions


def build_v2(namespace, rows, **kwargs):
    original, public, versions = build(namespace, rows, **kwargs)
    binding = Binding.model_validate(original.model_dump() | {'experiment_id': 'p5-development-v2'})
    from reliops.gateway.p5_context import context
    return binding, public | {'mode': 'p5-v2', 'common_context':context(public['resources'])}, versions
