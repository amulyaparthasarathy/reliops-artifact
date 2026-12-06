"""Native receipts, namespace creation uncertainty and admitted fixture image checks."""

import copy
import fcntl
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'scripts/portable'), str(ROOT / 'src')]

from application import persist
from fixture_adapter import Fixture, destroy
from fixture_cycle import verify_workload_images
from fixture_gateway import bound_token
from fixture_scope import KINDS
from fixture_transport_cluster import ClusterAPI
from reliops.agent.accounting import Ledger
from reliops.gateway.contract import decode, encode
from run import close_lane


def namespace_doc(name):
    return {'apiVersion':'v1','kind':'Namespace','metadata':{'name':name,'labels':{'reliops-task':'p4'},
            'annotations':{'reliops-protocol':'p4-development-v1'}}}


@contextmanager
def installation():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = root / 'runs' / 'isolated'
        run.mkdir(mode=0o700, parents=True)
        record = dict(state='installed', owner_nonce='test-owner', source_commit='test-revision', cluster_id='test-arm-id',
                      kube_system_uid='test-kube-system', api_binding={'context':'test-context'}, cleanup_seconds=60)
        persist(root / 'installation.json', record)
        authority = SimpleNamespace(kbase=['kubectl', '--context', 'test-context'], namespace=Mock(return_value=None),
                                    core=SimpleNamespace(api_client=Mock(), delete_namespace=Mock()))
        with (root / '.installation.lock').open('xb') as lock, patch('fixture_adapter.Cluster', return_value=authority):
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield Fixture(record, run, 'baseline'), authority


class BoundTokens(unittest.TestCase):
    def test_main_and_witness_require_live_account_uid_and_no_projection(self):
        with installation() as (fixture, authority):
            record = dict(fixture.installation, kubeconfig='synthetic-path')
            api = ClusterAPI(record, {}, fixture.run_dir)
            authority.kbase = ['kubectl', '--kubeconfig', 'synthetic-path', '--context', 'test-context', '--request-timeout=20s']
            authority.namespace.side_effect = lambda name: api.rows.get((None, 'Namespace', name))
            for witness, name in ((False, 'p4-tcp'), (True, 'p4-fixture')):
                with self.subTest(witness=witness), fixture.cycle(fresh=True, cleanup=True, witness=witness) as cycle, \
                        patch('subprocess.run', side_effect=api.kubectl) as run:
                    cycle.create_owned(namespace_doc(cycle.namespace))
                    cycle.create_gateway_account()
                    document = yaml.safe_load((ROOT / 'infra/socialnetwork/probe.yaml').read_bytes())
                    document['metadata'] = {'name': name, 'namespace': cycle.namespace}
                    cycle.create_owned(document)
                    pod = api.rows[cycle.namespace, 'Pod', name]
                    uid = cycle.state['roots']['Pod/' + name]
                    token = bound_token(cycle)
                    self.assertEqual(api.tokens[token.decode()][:5], (cycle.namespace, cycle.account,
                                     cycle.state['roots']['ServiceAccount/' + cycle.account], name, uid))
                    request = run.call_args.args[0]
                    for change in ({'serviceAccountName':'default'}, {'automountServiceAccountToken':True},
                                   {'volumes':[{'name':'credential','projected':{'sources':[{'serviceAccountToken':
                                       {'path':'token'}}]}}]}):
                        with patch.dict(pod['spec'], change), self.assertRaises(ValueError):
                            bound_token(cycle)
                    with patch.dict(pod['metadata'], uid='replacement'), self.assertRaises(ValueError):
                        bound_token(cycle)
                    with patch.dict(pod['spec'], serviceAccountName='default'), self.assertRaises(subprocess.CalledProcessError):
                        api.kubectl(request, check=True)
                    self.assertEqual(sum(call.args[0] == request for call in run.call_args_list), 1)


