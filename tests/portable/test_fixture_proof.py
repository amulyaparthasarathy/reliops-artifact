"""Private fixture checks without Azure, provider, or host Kubernetes access."""

import copy
import fcntl
from contextlib import closing, ExitStack
import importlib.util
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'scripts/portable'), str(ROOT / 'src')]

from application import OWNER, SPEC, admitted_spec, persist
from fixture_adapter import destroy
from fixture_gateway import ACTOR_REQUEST_LIMIT, cross_gateway, reset_binding, retired_journal
from fixture_proof import checked_isolation, shared_snapshot, storage_inventory, storage_verified, successor_content
from fixture_scope import KINDS, held_installation, owned_inventory
from reliops.environment import delayed_write
from reliops.evaluation.p4_recovery import api_post
from reliops.gateway.contract import digest, encode
from reliops.gateway.engine import Denied, Engine
from reliops.gateway.journal import Journal


def historical_support():
    spec = importlib.util.spec_from_file_location('portable_fixture_support', ROOT / 'tests/p4/support.py')
    support = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(support)
    return support


class Authority(unittest.TestCase):
    def test_only_current_process_exclusive_installation_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lane = root / 'runs/alpha'
            lane.mkdir(parents=True, mode=0o700)
            record = {'state': 'installed'}
            persist(root / 'installation.json', record)
            with (root / '.installation.lock').open('xb') as lock:
                with self.assertRaisesRegex(ValueError, 'verified_installation'):
                    held_installation(record, lane)
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertEqual(held_installation(record, lane), root)
                with self.assertRaisesRegex(ValueError, 'stale'):
                    held_installation(record | {'owner': 'foreign'}, lane)

    def test_namespace_name_without_uid_never_authorizes_delete(self):
        existing = {'metadata': {'name': 'collision', 'uid': 'foreign'}}
        cycle = SimpleNamespace(control=SimpleNamespace(namespace=lambda name: existing), namespace='collision',
                                state={}, namespace_uid=None, ledger=SimpleNamespace(events=[]))
        with self.assertRaisesRegex(ValueError, 'do not adopt'):
            destroy(cycle)

    def test_detached_or_replaced_descendant_is_quarantined(self):
        ns = 'synthetic'; labels = {'reliops-owner': 'owner', 'reliops-session': 'session'}
        root = {'kind':'Deployment','metadata':{'name':'app','namespace':ns,'uid':'owned','labels':labels}}
        child = {'kind':'ReplicaSet','metadata':{'name':'child','namespace':ns,'uid':'child-uid',
                 'ownerReferences':[{'kind':'Deployment','name':'app','uid':'owned','controller':True}]}}
        args = (ns, 'owner', 'session', {'Deployment/app':'owned'}, {'ReplicaSet/child':'child-uid'})
        self.assertEqual(owned_inventory([child, root], *args)['ReplicaSet/child'], 'child-uid')
        for key in ('uid', 'ownerReferences', 'namespace'):
            bad = copy.deepcopy(child)
            bad['metadata'][key] = [] if key == 'ownerReferences' else 'foreign'
            with self.subTest(key=key), self.assertRaises(ValueError):
                owned_inventory([root, bad], *args)

    def test_storage_and_phase_coverage_are_both_required(self):
        spec = {'containers':[{'name':'app'}], 'automountServiceAccountToken':False, 'volumes':[]}
        for kind in ('Pod', 'Deployment', 'ReplicaSet'):
            for volumes in ([{'name':'data','persistentVolumeClaim':{'claimName':'old'}}],
                            [{'name':'data','hostPath':{'path':'/nonexistent'}}]):
                pod = spec | {'volumes':volumes}
                with self.subTest(kind=kind), self.assertRaises(ValueError):
                    storage_inventory([{'kind':kind,'spec':pod if kind=='Pod' else {'template':{'spec':pod}}}])
        hashes = storage_inventory([{'kind':'Pod','metadata':{'uid':'owned'},'spec':spec}])
        events = [{'event':'storage_inventory_checked','data':{'point':point,'namespace_uid':'uid',
                   'discovered':list(KINDS)+['persistentvolumeclaims'],'other_resources_empty':['persistentvolumeclaims'],
                   'pod_spec_sha256':hashes}} for point in ('before_fault','before_retirement','before_delete')]
        self.assertTrue(storage_verified(events, 'uid'))
        self.assertFalse(storage_verified(events[:-1]+events[:1], 'uid'))
        self.assertFalse(storage_verified(events, 'other'))
        events[-1]['data']['other_resources_empty'] = []
        self.assertFalse(storage_verified(events, 'uid'))

    def test_optional_cilium_endpoint_requires_actual_owned_pod_not_name_only(self):
        pod = {'kind':'Pod','metadata':{'namespace':'lane','name':'helper','uid':'pod-uid',
                                        'labels':{'reliops-owner':'owner','reliops-session':'session'}}}
        cep = {'kind':'CiliumEndpoint','apiVersion':'cilium.io/v2','metadata':{'namespace':'lane','name':'helper','uid':'cep-uid',
               'ownerReferences':[{'apiVersion':'v1','kind':'Pod','name':'helper','uid':'pod-uid'}]}}
        inputs = ('lane','owner','session',{'Pod/helper':'pod-uid'}, {})
        self.assertEqual(owned_inventory([cep,pod], *inputs)['CiliumEndpoint/helper'], 'cep-uid')
        cep['metadata']['ownerReferences'][0]['uid']='foreign'
        with self.assertRaisesRegex(ValueError, 'quarantine'):
            owned_inventory([cep,pod], *inputs)

    def test_readiness_spec_and_live_identity_must_match_install_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            def row(kind, name):
                return {'kind':kind, 'metadata':{'uid':name+'-uid','name':name,'labels':{OWNER:'owner'},
                    'annotations':{SPEC:'original'}, **({} if kind=='Namespace' else {'namespace':'ready'})},
                    'spec':{'replicas':1}}
            namespace = row('Namespace','ready')
            rows = [row('Deployment', 'deploy-' + str(index)) for index in range(81)]
            system = row('Namespace','kube-system')
            members = {item['kind'].lower()+'/'+item['metadata']['name']:item for item in [namespace,*rows]}
            journal = {'owner':'owner','pending':None,'phase':'ready','uids':{key:item['metadata']['uid'] for key,item in members.items()},
                       'specs':{key:admitted_spec(item) for key,item in members.items()}}
            persist(Path(tmp)/'application-journal.json', journal)
            fixture = SimpleNamespace(record={'private_root':tmp,'cluster_id':'test','kube_system_uid':'kube-system-uid',
                'api_binding':{'fqdn':'test.invalid'},'application':{'namespace':'ready','namespace_uid':'ready-uid'}},
                control=SimpleNamespace(namespace={'ready':namespace,'kube-system':system}.get), kbase=[],
                command=lambda *args: SimpleNamespace(stdout=encode({'items':rows})))
            captured = shared_snapshot(fixture)
            rows[0]['status'] = {'changingCounter':3}
            self.assertEqual(shared_snapshot(fixture), captured)
            rows[0]['spec']['replicas'] = 2
            with self.assertRaisesRegex(ValueError, 'configuration'):
                shared_snapshot(fixture)
            system['metadata']['uid'] = 'replacement'
            with self.assertRaisesRegex(ValueError, 'identity'):
                shared_snapshot(fixture)


