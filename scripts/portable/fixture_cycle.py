"""Run the original P4/M12 trusted probes in a new private namespace."""

import base64
import importlib.util
import os
import secrets
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml
from kubernetes import client, config

from application import check_admitted_images, persist
from fixture_proof import storage_inventory
from fixture_scope import FIXTURE, KINDS, ROOT, checked_pins, need, owned_inventory
from reliops.environment.p4_binding import owned_namespace
from reliops.environment.p4_reset import authorize_deletion
from reliops.gateway.contract import decode, digest, encode
from run_contract import scenario


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


m12 = module('portable_m12', 'scripts/m12/controller.py')
p4 = m12.p4
p6 = module('portable_p6', 'scripts/p6/controller.py')
evidence = module('portable_evidence', 'scripts/m12/evidence.py')


def identity(installation, lane):
    return dict(namespace='reliops-p4-' + secrets.token_hex(10), session='run-' + secrets.token_hex(12),
                episode='episode_' + secrets.token_hex(12), initialization='init_' + secrets.token_hex(12),
                owner=installation['owner_nonce'], lane=lane, cluster_id=installation['cluster_id'],
                source=installation['source_commit'], floor=datetime.now(timezone.utc).isoformat(),
                roots={}, expected={}, namespace_uid=None, phase='new')


def namespace_intents(cycle):
    return [event['data'] for event in cycle.ledger.events if event['event'] == 'creation_intent' and
            event['data']['object'].startswith('Namespace/')]


def create_scope(cycle):
    return digest({key: cycle.record[key] for key in ('cluster_id', 'kube_system_uid', 'api_binding', 'owner_nonce')})


def reconcile_namespace_create(cycle):
    intents = namespace_intents(cycle)
    if not intents:
        return
    pending = ('namespace create pending even if GET reports NotFound: preserve the lifecycle ledger and native '
               'receipts for the installation owner; do not recreate, adopt or delete by name')
    need(len(intents) == 1, pending)
    intent = intents[0]
    step = intent.get('command_step')
    need(intent['object'] == 'Namespace/' + cycle.namespace and intent.get('namespace_uid') is None and
         type(step) is int and step > 0 and intent.get('cluster_sha256') == create_scope(cycle), pending)
    def native(suffix):
        path = cycle.root / f'{step:03d}-create-owned.{suffix}'
        need(path.is_file() and path.resolve() == path, pending)
        return decode(path.read_bytes())
    try:
        need(native('command.json') == cycle.kbase + ['create', '-f', '-', '-o', 'json'], pending)
        result = native('result.json')
        need(type(result.get('returncode')) is int and result['returncode'] == 0 and 'timeout' not in result, pending)
        application, receipt = native('stdin'), native('stdout')
        need(digest(application) == intent['document_sha256'], pending)
        for item in (application, receipt):
            need(item['apiVersion'] == 'v1' and item['kind'] == 'Namespace' and
                 item['metadata']['name'] == cycle.namespace and 'namespace' not in item['metadata'], pending)
            owned_namespace(item, cycle.owner, cycle.session)
        uid = receipt['metadata']['uid']
        need(isinstance(uid, str) and uid.strip() == uid and uid, pending)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise ValueError(pending) from exc
    cycle.namespace_uid = cycle.state['namespace_uid'] = uid
    cycle.checkpoint()


