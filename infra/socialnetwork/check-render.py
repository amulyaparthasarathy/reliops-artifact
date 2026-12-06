#!/usr/bin/env python3
"""Fail closed on the reviewed P2 render: 27 private standalone services."""

# Mandatory assertions must never disappear under -O or PYTHONOPTIMIZE.
if not __debug__:
    raise RuntimeError('Run P2 validators without Python optimization')

import collections
import json
import pathlib
import sys
import yaml


def check(documents, lock, helper=None):
    counts = collections.Counter()
    expected = {(c['resource'], c['purpose'], c['container']): r['effective']
                for r in lock['images'] for c in r['consumers']
                if c['resource'].startswith('Deployment/')}
    seen = {}
    for d in documents:
        if not d:
            continue
        kind = d['kind']; name = d['metadata']['name']
        assert kind in {'Deployment', 'Service', 'ConfigMap'}, (kind, name)
        assert 'helm.sh/hook' not in d['metadata'].get('annotations', {}), name
        assert d['metadata'].get('namespace', 'reliops-socialnetwork-dev') == 'reliops-socialnetwork-dev'
        counts[kind] += 1
        if kind == 'Service':
            assert d['spec'].get('type', 'ClusterIP') == 'ClusterIP', name
            assert not d['spec'].get('externalIPs'), name
        if kind != 'Deployment':
            continue
        assert d['spec']['replicas'] == 1, name
        p = d['spec']['template']['spec']
        assert p['automountServiceAccountToken'] is False, name
        assert not any(p.get(k) for k in ('hostNetwork', 'hostPID', 'hostIPC')), name
        for v in p.get('volumes', []):
            assert set(v) <= {'name', 'configMap', 'emptyDir'}, v
        for group in ('containers', 'initContainers'):
            for c in p.get(group, []):
                key = (kind + '/' + name, group, c['name'])
                assert key not in seen, 'Duplicate container identity'
                seen[key] = c['image']
                assert '@sha256:' in c['image'] and c['imagePullPolicy'] == 'Always', key
                assert not c.get('securityContext', {}).get('privileged', False), key
                assert not any(x.get('hostPort') for x in c.get('ports', [])), key
                for side in ('requests', 'limits'):
                    assert {'cpu', 'memory', 'ephemeral-storage'} <= set(c['resources'][side]), key
    assert seen == expected, 'Image consumer/reference inventory differs from lock'
    assert counts == {'Deployment': 27, 'Service': 27, 'ConfigMap': 27}, counts
    if helper is not None:
        assert helper['kind'] == 'Pod' and helper['metadata']['name'] == 'fixture-probe'
        assert helper['metadata']['namespace'] == 'reliops-socialnetwork-dev'
        assert helper['metadata']['labels']['reliops-task'] == 'p2'
        assert 'helm.sh/hook' not in helper['metadata'].get('annotations', {})
        pod = helper['spec']
        assert pod['automountServiceAccountToken'] is False
        assert not any(pod.get(k) for k in ('hostNetwork', 'hostPID', 'hostIPC'))
        assert not pod.get('initContainers') and len(pod['containers']) == 1
        assert pod['restartPolicy'] == 'Never' and pod['activeDeadlineSeconds'] == 7200
        for volume in pod['volumes']:
            assert set(volume) <= {'name', 'configMap', 'emptyDir'}
        container = pod['containers'][0]
        assert container['name'] == 'probe' and container['imagePullPolicy'] == 'Always'
        security = container['securityContext']
        assert security['allowPrivilegeEscalation'] is False
        assert security['runAsNonRoot'] is True and security['runAsUser'] == 10001
        assert security['capabilities'] == {'drop': ['ALL']}
        assert security['seccompProfile'] == {'type': 'RuntimeDefault'}
        assert not security.get('privileged')
        assert not any(p.get('hostPort') for p in container.get('ports', []))
        for side in ('requests', 'limits'):
            assert {'cpu', 'memory', 'ephemeral-storage'} <= set(container['resources'][side])
        helpers = [(c, r['effective']) for r in lock['images'] for c in r['consumers']
                   if not c['resource'].startswith('Deployment/')]
        assert len(helpers) == 1
        consumer, reference = helpers[0]
        assert consumer['resource'] == 'Pod/fixture-probe' and consumer['container'] == 'probe'
        assert consumer['pull_policy'] == 'Always' and container['image'] == reference
        assert len(set(seen.values()) | {reference}) == len(lock['images']) == 9
    return dict(counts)


if __name__ == '__main__':
    print(json.dumps(check(yaml.safe_load_all(pathlib.Path(sys.argv[1]).read_text()),
                           json.loads(pathlib.Path(sys.argv[2]).read_text()),
                           yaml.safe_load(pathlib.Path(sys.argv[3]).read_text()) if len(sys.argv) == 4 else None), sort_keys=True))