class Retirement(unittest.TestCase):
    def test_successor_content_not_just_new_intents(self):
        support = historical_support()
        trace = support.Trace(); self.addCleanup(trace.close)
        report, prior = support.recovery_fixture(trace); self.addCleanup(prior.close)
        for key in ('seed_snapshot','protected_snapshot'):
            snap = report[key]
            snap.update(version=delayed_write.VERSION,capture_started=1,capture_finished=2,
                        native_counts={name:{'before':size,'after':size} for name,size in snap['counts'].items()})
        http = copy.deepcopy(report['final_http'])
        users = delayed_write.USERS
        http['timelines'] = {name:[api_post(row) for row in report['protected_snapshot']['posts']
                                  if row['creator']['username'] == name] for name in users}
        http['home_timelines'] = {name:copy.deepcopy(http['timelines'][users[(index-1)%3]]) for index,name in enumerate(users)}
        http['read_outcomes'] = {kind+':'+name:'complete' for name in users for kind in ('login','follower','followee','timeline','home')}
        successor = SimpleNamespace(episode=trace.binding.episode_id, namespace=trace.binding.namespace,
            initialization=trace.binding.initialization_id, report=report, responses={'healthy_preflight':{'http':http}})
        self.assertFalse(successor_content(prior.events, successor)['prior_tokens_absent'])
        unrelated = copy.deepcopy(prior.events)
        for event in unrelated:
            if event['event']=='app_intent':
                event['data']['operation']['token'] = 'other_' + event['data']['operation']['token']
        self.assertTrue(successor_content(unrelated, successor)['prior_tokens_absent'])
        http['home_timelines'][users[0]].clear()
        with self.assertRaisesRegex(ValueError, 'fanout'):
            successor_content(unrelated, successor)

    def test_old_journal_proves_revocation_only(self):
        support = historical_support()
        trace = support.Trace(); self.addCleanup(trace.tmp.cleanup)
        root = Path(trace.tmp.name)
        trace.journal.close()
        with self.assertRaisesRegex(ValueError, 'durably revoke'):
            retired_journal(trace.binding, {'capability':support.CAP}, root)
        with closing(Journal(root, trace.binding)) as journal:
            Engine(trace.binding, trace.api, journal).revoke()
        original = (root/'events.jsonl').read_bytes()
        result = retired_journal(trace.binding, {'capability':support.CAP}, root)
        self.assertTrue(result['old_journal_revoked'])
        self.assertNotIn('old_capability_denied', result)
        self.assertNotIn('old_observation_denied', result)
        self.assertEqual(original,(root/'events.jsonl').read_bytes())
        with self.assertRaisesRegex(ValueError,'binding differs'):
            retired_journal(trace.binding, {'capability':'x'*48}, root)

    def test_successor_controls_distinguish_old_capability_history_and_request_limit(self):
        support = historical_support()
        prior = support.Trace(); self.addCleanup(prior.tmp.cleanup)
        service = next(key for key,row in prior.binding.resources.items() if row.kind == 'Service')
        for index in range(ACTOR_REQUEST_LIMIT):
            prior.request('inspect_service', {'target':service}, rid='old_' + str(index))
        prior.engine.revoke(); prior.journal.close()
        old_ids = retired_journal(prior.binding, {'capability':support.CAP}, Path(prior.tmp.name))['retired_observation_ids']
        self.assertEqual(len(old_ids), 32)
        cap = 'synthetic-successor-capability-1234567890'
        profile = prior.binding.model_copy(update={'namespace':'successor','episode_id':'successor_episode',
            'experiment_id':'p5-development-v2','observation_contract':'p5-common-v1','request_limit':ACTOR_REQUEST_LIMIT,
            'capability_sha256':digest(cap.encode()),'resources':{service:prior.binding.resources[service].model_copy(update={'name':'nginx-thrift'})}})
        binding = reset_binding(profile, profile.expires_at)
        self.assertEqual(profile.request_limit, 32)
        with self.assertRaisesRegex(ValueError, 'evaluated actor'):
            reset_binding(profile.model_copy(update={'actor':'model_actor'}), profile.expires_at)
        for case in ('old', 'guessed', 'request_limit', 'available'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp, closing(Journal(tmp,binding)) as journal:
                engine = Engine(binding, support.API(), journal)
                engine.api.service['metadata']['name'] = 'nginx-thrift'
                self.assertEqual(engine.request_limit, 48)
                def call(value):
                    if value['kind'] == 'receipt':
                        self.assertTrue(engine.receipt(value)); return None
                    envelope = engine.handle(value)
                    return engine.offer(envelope) if envelope.get('kind') == 'observation' else envelope
                if case == 'request_limit':
                    engine.request_limit = 2
                    with self.assertRaisesRegex(Denied, 'request cap'):
                        cross_gateway(call, binding, cap, support.CAP, old_ids)
                elif case == 'available':
                    from reliops.gateway.client import Receiver
                    visible = call({'kind':'request','capability':cap,'request_id':'already_here','tool':'inspect_service',
                                    'arguments':{'target':service}})
                    call(Receiver(binding.episode_id,cap).accept(visible))
                    with self.assertRaisesRegex(ValueError,'old-history denial inconclusive'):
                        cross_gateway(call, binding, cap, support.CAP, [visible['observation_id']])
                else:
                    result = cross_gateway(call, binding, cap, support.CAP, old_ids if case == 'old' else [])
                    self.assertTrue(result['old_capability_denied'])
                    self.assertEqual(result['successor_positive_control_uid'], binding.resources[service].uid)
                    self.assertEqual(engine.attempts, 35 if case == 'old' else 4)
                    self.assertIs(result['old_observation_denied'], True if case == 'old' else None)
                    self.assertIs(result['trusted_guessed_denial'], None if case == 'old' else True)

    @unittest.skipUnless(shutil.which('bwrap'), 'requires local bubblewrap')
    def test_real_reaped_pid_namespaces_not_just_wrapper_status(self):
        children = []
        with ExitStack() as stack:
            peers = {}
            for role in ('client','gateway'):
                process = stack.enter_context(subprocess.Popen(['bwrap','--unshare-all','--die-with-parent',
                    '--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64',
                    '--proc','/proc','--info-fd','1','--','/usr/bin/sh','-c','while read -r line; do :; done'],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
                stack.callback(process.kill)
                peers[role] = process
                self.assertTrue(select.select([process.stdout], [], [], 5)[0], f'{role}: no namespace info')
            for role, process in peers.items():
                output, error = process.communicate(timeout=5)
                if process.returncode and (b'permitted' in error or b'namespace' in error):
                    self.skipTest('user/PID namespaces unavailable on this host')
                self.assertEqual(process.returncode, 0, error)
                info = json.loads(output)
                children.append({'role':role,'pid':process.pid,'wait_status':process.returncode,
                                 'child_pid':info['child-pid'],'pid_namespace':info['pid-namespace']})
        proc_paths = [Path('/proc', str(row[key])) for row in children for key in ('pid','child_pid')]
        deadline = time.monotonic() + 5
        while remaining := [path for path in proc_paths if path.exists()]:
            self.assertLess(time.monotonic(), deadline, f'not reaped: {remaining}')
            time.sleep(0.01)
        native, run = Path('/private/fixture-baseline'), Path('/private')
        observed = {'children':children,'processes_gone':True}
        proof = checked_isolation(observed,'baseline',native,run)
        self.assertTrue(proof['processes_gone'], children)
        self.assertFalse(proof['history_roots_inaccessible'])
        for override in ({'child_pid':os.getpid()}, {'pid_namespace':Path('/proc/self/ns/pid').stat().st_ino},
                         {'pid_namespace':children[1]['pid_namespace']}, {'wait_status':-9},{'pid_namespace':None}):
            wrong = observed | {'children':[children[0] | override,children[1]]}
            self.assertFalse(checked_isolation(wrong,'baseline',native,run)['processes_gone'])
        self.assertFalse(checked_isolation({},'baseline',native,run)['processes_gone'])
