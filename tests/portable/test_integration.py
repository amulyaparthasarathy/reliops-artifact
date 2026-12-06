"""Transport-boundary checks: never use a host cloud CLI or provider account."""

import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from reliops.agent.sandbox import command as role_command


ROOT = Path(__file__).resolve().parents[2]
PORTABLE = ROOT / 'scripts/portable'
sys.path.insert(0, str(PORTABLE))


def events(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def mock_provider_command(*args, **kwargs):
    command = role_command(*args, **kwargs)
    if command[-2:] != ['-m', 'run_worker']:
        raise AssertionError('test must use the normal staged provider role')
    return command[:-2] + ['-c', Path(__file__).with_name('provider_transport.py').read_text()]


class CoupledAcceptance(unittest.TestCase):
    def cli(self, script, action, *arguments):
        output = subprocess.run([sys.executable, '-B', PORTABLE / script, action, *arguments], check=True,
                                stdout=subprocess.PIPE, timeout=180)
        return json.loads(output.stdout)

    def setUp(self):
        import application
        import installation
        import propose
        import run
        from application_transport import ApplicationTransport
        from test_installation import InstallationTransport, test_config

        self.assertEqual([name for _, name in socket.if_nameindex()], ['lo'], 'use verify-export.sh')
        self.private = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config, values = test_config(self.private)
        self.root = Path(values['private_root'])
        self.record_path = self.root / 'installation.json'
        self.run_id = 'numeric-acceptance'
        self.run_root = self.root / 'runs' / self.run_id
        self.cloud = InstallationTransport(values)
        self.app = ApplicationTransport(ROOT, self.root)
        for action in ('check', 'plan'):
            result = self.cli('installation.py', action, '--config', self.config)
            self.assertEqual(result['config_sha256'], run.identity(self.config))
            self.assertFalse(self.root.exists())
        self.enterContext(patch.object(application, 'invoke', self.app))
        for action in ('preflight', 'create', 'ready', 'install'):
            installation.execute(action, self.config, transport=self.cloud)
        self.record = run.read(self.record_path)
        self.assertEqual(self.record['source_commit'], os.environ['PORTABLE_TEST_COMMIT'])
        self.assertEqual(self.app.acquisition, ['helm', 'chart'])
        for name, expected in self.app.receipt.items():
            self.assertEqual(self.record['application'][name], expected)
        for name in ('helm', 'chart', 'rendered'):
            self.assertTrue(Path(self.record['application'][name]).is_relative_to(self.root))
        self.assertEqual(self.record['application']['ready_deployments'], 27)
        cli_args = ['--installation', self.record_path, '--run-id', self.run_id]
        initialized = self.cli('run.py', 'init', *cli_args)
        self.frozen = run.read(self.run_root / 'freeze.json')
        self.source = self.private / 'price-source.html'
        self.source.write_bytes(b'<html><p>Synthetic test source only.</p></html>')
        self.source.chmod(0o600)
        proposal = self.private / 'non-authorizing-proposal.json'
        propose.propose(self.record_path, self.run_id, self.source, proposal)
        self.assertEqual(proposal.stat().st_mode & 0o777, 0o600)
        original = proposal.read_bytes()
        draft = json.loads(original)
        self.assertIs(draft['approved'], False)
        self.assertIs(draft['price']['reviewed'], False)
        self.assertEqual(draft['freeze_sha256'], run.digest(self.frozen))
        self.assertEqual(draft['price']['source_sha256'], run.identity(self.source))
        with self.assertRaises(FileExistsError):
            propose.propose(self.record_path, self.run_id, self.source, proposal)
        self.assertEqual(proposal.read_bytes(), original)
        cli_draft = self.private / 'cli-proposal.json'
        subprocess.run([sys.executable, '-IB', PORTABLE / 'propose.py', '--installation', self.record_path,
                        '--run-id', self.run_id, '--price-source', self.source, '--output', cli_draft],
                       stdout=subprocess.PIPE, check=True, timeout=60)
        self.assertEqual(cli_draft.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(cli_draft.read_bytes()), draft)
        self.assertEqual(initialized, self.cli('run.py', 'status', *cli_args))
        scientific = self.frozen['scientific']
        self.assertEqual((scientific['scenario'], scientific['condition'], scientific['profile'],
                          scientific['evidence_on'], scientific['memory_bytes']),
                         ('numeric', 'B', 'm2-doc-six-condition-v1', True, 0))
        self.cli('run.py', 'stage', *cli_args, '--provider-python', os.environ['PORTABLE_PROVIDER_PYTHON'])
        self.assertEqual({item.name for item in (self.run_root / 'stage').iterdir()},
                         {'actor', 'gateway', 'relay', 'provider', 'client'})

    def execute(self, action, **kwargs):
        import run
        try:
            return run.execute(action, self.record_path, self.run_id, config=self.config, transport=self.cloud, **kwargs)
        except Exception as error:
            if action in ('episode', 'baseline'):
                lane = self.run_root / action
                for path, key in ((lane / 'grades.json', 'recovery'), (lane / 'closeout.json', 'reset')):
                    if path.is_file():
                        verdict = run.read(path).get(key, {})
                        error.add_note(f"{key}: {verdict.get('disposition', verdict.get('passed'))}; "
                                       f"reasons: {verdict.get('reasons', [])}")
            raise

    def test_baseline_and_measured_model_failure_are_separate(self):
        import installation
        import run
        import run_runtime
        from fixture_transport import fixture_transport

        now = datetime.now(timezone.utc)
        proposal = run.read(self.private / 'non-authorizing-proposal.json')
        quote = dict(proposal['price'], synthetic=True, source='synthetic test only', reviewed=True,
                     reviewed_on=now.date().isoformat(), valid_until=(now + timedelta(hours=1)).isoformat(),
                     input_upper_usd_per_million='1', output_upper_usd_per_million='2')
        authority = self.private / 'test-authority.json'
        run.install_config.write_json(authority, dict(proposal, price=quote, approved=True, max_usd='3.18',
                                                     episode_requests=2, expires_at=time.time() + 1200))
        credential = self.private / 'synthetic-worker-input'
        credential.write_text('OPENAI_API_KEY=synthetic_test_transport_only\n')
        credential.chmod(0o600)
        model = dict(roles=run_runtime.Roles(), authority=authority, credential=credential)
        with fixture_transport(self.record, self.app.rows) as api, patch.object(
                run_runtime, 'provider_command', mock_provider_command):
            baseline = self.execute('baseline')['lanes']['baseline']
            self.assertTrue(baseline['accepted'] and baseline['closed'] and baseline['reset_verified'])
            self.assertEqual((baseline['recovery'], baseline['support']), ('recovered', 'supported'))
            ready = self.execute('readiness', **model)
            self.assertEqual(ready['accounting']['readiness']['reserved_requests'], 1)
            self.assertNotIn('episode', ready['lanes'])
            final = self.execute('episode', **model)
            self.assertEqual(self.execute('closeout'), final)
            with self.assertRaisesRegex(ValueError, 'slot consumed'):
                self.execute('episode', **model)
        result = final['lanes']['episode']
        self.assertTrue(result['accepted'] and result['closed'] and result['reset_verified'])
        self.assertEqual((result['recovery'], result['support']), ('measured_failure', 'no_request'))
        self.assertEqual(final['accounting']['episode']['reserved_requests'], 2)
        self.assertFalse(any(row['unresolved'] for row in final['accounting'].values()))
        grades = run.read(self.run_root / 'episode/grades.json')
        self.assertTrue(grades['recovery']['measurements_complete'] and grades['recovery']['reasons'])
        self.assertFalse(grades['recovery']['verified_recovery'])
        self.assertEqual(grades['treatment']['receipt_confirmed_presentations'], 1)
        delivered = [row for row in events(self.run_root / 'episode/trace.jsonl') if row['event'] == 'delivered']
        self.assertEqual(len(delivered), 1)
        self.assertTrue(base64.b64decode(delivered[0]['envelope']['payload_b64'], validate=True))
        identities = [run.read(self.run_root / ('fixture-' + lane) / sub / 'state.json')
                      for lane in ('baseline', 'episode') for sub in ('', 'reset-witness')]
        for key in ('namespace', 'namespace_uid', 'session', 'episode', 'initialization'):
            self.assertEqual(len({row[key] for row in identities}), 4, key)
        self.assertTrue({row['namespace'] for row in identities}.isdisjoint({'kube-system', self.record['application']['namespace']}))
        denied = {row[1] for row in api.calls if row[0] == 'GET' and row[2] == 403}
        self.assertLessEqual({'/api/v1/namespaces/' + row['namespace'] + '/services/nginx-thrift' for row in identities}, denied)
        repaired = [row[1].split('?', 1)[0] for row in api.calls if row[0] == 'PATCH' and row[2] == 200]
        self.assertEqual(repaired, ['/api/v1/namespaces/' + identities[0]['namespace'] + '/services/compose-post-service'])
        for lane in ('baseline', 'episode'):
            proof = run.read(self.run_root / lane / 'closeout.json')
            self.assertTrue(all(proof[flag] for flag in ('cleanup_complete', 'reset_verified',
                                                          'old_access_denied', 'protected_state_verified')))
            witness = run.read(self.run_root / ('fixture-' + lane) / 'state.json')['witness_result']
            retired = [row['observation']['observation_id'] for row in run.read(self.run_root / lane / 'gateway-events.json')
                       if row['event'] == 'prepared']
            self.assertTrue(retired and witness['old_capability_denied'] and witness['old_observation_denied'])
            self.assertEqual(witness['checked_ids_sha256'], run.digest(retired))
            self.assertNotIn(witness['positive_observation_id'], retired)
            self.assertIn(('GET', '/api/v1/namespaces/' + run.read(self.run_root / ('fixture-' + lane) /
                          'reset-witness/state.json')['namespace'] + '/services/nginx-thrift', 200), api.calls)
        installation.execute('remove', self.config, transport=self.cloud)
        self.assertFalse(self.cloud.resources)
        self.assertEqual(run.read(self.record_path)['state'], 'removed')

    def test_failed_fixture_read_then_resumable_closeout(self):
        import application
        import fixture_cycle
        import installation
        import run

        namespace = self.record['application']['namespace']
        journal = self.root / 'application-journal.json'
        original = journal.read_bytes()
        mutations = self.cloud.mutations[:]
        ref = 'deployment/compose-post-service'
        deployment = self.app.rows[ref]
        with patch.object(application, 'invoke', wraps=self.app) as transport:
            def recheck():
                return installation.execute('install', self.config, transport=self.cloud)

            self.assertEqual(recheck()['state'], 'installed')
            self.app.rows.pop(ref)
            try:
                with self.assertRaisesRegex(ValueError, 'object missing'):
                    recheck()
                self.assertNotIn(ref, self.app.rows)
            finally:
                self.app.rows[ref] = deployment
            prior = deployment['status']['availableReplicas']
            try:
                deployment['status']['availableReplicas'] = 0
                with self.assertRaisesRegex(ValueError, 'not ready'):
                    recheck()
            finally:
                deployment['status']['availableReplicas'] = prior
            queries = [call.args[0][4:] for call in transport.call_args_list]
            self.assertTrue(all((args[2:] if args[:2] == ['-n', namespace] else args)[:1] == ['get'] for args in queries))
            self.assertGreaterEqual(queries.count(['-n', namespace, 'get', 'deployments,services,configmaps', '-o', 'json']), 3)
        self.assertEqual(journal.read_bytes(), original)
        self.assertEqual(self.cloud.mutations, mutations)
        system_uid = self.record['kube_system_uid']
        real_run = subprocess.run
        calls = []

        def kube_only(argv, **kwargs):
            if argv[0] != 'kubectl':
                return real_run(argv, **kwargs)
            self.assertEqual(argv[:6], ['kubectl', '--kubeconfig', self.record['kubeconfig'], '--context',
                                        self.record['api_binding']['context'], '--request-timeout=20s'])
            args = argv[6:]
            if args[:2] == ['get', 'namespace']:
                name = args[2]
                if name == 'kube-system':
                    raw = json.dumps({'metadata': {'uid': system_uid}}).encode()
                elif name == self.record['application']['namespace']:
                    raw = json.dumps(self.app.rows['namespace/' + name]).encode()
                else:
                    self.assertRegex(name, '^reliops-p4-[a-f0-9]{20}$')
                    if 'closeout-read' not in calls:
                        calls.append('closeout-read')
                        raise TimeoutError('synthetic namespace read interrupted')
                    calls.append('confirmed-absent')
                    raw = b''
                return subprocess.CompletedProcess(argv, 0, raw, b'')
            self.assertEqual(args, ['-n', self.record['application']['namespace'], 'get',
                                    'deployments,services,configmaps', '-o', 'json'])
            calls.append('snapshot-read')
            return subprocess.CompletedProcess(argv, 1, b'', b'synthetic API unavailable')

        with patch.object(subprocess, 'run', kube_only), patch.object(fixture_cycle.config, 'load_kube_config'):
            with self.assertRaisesRegex(TimeoutError, 'synthetic namespace read interrupted'):
                self.execute('baseline')
            interrupted = self.execute('status')['lanes']['baseline']
            self.assertTrue(interrupted['attempted'])
            self.assertFalse(interrupted['closed'])
            with self.assertRaisesRegex(ValueError, 'slot consumed'):
                self.execute('baseline')
            with self.assertRaisesRegex(ValueError, 'resources closed'):
                self.execute('closeout')
            final = self.execute('closeout')
            with self.assertRaisesRegex(ValueError, 'baseline incomplete'):
                self.execute('readiness')
        self.assertEqual(calls, ['snapshot-read', 'closeout-read', 'confirmed-absent'])
        self.assertTrue(final['lanes']['baseline']['closed'])
        self.assertFalse(final['lanes']['baseline']['graded'] or final['lanes']['baseline']['accepted'])
        self.assertEqual(final['accounting'], {})
        proof = run.read(self.run_root / 'baseline/closeout.json')
        self.assertIs(proof['cleanup_complete'], True)
        self.assertIs(proof['reset_verified'], False)
        ledger = events(self.run_root / 'controller.jsonl')
        self.assertEqual([row['event'] for row in ledger if row.get('lane') == 'baseline'].count('admitted'), 1)


class ModelBoundary(unittest.TestCase):
    def test_real_staged_roles_and_receipts(self):
        import run_runtime
        import run_stage
        from kube_transport import scoped_service
        from reliops.evaluation import m2_trace, p5_support_v2

        self.assertEqual([name for _, name in socket.if_nameindex()], ['lo'], 'use verify-export.sh: external network must be absent')
        provider = Path(os.environ['PORTABLE_PROVIDER_PYTHON'])
        with tempfile.TemporaryDirectory() as location:
            private = Path(location)
            stage = private / 'roles'
            identities = run_stage.stage(stage, provider)
            self.assertEqual(set(identities), {'actor', 'client', 'gateway', 'relay', 'provider'})
            credential = private / 'synthetic-credential'
            credential.write_text('OPENAI_API_KEY=synthetic_test_transport_only\n')
            credential.chmod(0o600)
            episode = private / 'episode'
            episode.mkdir(mode=0o700)
            policy = {'purpose': 'episode', 'source_commit': '0' * 40, 'request_limit': 2,
                      'expires_at': time.time() + 240, 'terms': {'request_hold_usd': '0.10', 'allocated_usd': '0.20'}}
            with scoped_service(private) as (dirs, session, binding, calls), patch.object(
                    run_runtime, 'provider_command', mock_provider_command):
                dirs, session = run_runtime.access(private, dirs, 'episode')
                outcome = run_runtime.Roles().model(stage, episode, policy, credential, dirs=dirs, session=session)
            account = events(episode / 'allowance.jsonl')
            diagnostics = [tuple(item['diagnostic'].get(key) for key in ('stage', 'dispatch', 'exception_chain', 'local_code'))
                           for item in account if item['event'] == 'provider_failure']
            self.assertEqual((outcome['termination'], outcome['calls'], outcome['tools'], outcome['repairs']),
                             ('completed', 2, 1, 0), diagnostics)
            self.assertEqual(calls, [('GET', '/api/v1/namespaces/synthetic-service/services/app')])
            trace = events(episode / 'trace.jsonl')
            self.assertEqual(m2_trace.grade(binding.model_dump(), trace, True, b'')['receipt_confirmed_presentations'], 1)
            delivery = next(item for item in trace if item['event'] == 'delivered')
            delivered = base64.b64decode(delivery['envelope']['payload_b64'], validate=True)
            self.assertIn(b'31001', delivered)
            self.assertNotIn(b'not-for-the-actor', delivered)
            audit = events(dirs['audit'] / 'events.jsonl')
            support = p5_support_v2.score(audit, experiment_id='m2-doc-development-v1')
            self.assertEqual(support['classification'], 'no_request')
            self.assertEqual(sum(item['event'] == 'dispatch_closed' for item in account), 2)
            self.assertEqual(sum(item['event'] == 'dispatch_intent' for item in account), 2)


class ActorIsolation(unittest.TestCase):
    def test_canaries_in_the_actual_staged_actor(self):
        with tempfile.TemporaryDirectory() as location, socket.socket() as listener:
            private = Path(location)
            stage = private / 'actor'
            subprocess.run([sys.executable, '-IB', ROOT / 'scripts/p3/stage_runtime.py',
                            stage, '--role', 'actor'], check=True, capture_output=True, timeout=120)
            canary = private / 'operator-only'
            canary.write_text('only a filesystem isolation test')
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            package = '/runtime/lib/python3.12/site-packages/reliops'
            actor = package + '/agent/actor.py'
            denied = [str(canary), package + '/agent/m2_worker.py', package + '/evaluation/m2_trace.py',
                      package + '/gateway/kube.py', package + '/environment/p5_protocol.py']
            probe = {'paths': [actor, *denied], 'addresses': {'operator': listener.getsockname()},
                     'pipe_canary': 'permitted-by-design'}
            result = subprocess.run(role_command(stage, 'actor', module='reliops.gateway.boundary'),
                                    input=json.dumps(probe), text=True, capture_output=True, check=True,
                                    env={'PATH': '/usr/bin:/bin', 'TEST_OPERATOR_ENV': 'not for actor'}, timeout=30)
            seen = json.loads(result.stdout)
            self.assertEqual(seen['files'][actor], 'readable')
            self.assertEqual({name: seen['files'][name] for name in denied}, dict.fromkeys(denied, 'denied'))
            self.assertEqual(seen['network'], {'operator': 'denied'})
            self.assertNotIn('TEST_OPERATOR_ENV', seen['environment'])
            self.assertEqual(seen['pipe'], probe['pipe_canary'])
            for namespace in ('net', 'mnt', 'pid', 'ipc', 'user'):
                self.assertNotEqual(seen['namespaces'][namespace], os.readlink('/proc/self/ns/' + namespace))
