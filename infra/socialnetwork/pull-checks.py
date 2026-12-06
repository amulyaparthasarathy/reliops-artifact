#!/usr/bin/env python3
"""Emit two sequential image-check Pods from a saved Ready-node inventory."""

# Mandatory assertions must never disappear under -O or PYTHONOPTIMIZE.
if not __debug__:
    raise RuntimeError('Run P2 validators without Python optimization')

import json
import pathlib
import sys
import yaml

lock = json.loads(pathlib.Path(sys.argv[1]).read_text())
nodes = json.loads(pathlib.Path(sys.argv[2]).read_text())['items']
assert len(nodes) == 2
helper = next(r['effective'] for r in lock['images'] if '/library/python:' in r['original'])
for i, node in enumerate(nodes):
    assert node['status']['nodeInfo']['architecture'] == 'amd64'
    assert any(c['type'] == 'Ready' and c['status'] == 'True' for c in node['status']['conditions'])
    containers = []
    for j, record in enumerate(lock['images']):
        command = ['/bin/sh', '-c', 'exit 0']
        if 'jaegertracing/' in record['original']:
            command = ['/go/bin/all-in-one-linux', '--help']
        containers.append({'name': f'image-{j}', 'image': record['effective'],
            'imagePullPolicy': 'Always', 'command': command,
            'resources': {'requests': {'cpu': '10m', 'memory': '32Mi', 'ephemeral-storage': '50Mi'},
                          'limits': {'cpu': '200m', 'memory': '128Mi', 'ephemeral-storage': '256Mi'}},
            'securityContext': {'allowPrivilegeEscalation': False}})
    doc = {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': {
        'name': f'image-check-{i}', 'namespace': 'reliops-socialnetwork-dev',
        'labels': {'reliops-task': 'p2', 'purpose': 'image-check'}},
        'spec': {'nodeSelector': {'kubernetes.io/hostname': node['metadata']['labels']['kubernetes.io/hostname']},
                 'automountServiceAccountToken': False, 'restartPolicy': 'Never',
                 'activeDeadlineSeconds': 600, 'initContainers': containers,
                 'containers': [{'name': 'complete', 'image': helper, 'imagePullPolicy': 'Always',
                     'command': ['python3', '-c', 'print("all image checks completed")'],
                     'resources': containers[0]['resources'],
                     'securityContext': {'allowPrivilegeEscalation': False}}]}}
    print('---')
    print(yaml.safe_dump(doc, sort_keys=False))
