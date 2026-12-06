"""In-memory Kubernetes resources and native helper execution for the integration test."""

import base64
from contextlib import nullcontext
from copy import deepcopy
import json
import re
import subprocess
import time
import uuid

from fixture_transport_store import SocialNetwork


def encoded(value):
    return json.dumps(value, separators=(',', ':')).encode()


def ref(row):
    meta = row['metadata']
    return dict(kind=row['kind'], apiVersion=row['apiVersion'], name=meta['name'], uid=meta['uid'])


PLURALS = {'Namespace': 'namespaces', 'Deployment': 'deployments', 'ReplicaSet': 'replicasets',
           'Pod': 'pods', 'EndpointSlice': 'endpointslices', 'Service': 'services', 'ConfigMap': 'configmaps',
           'ServiceAccount': 'serviceaccounts', 'Role': 'roles', 'RoleBinding': 'rolebindings',
           'NetworkPolicy': 'networkpolicies', 'Endpoints': 'endpoints', 'PersistentVolumeClaim': 'persistentvolumeclaims'}


class ClusterAPI:
    def __init__(self, rec, app, temp):
        self.record, self.temp = rec, temp
        self.rows, self.stores, self.tokens, self.calls = {}, {}, {}, []
        self.version = 0
        for original in app.values():
            row = deepcopy(original)
            self.rows[(row['metadata'].get('namespace'), row['kind'], row['metadata']['name'])] = row
        self.rows[None, 'Namespace', 'kube-system'] = {'kind': 'Namespace', 'apiVersion': 'v1',
            'metadata': {'name': 'kube-system', 'uid': rec['kube_system_uid']}}

    def bump(self):
        self.version += 1
        return str(self.version)

    def list(self, ns, kinds):
        return [row for (namespace, kind, _), row in self.rows.items() if namespace == ns and kind in kinds]

    def pod_status(self, row):
        spec = row['spec']
        account = spec.setdefault('serviceAccountName', 'default')
        assert account == 'default' or (row['metadata']['namespace'], 'ServiceAccount', account) in self.rows
        spec.setdefault('terminationGracePeriodSeconds', 30)
        row['status'] = {'phase': 'Running', 'podIP': '10.1.0.' + str(1 + len(self.list(row['metadata']['namespace'], ['Pod']))),
                         'containerStatuses': [{'name': c['name'], 'ready': True, 'restartCount': 0,
                         'state': {'running': {}}, 'containerID': 'containerd://' + uuid.uuid4().hex} for c in spec['containers']]}

    def create(self, ns, row):
        kind, meta = row['kind'], row['metadata']
        name = meta['name']
        key = (ns, kind, name)
        assert key not in self.rows and ns == meta.get('namespace')
        if ns is None:
            assert kind == 'Namespace' and re.fullmatch(r'reliops-p4-[0-9a-f]{20}', name)
            self.stores[name] = SocialNetwork(self.temp / name, lambda: self.service_ready(name))
        else:
            assert ns in self.stores and (None, 'Namespace', ns) in self.rows
        meta.update(uid=str(uuid.uuid4()), resourceVersion=self.bump())
        self.rows[key] = row
        if kind == 'Deployment':
            template = row['spec']['template']
            template['spec'].setdefault('terminationGracePeriodSeconds', 30)
            row['status'] = {'readyReplicas': 1, 'availableReplicas': 1}
            replica = self.create(ns, dict(apiVersion='apps/v1', kind='ReplicaSet', spec={'template': deepcopy(template)},
                metadata={'name': name + '-rs', 'namespace': ns, 'ownerReferences': [dict(ref(row), controller=True)]}))
            self.create(ns, dict(apiVersion='v1', kind='Pod', spec=deepcopy(template['spec']),
                metadata=dict(deepcopy(template['metadata']), name=name + '-rs-pod', namespace=ns,
                              ownerReferences=[dict(ref(replica), controller=True)])))
        elif kind == 'Pod':
            self.pod_status(row)
            self.sync_slices(ns)
        elif kind == 'Service':
            self.create(ns, {'apiVersion': 'discovery.k8s.io/v1', 'kind': 'EndpointSlice', 'addressType': 'IPv4',
                'metadata': {'name': name + '-slice', 'namespace': ns, 'labels': {'kubernetes.io/service-name': name},
                             'ownerReferences': [dict(ref(row), controller=True)]}})
            self.sync_slices(ns)
        return row

    def targets(self, ns, service):
        selector = service['spec']['selector']
        return [pod for pod in self.list(ns, ['Pod']) if selector and all(
            pod['metadata'].get('labels', {}).get(key) == val for key, val in selector.items())]

    def sync_slices(self, ns):
        for endpoint in self.list(ns, ['EndpointSlice']):
            name = endpoint['metadata']['labels']['kubernetes.io/service-name']
            service = self.rows[ns, 'Service', name]
            endpoint['endpoints'] = [dict(addresses=[pod['status']['podIP']], conditions={'ready': True},
                targetRef=dict(ref(pod), namespace=ns)) for pod in self.targets(ns, service)]
            endpoint['ports'] = [dict(name=port['name'], port=port['targetPort'], protocol=port.get('protocol', 'TCP'))
                                 for port in service['spec']['ports']]

    def pod_socket(self, ns, address, timeout):
        assert 0 < timeout <= 5
        host, port = address
        pod, = [row for row in self.list(ns, ['Pod']) if row['status']['podIP'] == host]
        if port not in self.listeners(ns, pod):
            raise ConnectionRefusedError
        if port == 6379:
            return nullcontext(self.stores[ns].redis(self.deployment(ns, pod)))
        return nullcontext()

    def listeners(self, ns, pod):
        workload = self.deployment(ns, pod)
        configs = self.rows.get((ns, 'ConfigMap', workload), {}).get('data', {})
        if 'nginx.conf' in configs:
            return {int(port) for port in re.findall(r'^\s*listen\s+(\d+)[ ;]', configs['nginx.conf'], re.MULTILINE)}
        if 'service-config.json' in configs:
            endpoint = json.loads(configs['service-config.json']).get(workload, {})
            if endpoint.get('addr') == workload and type(endpoint.get('port')) is int:
                return {endpoint['port']}
        if workload.endswith('-redis'):
            return {6379}
        raise AssertionError('no synthetic listener model for: ' + workload)

    def service_ready(self, ns):
        service = self.rows[ns, 'Service', 'compose-post-service']
        return any(service['spec']['ports'][0]['targetPort'] in self.listeners(ns, pod) for pod in self.targets(ns, service))

    def deployment(self, ns, pod):
        owner, = pod['metadata']['ownerReferences']
        replica = self.rows[ns, 'ReplicaSet', owner['name']]
        assert owner['uid'] == replica['metadata']['uid']
        owner, = replica['metadata']['ownerReferences']
        assert self.rows[ns, 'Deployment', owner['name']]['metadata']['uid'] == owner['uid']
        return owner['name']

    def patch_service(self, ns, name, body):
        row = self.rows[ns, 'Service', name]
        spec = deepcopy(row['spec'])
        for op in body:
            verb, path, value = (op[key] for key in ('op', 'path', 'value'))
            if verb == 'test':
                target = row
                for part in path[1:].split('/'):
                    target = target[int(part) if isinstance(target, list) else part]
                if target != value:
                    raise ValueError('Kubernetes precondition conflict')
            elif verb in ('replace', 'add') and re.fullmatch(r'/spec/ports/[0-9]+/targetPort', path):
                port = spec['ports'][int(path.split('/')[3])]
                assert verb == 'add' or 'targetPort' in port
                port['targetPort'] = value
            else:
                raise AssertionError(op)
        row['spec'] = spec
        row['metadata']['resourceVersion'] = self.bump()
        self.sync_slices(ns)
        return row

    def delete(self, ns, kind, name, body):
        row = self.rows[ns, kind, name]
        assert body['preconditions'] == {'uid': row['metadata']['uid']}
        if kind == 'Deployment':
            assert body['propagationPolicy'] == 'Foreground'
            for replica in self.list(ns, ['ReplicaSet']):
                if replica['metadata']['ownerReferences'][0]['uid'] == row['metadata']['uid']:
                    for pod in self.list(ns, ['Pod']):
                        if any(parent['uid'] == replica['metadata']['uid'] for parent in pod['metadata'].get('ownerReferences', [])):
                            del self.rows[ns, 'Pod', pod['metadata']['name']]
                    del self.rows[ns, 'ReplicaSet', replica['metadata']['name']]
        elif kind == 'Namespace':
            assert name in self.stores
            for key in list(self.rows):
                if key[0] == name:
                    del self.rows[key]
            del self.stores[name]
        del self.rows[ns, kind, name]
        if kind in ('Pod', 'Deployment'):
            self.sync_slices(ns)
        self.calls.append(('delete', ns, kind, name))
        return {'apiVersion': 'v1', 'kind': 'Status', 'status': 'Success', 'details': {'uid': row['metadata']['uid']}}

    def exec(self, ns, target, command, raw):
        store = self.stores[ns]
        if target == 'p4-fixture':
            if command == ['tar', 'czf', '-', '-C', '/state', '.']:
                return store.archive()
            contents = self.rows[ns, 'ConfigMap', target]['data']
            return store.worker(contents, command, raw, lambda address, timeout: self.pod_socket(ns, address, timeout))
        if target.startswith('deployment/'):
            deployment = target.split('/')[1]
            assert (ns, 'Deployment', deployment) in self.rows
        else:
            deployment = self.deployment(ns, self.rows[ns, 'Pod', target])
        if command[:3] == ['mongo', '--quiet', '--eval']:
            return store.mongo(deployment, command[3])
        assert command == ['redis-cli', 'CLIENT', 'PAUSE', '480000', 'WRITE'] and deployment.endswith('-redis')
        assert deployment not in store.fences
        store.fences.add(deployment)
        return b'OK'

    def kubectl(self, argv, **kwargs):
        from fixture_scope import KINDS

        assert argv[:6] == ['kubectl', '--kubeconfig', self.record['kubeconfig'], '--context',
                            self.record['api_binding']['context'], '--request-timeout=20s']
        ns, args = None, argv[6:]
        if args[:1] == ['-n']:
            ns, args = args[1], args[2:]
        if args[:3] == ['create', '-f', '-']:
            output = encoded(self.create(ns, json.loads(kwargs['input'])))
        elif args[:2] == ['create', 'token']:
            account, bound, uid = args[2], args[-2].split('=')[1], args[-1].split('=')[1]
            assert args[3:5] == ['--duration=15m', '--bound-object-kind=Pod'] and self.rows[ns, 'Pod', bound]['metadata']['uid'] == uid
            if self.rows[ns, 'Pod', bound]['spec']['serviceAccountName'] != account:
                if kwargs.get('check'):
                    raise subprocess.CalledProcessError(1, argv, stderr=b'bound Pod service account differs')
                return subprocess.CompletedProcess(argv, 1, b'', b'bound Pod service account differs')
            now = int(time.time())
            payload = base64.urlsafe_b64encode(encoded(dict(iat=now, exp=now+900, nonce=uuid.uuid4().hex))).rstrip(b'=')
            output = b'test.' + payload + b'.test'
            self.tokens[output.decode()] = (ns, account, self.rows[ns, 'ServiceAccount', account]['metadata']['uid'], bound, uid, now+900)
        elif args == ['api-resources', '--namespaced=true', '--verbs=list', '-o', 'name']:
            output = '\n'.join((*KINDS, 'persistentvolumeclaims')).encode()
        elif args[0] == 'wait':
            if args[1] == '--for=delete':
                for entry in args[2:-1]:
                    resource, name = entry.split('/')
                    assert (ns, resource.capitalize(), name) not in self.rows
            elif args[1] == '--for=condition=Available':
                assert len(self.list(ns, ['Deployment'])) == 27 and all(row['status']['availableReplicas'] == 1 for row in self.list(ns, ['Deployment']))
            else:
                assert args[1] == '--for=condition=Ready' and self.rows[ns, 'Pod', args[2].split('/')[1]]['status']['phase'] == 'Running'
            output = b''
        elif args[:2] == ['get', 'namespace']:
            assert ns is None or ns == args[2]
            row = self.rows.get((None, 'Namespace', args[2]))
            if not row:
                assert '--ignore-not-found' in args
            output = encoded(row) if row else b''
        elif args[0] == 'get':
            kinds = [next(kind for kind, plural in PLURALS.items() if base.split('.')[0].lower() in (plural, kind.lower()))
                     for base in args[1].split(',')]
            if '--all-namespaces' in args:
                selector = args[args.index('--field-selector')+1]
                assert selector.startswith('metadata.namespace=')
                ns = selector.split('=')[1]
            if not args[2].startswith('-'):
                output = encoded(self.rows[ns, kinds[0], args[2]])
            else:
                rows = self.list(ns, kinds)
                output = encoded({'apiVersion': 'v1', 'kind': 'List', 'items': rows}) if args[-1] == 'json' else '\n'.join(
                    row['kind'].lower() + '/' + row['metadata']['name'] for row in rows).encode()
        elif args[0] == 'exec':
            separator = args.index('--')
            output = self.exec(ns, args[separator-1], args[separator+1:], kwargs.get('input'))
        else:
            raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, 0, output, b'')