class NativeReceipts(unittest.TestCase):
    def test_inventory_get_preserves_success_failure_and_timeout(self):
        inventory = ','.join((*KINDS, 'ciliumendpoints.cilium.io'))
        with installation() as (fixture, _), fixture.cycle(fresh=True, cleanup=True) as cycle:
            cycle.step = 116
            labels = []
            for step, resource, status in [(117, inventory, 0), (118, inventory, 1),
                                           (119, inventory.replace(',', '-', 1), None)]:
                argv = cycle.k + ['get', resource, '-o', 'json']
                stdout = b'{"items": []}\n' if status == 0 else b'partial output'
                stderr = b'diagnostic\n'
                with patch('subprocess.run') as run:
                    if status is None:
                        run.side_effect = subprocess.TimeoutExpired(argv, 1, output=stdout, stderr=stderr)
                        with self.assertRaises(subprocess.TimeoutExpired):
                            cycle.get(resource)
                    else:
                        run.return_value = subprocess.CompletedProcess(argv, status, stdout, stderr)
                        if status:
                            with self.assertRaisesRegex(RuntimeError, 'command failed'):
                                cycle.get(resource)
                        else:
                            self.assertEqual(cycle.get(resource), {'items': []})
                    self.assertEqual(run.call_args.args, (argv,))
                command, = cycle.root.glob(f'{step}-*.command.json')
                stem = command.name.removesuffix('.command.json')
                labels.append(stem.split('-', 1)[1])
                self.assertEqual(decode(command.read_bytes()), argv)
                def read(suffix):
                    return (cycle.root / (stem + '.' + suffix)).read_bytes()
                self.assertEqual((read('stdout'), read('stderr')), (stdout, stderr))
                result = decode(read('result.json'))
                if status is None:
                    self.assertEqual(result, {'timeout': True})
                else:
                    self.assertEqual(result['returncode'], status)
                self.assertGreater(decode(read('start.json'))['timeout'], 0)
                self.assertLessEqual(decode(read('native-start.json'))['monotonic'],
                                     decode(read('native-end.json'))['monotonic'])
            self.assertEqual(labels[0], labels[1])
            self.assertNotEqual(labels[0], labels[2])

    def test_last_fitting_label_is_unchanged_at_step_rollover(self):
        with installation() as (fixture, _), fixture.cycle(fresh=True, cleanup=True) as cycle:
            limit = os.pathconf(cycle.root, 'PC_NAME_MAX')
            label = 'a' * (limit - len(b'999-.native-start.json') - 2) + 'é'
            argv = ['test-command']
            cycle.step = 998
            with patch('subprocess.run', return_value=subprocess.CompletedProcess(argv, 0, b'', b'')):
                cycle.command(label, argv, input=b'first')
                cycle.command(label, argv, input=b'second')
            self.assertEqual((cycle.root / f'999-{label}.stdin').read_bytes(), b'first')
            shortened, = cycle.root.glob('1000-*.stdin')
            self.assertNotEqual(shortened.name, f'1000-{label}.stdin')
            self.assertEqual(shortened.read_bytes(), b'second')


class NamespaceCreation(unittest.TestCase):
    def test_lost_create_reply_never_closes_prior_or_witness_even_after_absent_get(self):
        for witness in (False, True):
            with self.subTest(witness=witness), installation() as (fixture, authority):
                if witness:
                    with fixture.cycle(fresh=True, cleanup=True) as prior:
                        self.assertTrue(destroy(prior)['namespace_absent'])
                with fixture.cycle(fresh=True, cleanup=True, witness=witness) as cycle:
                    directory, name = cycle.root, cycle.namespace
                    with patch('subprocess.run', side_effect=subprocess.TimeoutExpired('synthetic-create', 1)) as post:
                        with self.assertRaises(subprocess.TimeoutExpired):
                            cycle.create_owned(namespace_doc(name))
                        self.assertEqual(post.call_count, 1)
                with closing(Ledger(fixture.run_dir / 'controller.jsonl')) as controller:
                    for visible in (None, {'metadata':{'name':name, 'uid':'late-but-not-receipted'}}):
                        authority.namespace.side_effect = lambda lookup: visible if lookup == name else None
                        with self.assertRaisesRegex(ValueError, 'namespace create pending'):
                            close_lane(Fixture, fixture.installation, fixture.run_dir, 'baseline', controller)
                        self.assertNotIn('closed', [event['event'] for event in controller.events])
                        self.assertFalse((fixture.run_dir / 'baseline/closeout.json').exists())
                        self.assertNotIn('closeout', decode((fixture.root / 'state.json').read_bytes()))
                        self.assertIsNone(decode((directory / 'state.json').read_bytes())['namespace_uid'])
                with fixture.cycle(cleanup=True, witness=witness) as cycle, patch('subprocess.run') as replay:
                    with self.assertRaisesRegex(ValueError, 'do not replay'):
                        cycle.create_owned(namespace_doc(name))
                    replay.assert_not_called()
                authority.core.delete_namespace.assert_not_called()

    def test_recovery_requires_successful_scoped_native_receipt_not_live_name(self):
        with installation() as (fixture, authority):
            def response(argv, *, input, **kwargs):
                live = decode(input)
                live['metadata']['uid'] = 'original-uid'
                return subprocess.CompletedProcess(argv, 0, encode(live), b'')
            with fixture.cycle(fresh=True, cleanup=True) as cycle, patch('subprocess.run', side_effect=response), \
                    patch.object(cycle, 'checkpoint', side_effect=OSError('interrupted before UID checkpoint')):
                name = cycle.namespace
                with self.assertRaisesRegex(OSError, 'interrupted'):
                    cycle.create_owned(namespace_doc(name))
            authority.namespace.return_value = {'metadata':{'name':name, 'uid':'replacement-uid'}}
            prefix = fixture.root / '001-create-owned'
            def altered_owner(receipt):
                receipt['metadata']['labels']['reliops-owner'] = 'different-owner'
                return receipt
            for suffix, replace in [('stdout', altered_owner), ('stdout', lambda live: live | {'kind':'Pod'}),
                                    ('result.json', lambda result: result | {'returncode':1}),
                                    ('command.json', lambda argv: argv + ['--context', 'other'])]:
                with self.subTest(suffix=suffix):
                    path = Path(str(prefix) + '.' + suffix)
                    original = path.read_bytes()
                    try:
                        path.write_bytes(encode(replace(decode(original))))
                        with fixture.cycle(cleanup=True) as cycle, self.assertRaisesRegex(ValueError, 'create pending'):
                            destroy(cycle)
                    finally:
                        path.write_bytes(original)
                    self.assertIsNone(decode((fixture.root / 'state.json').read_bytes())['namespace_uid'])
            with fixture.cycle(cleanup=True) as cycle, self.assertRaisesRegex(ValueError, 'durable create UID'):
                destroy(cycle)
            self.assertEqual(decode((fixture.root / 'state.json').read_bytes())['namespace_uid'], 'original-uid')
            authority.core.delete_namespace.assert_not_called()