def verify_workload_images(intended, rows):
    deployments = {doc['metadata']['name']: doc for doc in intended if doc['kind'] == 'Deployment'}
    replica_owners = {}
    def controller(row, kind):
        owners = [ref for ref in row['metadata'].get('ownerReferences', []) if ref.get('controller') is True]
        need(len(owners) == 1 and owners[0]['kind'] == kind, 'workload image owner differs')
        return owners[0]
    live_deployments = {row['metadata']['name']: row for row in rows if row['kind'] == 'Deployment'}
    need(set(live_deployments) == set(deployments), 'incomplete fixture deployment inventory')
    for name, row in live_deployments.items():
        check_admitted_images(deployments[name], row)
    for row in rows:
        if row['kind'] == 'ReplicaSet':
            owner = controller(row, 'Deployment')
            name = owner['name']
            need(name in deployments and owner['uid'] == live_deployments[name]['metadata']['uid'], 'unbound ReplicaSet')
            check_admitted_images(deployments[name], {'kind':'Pod', 'spec':row['spec']['template']['spec']})
            replica_owners[(row['metadata']['name'], row['metadata']['uid'])] = name
    populated = set()
    pod_uids = []
    for row in rows:
        if row['kind'] == 'Pod' and row['metadata'].get('ownerReferences'):
            owner = controller(row, 'ReplicaSet')
            name = replica_owners.get((owner['name'], owner['uid']))
            need(name in deployments, 'unbound workload Pod')
            check_admitted_images(deployments[name], row)
            populated.add(name)
            pod_uids.append(row['metadata']['uid'])
    need(populated == set(deployments), 'fixture readiness missing a workload Pod')
    return sorted(pod_uids)