class AdmittedImages(unittest.TestCase):
    def test_rejected_pod_image_preserves_created_uid_for_cleanup(self):
        manifest = yaml.safe_load((ROOT / 'infra/socialnetwork/probe.yaml').read_bytes())
        with installation() as (fixture, _), fixture.cycle(fresh=True, cleanup=True) as cycle:
            manifest['metadata']['namespace'] = cycle.namespace
            def response(argv, *, input, **kwargs):
                live = decode(input)
                live['metadata']['uid'] = 'probe-uid'
                live['spec']['containers'][0]['image'] = 'synthetic:altered'
                return subprocess.CompletedProcess(argv, 0, encode(live), b'')
            with patch.object(cycle, 'assert_namespace'), patch('subprocess.run', side_effect=response), \
                    self.assertRaisesRegex(ValueError, 'admitted container'):
                cycle.create_owned(manifest)
            self.assertEqual(decode((cycle.root / 'state.json').read_bytes())['roots'],
                             {'Pod/' + manifest['metadata']['name']:'probe-uid'})

    def test_populated_workload_pods_and_replicasets_must_match_pinned_template(self):
        spec = yaml.safe_load((ROOT / 'infra/socialnetwork/probe.yaml').read_bytes())['spec']
        deployment = {'kind':'Deployment','metadata':{'name':'work','uid':'deployment-uid'},'spec':{'template':{'spec':spec}}}
        def child(kind, name, parent, body):
            return {'kind':kind, 'metadata':{'name':name,'uid':name + '-uid','ownerReferences':[
                {'controller':True,'kind':parent['kind'],**{key:parent['metadata'][key] for key in ('name','uid')}}]},
                    'spec':copy.deepcopy(body)}
        replica = child('ReplicaSet', 'replica', deployment, deployment['spec'])
        pod = child('Pod', 'pod', replica, spec)
        rows = [pod, replica, copy.deepcopy(deployment)]
        self.assertEqual(verify_workload_images([deployment], rows), ['pod-uid'])
        for index in range(3):
            for group in ('containers', 'initContainers', 'ephemeralContainers'):
                with self.subTest(index=index, group=group):
                    altered = copy.deepcopy(rows)
                    workload = altered[index]['spec'] if index == 0 else altered[index]['spec']['template']['spec']
                    workload.setdefault(group, []).append(dict(workload['containers'][0], name='unexpected'))
                    with self.assertRaisesRegex(ValueError, 'admitted container'):
                        verify_workload_images([deployment], altered)
        with self.assertRaisesRegex(ValueError, 'missing a workload Pod'):
            verify_workload_images([deployment], rows[1:])