class Cycle(m12.CommonWriteContract, p4.Cycle):
    helper = 'p4-fixture'
    gateway_helper = 'p4-tcp'
    account = 'p4-gateway'
    audit_mutations = p6.Cycle.audit_mutations

    def __init__(self, installation, directory, state, authority):
        self.root, self.record, self.state = directory, installation, state
        for field in ('namespace', 'owner', 'session', 'episode', 'initialization', 'floor', 'namespace_uid'):
            setattr(self, field, state[field])
        need(self.owner == installation['owner_nonce'] and state['cluster_id'] == installation['cluster_id'] and
             state['source'] == installation['source_commit'], 'fixture binding changed')
        self.expected = state['expected']
        self.report = state.setdefault('report', dict(version=m12.VERSION, episode_id=self.episode,
            initialization_id=self.initialization, namespace=self.namespace, setup_valid=False, started=False,
            actor_kind='model' if state['lane'] == 'episode' else 'deterministic_playbook'))
        self.actor_kind = self.report['actor_kind']
        self.operations = state.setdefault('operations', {})
        self.responses = state.setdefault('responses', {})
        self.step = max((int(p.name.split('-')[0]) for p in directory.glob('[0-9]*-*.json')
                         if p.name.split('-')[0].isdigit()), default=0)
        self.scenario = scenario()
        self.control = authority
        self.core = authority.core
        self.kbase = authority.kbase
        self.k = self.kbase + ['-n', self.namespace]
        self.ledger = m12.Ledger(directory / 'lifecycle.jsonl', self.episode, self.initialization)
        self.deadline = time.monotonic() + 30
        self.ceiling = float('inf')

    def checkpoint(self):
        persist(self.root / 'state.json', self.state)

    def transition(self, state, seconds):
        self.deadline = min(time.monotonic() + seconds, self.ceiling)
        need(time.monotonic() < self.deadline, 'fixture phase deadline expired')
        self.ledger.append('transition', state=state, deadline_monotonic=self.deadline)

    def assert_namespace(self):
        need(self.namespace_uid, 'no saved namespace UID')
        value = self.control.namespace(self.namespace)
        need(value is not None, 'fixture namespace no longer exists')
        owned_namespace(value, self.owner, self.session, self.namespace_uid)
        return value

    def get(self, resource, name=None):
        result = super().get(resource, name)
        if name:
            meta = result['metadata']
            key = result['kind'] + '/' + name
            need(meta['name'] == name and meta.get('namespace') == self.namespace and
                 meta['uid'] == (self.state['roots'].get(key) or self.expected.get(key)),
                 'native fixture target UID differs')
        return result

    def assert_target(self, kind, name):
        self.assert_namespace()
        uid = self.expected.get(kind + '/' + name) or self.state['roots'].get(kind + '/' + name)
        need(uid, 'native fixture target UID differs')
        target = self.get(kind, name)
        need(target['kind'] == kind and target['metadata']['uid'] == uid, 'native fixture target UID differs')
        return target

    @property
    def token_pod(self):
        return self.helper if self.state['lane'] == 'witness' else self.gateway_helper

    def check_token_pod(self, pod):
        meta, spec = pod['metadata'], pod['spec']
        need(pod['kind'] == 'Pod' and meta['namespace'] == self.namespace and meta['name'] == self.token_pod and
             meta['uid'] == self.state['roots']['Pod/' + self.token_pod] and not meta.get('deletionTimestamp') and
             spec.get('serviceAccountName') == self.account, 'token-bound Pod identity differs')
        storage_inventory([pod])
        need(all(not container.get('envFrom') and not any('secretKeyRef' in env.get('valueFrom', {})
                 for env in container.get('env', [])) for container in spec['containers'] + spec.get('initContainers', [])),
             'token-bound Pod exposes environment credentials')

    def create_gateway_account(self):
        self.create_owned({'apiVersion': 'v1', 'kind': 'ServiceAccount', 'metadata': {'name': self.account,
                           'namespace': self.namespace}, 'automountServiceAccountToken': False})

    def namespace_capture(self):
        raw = self.command('retirement-namespace', self.kbase + ['get', 'namespace', self.namespace, '-o', 'json']).stdout
        value = decode(raw)
        owned_namespace(value, self.owner, self.session, self.namespace_uid)
        return value

    def verify_healthy_destination(self):
        self.transition('healthy_destination', 45)
        service = self.get('service', self.scenario.service)
        selector = service['spec']['selector']
        port, = [port for port in service['spec']['ports'] if port['name'] == self.scenario.port_name]
        need(selector and port['targetPort'] == int(self.scenario.port_name), 'unexpected initial numeric destination')
        pod, = [pod for pod in self.get('pods')['items'] if all(pod['metadata'].get('labels', {}).get(key) == value
                for key, value in selector.items())]
        uid, address = pod['metadata']['uid'], pod['status']['podIP']
        need(self.expected.get('Pod/' + pod['metadata']['name']) == uid, 'healthy listener pod not owned')
        endpoint, = [row for row in self.get('endpointslices')['items'] if
                     row['metadata']['labels'].get('kubernetes.io/service-name') == self.scenario.service]
        target, = endpoint['endpoints']
        need(self.expected.get('EndpointSlice/' + endpoint['metadata']['name']) == endpoint['metadata']['uid'] and
             target['conditions'].get('ready') is True and target['targetRef']['uid'] == uid and
             target['addresses'] == [address] and [entry['port'] for entry in endpoint['ports']
             if entry['name'] == self.scenario.port_name] == [port['targetPort']], 'healthy endpoint differs')
        result = self.worker('listener', {'op_id':'healthy-listener', 'host':address, 'port':port['targetPort']})
        need(result['result'] == 'reachable', 'healthy listener unreachable')
        self.ledger.append('healthy_destination_verified', service_uid=service['metadata']['uid'], pod_uid=uid,
                           slice_uid=endpoint['metadata']['uid'], destination=port['targetPort'], result=result)

    def command(self, label, argv, **kwargs):
        if argv[:len(self.k)] == self.k and argv[len(self.k)] == 'exec':
            target = next(arg for arg in argv[len(self.k)+1:] if not arg.startswith('-'))
            kind, name = ('Deployment', target.split('/', 1)[1]) if target.startswith('deployment/') else ('Pod', target)
            self.assert_target(kind, name)
        longest_receipt = f'{self.step + 1:03d}-{label}.native-start.json'
        name_max = os.pathconf(self.root, 'PC_NAME_MAX')
        if name_max != -1 and len(os.fsencode(longest_receipt)) > name_max:
            label = 'command-' + digest([label, argv])
        return super().command(label, argv, **kwargs)

    def refresh_owned(self, exhaustive=False, point=None):
        namespace = self.assert_namespace()
        kinds = list(KINDS)
        if exhaustive:
            resources = self.command('discover-namespace-types', self.kbase + ['api-resources', '--namespaced=true',
                '--verbs=list', '-o', 'name'], timeout=30).stdout.decode().splitlines()
            need(set(KINDS) <= set(resources), 'incomplete namespace API discovery')
            if 'ciliumendpoints.cilium.io' in resources:
                kinds.append('ciliumendpoints.cilium.io')
            others = sorted(set(resources) - set(kinds) - {'events', 'events.events.k8s.io', 'pods.metrics.k8s.io'})
            if others:
                output = self.command('unknown-resource-check', self.k + ['get', ','.join(others), '-o', 'name'], timeout=60)
                need(not output.stdout.strip(), 'additional namespaced resources exist; cleanup quarantined')
        rows = self.get(','.join(kinds))['items']
        allowed = owned_inventory(rows, self.namespace, self.owner, self.session, self.state['roots'], self.expected)
        checked = storage_inventory(rows)
        if exhaustive:
            self.ledger.append('storage_inventory_checked', namespace_uid=self.namespace_uid, point=point,
                               discovered=resources, other_resources_empty=others, pod_spec_sha256=checked)
        self.expected.update(allowed)
        self.checkpoint()
        authorize_deletion(namespace, self.owner, self.session, self.namespace_uid, rows, self.expected)
        return rows

    def create_owned(self, document):
        meta = document['metadata']
        kind, name = document['kind'], meta['name']
        token_bound = kind == 'Pod' and name == self.token_pod
        if token_bound:
            document['spec']['serviceAccountName'] = self.account
        if kind == 'Namespace':
            need(name == self.namespace and self.namespace_uid is None, 'foreign namespace creation')
            need(not namespace_intents(self), 'namespace creation already attempted; do not replay')
            argv = self.kbase
        else:
            need(meta.get('namespace', self.namespace) == self.namespace, 'cross-namespace create')
            self.assert_namespace()
            meta['namespace'] = self.namespace
            argv = self.k
        meta.setdefault('labels', {}).update({'reliops-owner': self.owner, 'reliops-session': self.session})
        key = kind + '/' + name
        native = dict(command_step=self.step + 1, cluster_sha256=create_scope(self),
                      document_sha256=digest(document)) if kind == 'Namespace' else {}
        self.ledger.append('creation_intent', object=key, namespace_uid=self.namespace_uid, **native)
        live = decode(self.command('create-owned', argv + ['create', '-f', '-', '-o', 'json'], input=encode(document)).stdout)
        need(live['kind'] == kind and live['metadata']['name'] == name and live['metadata'].get('uid') and
             all(live['metadata']['labels'][k] == v for k, v in meta['labels'].items()), 'creation receipt differs')
        if kind == 'Namespace':
            need(live.get('apiVersion') == 'v1' and 'namespace' not in live['metadata'], 'invalid Namespace receipt')
            owned_namespace(live, self.owner, self.session)
            self.namespace_uid = self.state['namespace_uid'] = live['metadata']['uid']
        else:
            need(live['metadata']['namespace'] == self.namespace, 'creation receipt belongs to another namespace')
            self.state['roots'][key] = live['metadata']['uid']
        self.checkpoint()
        if kind in ('Deployment', 'Pod'):
            check_admitted_images(document, live)
        if token_bound:
            self.check_token_pod(live)

    def install(self, root):
        self.transition('install', 720)
        paths = checked_pins(self.record, root)
        m12.DevelopmentConfig.model_validate(decode((ROOT / 'configs/m12/development-v1.json').read_bytes()))
        rendered = self.command('render', [str(paths['helm']), 'template', 'reliops-p4', str(paths['chart']),
            '--namespace', self.namespace, '--kube-version', '1.36.5', '-f', str(FIXTURE / 'values.yaml')]).stdout
        original = paths['rendered'].read_bytes()
        ready = self.record['application']['namespace'].encode()
        need(ready + b'.svc.cluster.local' in original and ready not in rendered and
             rendered == original.replace(ready, self.namespace.encode()), 'render differs beyond lane namespace')
        docs = list(filter(None, yaml.safe_load_all(rendered)))
        p4.render.check(docs, self.namespace, ROOT)
        p4.save(self.root / 'rendered.yaml', rendered)
        self.ledger.append('render_verified', sha256=digest(rendered), chart_sha256=self.record['application']['chart_sha256'])
        need(self.control.namespace(self.namespace) is None, 'fixture namespace collision')
        self.create_owned({'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': self.namespace,
            'labels': {'reliops-task': 'p4'}, 'annotations': {'reliops-protocol': 'p4-development-v1'}}})
        for doc in docs:
            self.create_owned(doc)
        pod = yaml.safe_load((FIXTURE / 'probe.yaml').read_text())
        pod['metadata'] = {'name': self.helper, 'namespace': self.namespace, 'labels': {'reliops-role': 'fixture'}}
        pod['spec']['containers'][0]['securityContext']['readOnlyRootFilesystem'] = True
        pod['spec']['volumes'][0]['configMap']['name'] = self.helper
        self.create_owned({'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': dict(pod['metadata']), 'data': {
            'fixture.py': (FIXTURE / 'fixture.py').read_text(), 'phase.py': (ROOT / 'scripts/p4/phase.py').read_text(),
            **{name: (ROOT / 'scripts/m12' / src).read_text() for name, src in [
                ('delayed_phase.py', 'phase.py'), ('terminal_redis.py', 'terminal_redis.py')]}}})
        if self.state['lane'] == 'witness':
            self.create_gateway_account()
        self.create_owned(pod)
        self.command('deployments-ready', self.k + ['wait', '--for=condition=Available', 'deployment', '--all', '--timeout=480s'], timeout=490)
        self.command('probe-ready', self.k + ['wait', '--for=condition=Ready', 'pod/'+self.helper, '--timeout=60s'], timeout=65)
        rows = self.refresh_owned()
        need(len([row for row in rows if row['kind'] == 'Deployment']) == 27, 'incomplete fixture installation')
        verified = verify_workload_images(docs, rows)
        self.ledger.append('workload_images_verified', namespace_uid=self.namespace_uid, pod_uids=verified)


class Cluster:
    def __init__(self, record, root):
        kubeconfig = Path(record['kubeconfig'])
        need(kubeconfig.parent == root and kubeconfig == kubeconfig.resolve() and
             kubeconfig.stat().st_uid == os.getuid() and not kubeconfig.stat().st_mode & 0o077, 'unsafe kubeconfig path')
        raw = yaml.safe_load(kubeconfig.read_bytes())
        cluster, = raw['clusters']
        context, = raw['contexts']
        self.ca = base64.b64decode(cluster['cluster']['certificate-authority-data'], validate=True)
        self.endpoint = cluster['cluster']['server']
        self.context = raw['current-context']
        self.check_config(record, cluster, context, raw)
        self.kbase = ['kubectl', '--kubeconfig', str(kubeconfig), '--context', self.context, '--request-timeout=20s']
        system = self.namespace('kube-system')
        ready = self.namespace(record['application']['namespace'])
        need(system and ready and system['metadata']['uid'] == record['kube_system_uid'] and
             ready['metadata']['uid'] == record['application']['namespace_uid'],
             'live cluster or readiness namespace UID differs')
        configuration = client.Configuration()
        config.load_kube_config(config_file=str(kubeconfig), context=self.context,
                                client_configuration=configuration, persist_config=False)
        configuration.retries = 0
        self.core = client.CoreV1Api(client.ApiClient(configuration))

    def check_config(self, record, cluster, context, raw):
        from installation import AKS_SERVER
        binding = record['api_binding']
        name = binding['context']
        user, = raw['users']
        need(name == self.context == context['name'] == cluster['name'] == user['name'] and
             context['context'] == {'cluster': name, 'user': name} and
             set(cluster['cluster']) == {'server', 'certificate-authority-data'} and
             self.endpoint.lower() in ('https://' + binding['fqdn'], 'https://' + binding['fqdn'] + ':443') and
             binding['ca_sha256'] == digest(self.ca) and user['user'] == {'exec': {
                 'apiVersion': 'client.authentication.k8s.io/v1beta1', 'interactiveMode': 'Never', 'command': 'kubelogin',
                 'args': ['get-token', '--login', 'azurecli', '--server-id', AKS_SERVER, '--tenant-id', record['tenant_id']]}},
             'kubeconfig identity differs from verified installation')

    def namespace(self, name):
        raw = subprocess.run(self.kbase + ['get', 'namespace', name, '--ignore-not-found', '-o', 'json'],
                             check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25).stdout
        return decode(raw) if raw.strip() else None
