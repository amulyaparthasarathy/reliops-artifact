"""Admission and interrupted-operation tests, not cluster/provider validation."""
import sys
import tempfile
import time
import unittest
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

PORTABLE = Path(__file__).resolve().parents[2]/'scripts/portable'
sys.path.insert(0,str(PORTABLE))
import run
from run_account import Allowance


class Enrollment(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.private = Path(self.temp.name)
        self.path = self.private/'installation.json'
        self.commit = 'a'*40
        self.record = {'state':'installed','installation_id':'synthetic','source_commit':self.commit,
                       'cluster_id':'/subscriptions/synthetic/resourceGroups/owned/providers/mock/cluster',
                       'azure_cluster_uid':'synthetic-cluster-uid','kube_system_uid':'synthetic-system-uid','owner_nonce':'4'*32,
                       'api_binding':{'fqdn':'synthetic.invalid','ca_sha256':'5'*64,'context':'synthetic'},
                       'kubeconfig':str(self.private/'kubeconfig'),'config_sha256':'b'*64,
                       'application':run.install_config.pins(run.ROOT), 'cleanup_seconds':120,
                       'session_expires_at':time.time()+1800,'session_monotonic_end':time.monotonic()+1800}
        run.install_config.write_json(self.path,self.record)
        self.source = patch.object(run.installation,'source_commit',return_value=self.commit)
        self.source.start()
        self.addCleanup(self.source.stop)

    def test_single_enrollment_and_immutable_freeze(self):
        result = run.execute('init',self.path,'alpha')
        self.assertEqual(run.execute('init',self.path,'alpha'),result)
        with self.assertRaisesRegex(ValueError,'already has an acceptance run'):
            run.execute('init',self.path,'beta')
        freeze = self.private/'runs/alpha/freeze.json'
        original = run.read(freeze)
        self.assertEqual(original['scientific']['request_template'],run.request([],True,b''))
        self.assertEqual(original['scientific']['scenario_definition']['scenario_id'],'p4-dev-routing-001')
        run.install_config.write_json(freeze,dict(original,request_template={}))
        with self.assertRaisesRegex(ValueError,'enrollment changed'):
            run.execute('status',self.path,'alpha')

    def test_freeze_binds_native_provider_lock(self):
        import platform
        import operator_host

        run.execute('init', self.path, 'alpha')
        frozen = run.read(self.private/'runs/alpha/freeze.json')
        machine = platform.machine()
        lock = {'aarch64': 'requirements-p6-provider.lock',
                'x86_64': 'requirements-p6-provider-x86_64.lock'}[machine]
        self.assertEqual(frozen['operator_architecture'], machine)
        self.assertEqual(frozen['dependency_locks'], {
            name: run.identity(run.ROOT/name) for name in ('requirements-p3.lock', lock)})
        with patch.object(operator_host.platform, 'machine', return_value='riscv64'):
            with self.assertRaisesRegex(ValueError, 'operator requires native Linux'):
                run.binding(self.record, 'alpha')

    def test_bind_rejects_wrong_source_or_artifact(self):
        for change in ({'source_commit':'c'*40}, {'application':dict(self.record['application'],images_lock_sha256='d'*64)}):
            run.install_config.write_json(self.path,dict(self.record,**change))
            with self.assertRaisesRegex(ValueError,'mismatch'):
                run.execute('init',self.path,'alpha')
            self.assertFalse((self.private/'acceptance.json').exists())

    def test_same_arm_name_does_not_accept_a_new_cluster_or_owner(self):
        run.execute('init',self.path,'alpha')
        enrollment = run.read(self.private/'acceptance.json')
        replacements = {'azure_cluster_uid':'replacement-cluster','kube_system_uid':'replacement-system',
                        'owner_nonce':'6'*32,'api_binding':dict(self.record['api_binding'],ca_sha256='7'*64)}
        for key, value in replacements.items():
            with self.subTest(key=key):
                replacement = dict(self.record, **{key:value})
                run.install_config.write_json(self.path,replacement)
                self.assertNotEqual(run.digest(run.binding(replacement,'alpha')),enrollment['freeze_sha256'])
                with self.assertRaisesRegex(ValueError,'already has an acceptance run'):
                    run.execute('init',self.path,'alpha')
                with self.assertRaisesRegex(ValueError,'installation or scientific inputs changed'):
                    run.execute('stage',self.path,'alpha')
                self.assertEqual(run.read(self.private/'acceptance.json'),enrollment)
        run.install_config.write_json(self.path,dict(self.record,session_expires_at=time.time()+60))
        self.assertEqual(run.execute('init',self.path,'alpha')['freeze_sha256'],enrollment['freeze_sha256'])

    def test_combined_full_context_reservation(self):
        run.execute('init',self.path,'alpha')
        frozen = run.read(self.private/'runs/alpha/freeze.json')
        now = datetime.now(timezone.utc)
        source = self.private/'synthetic-quote.json'
        run.install_config.write_json(source,{'purpose':'synthetic test only'})
        quote = {'version':'shared-a-price-v1','model':run.MODEL,'profile':run.PRICE_PROFILE,'endpoint':run.URL,
                 'service_tier':'default','maximum_input_tokens':1050000,'maximum_output_tokens':4096,
                 'input_upper_usd_per_million':'1','output_upper_usd_per_million':'2','reviewed':True,'synthetic':True,
                 'source':'synthetic','reviewed_on':now.date().isoformat(),'valid_until':(now+timedelta(hours=1)).isoformat(),
                 'coverage':'all-context-cache-tiers-and-fees','source_sha256':run.identity(source)}
        path = self.private/'authority.json'
        authority = {key:frozen[key] for key in ('run_id','installation_id','source_commit','cluster_id')} | {
            'approved':True,'freeze_sha256':run.digest(frozen),'episode_requests':1,'max_usd':'2.11',
            'expires_at':time.time()+300,'price':quote,'source_copy':str(source)}
        run.install_config.write_json(path,authority)
        with self.assertRaisesRegex(ValueError,'full-context'):
            run.authority_policy(path,self.record,frozen,'episode',synthetic=True)
        run.install_config.write_json(path,dict(authority,max_usd='2.12'))
        for purpose in ('readiness','episode'):
            budget = run.authority_policy(path,self.record,frozen,purpose,synthetic=True)
            self.assertEqual(budget['terms']['allocated_usd'],'1.058192')
            self.assertEqual(budget['request_limit'],1)
        with self.assertRaises(ValueError):
            run.authority_policy(path,self.record,frozen,'episode')
        source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'evidence differs'):
            run.authority_policy(path,self.record,frozen,'episode',synthetic=True)

    def test_interrupted_reservation_remains_consumed(self):
        path = self.private/'allowance.jsonl'
        terms = {'request_hold_usd':'0.30','allocated_usd':'0.60'}
        policy = {'purpose':'episode','source_commit':self.commit,'terms':terms,'request_limit':2,'expires_at':time.time()+300}
        kwargs = dict(purpose='episode',candidate=self.commit,price_hash=run.digest(terms),estimate=1,seconds=45,attempt=1)
        invocation = 'p6_'+'1'*32
        with closing(Allowance(path)) as account:
            account.bind(policy)
            account.reserve_direct(invocation,'b'*64,**kwargs)
        with closing(Allowance(path)) as resumed:
            self.assertEqual([item['invocation'] for item in resumed.pending()],[invocation])
            with self.assertRaisesRegex(ValueError,'inflight'):
                resumed.reserve_direct('p6_'+'2'*32,'c'*64,**kwargs)
            with self.assertRaisesRegex(ValueError,'already bound'):
                resumed.bind(policy)
        with path.open('ab') as damaged:
            damaged.write(b'{')
        with self.assertRaisesRegex(ValueError,'incomplete_tail'):
            Allowance(path)

    def test_failed_cleanup_retries_only_closeout(self):
        run.execute('init',self.path,'alpha')
        root = self.private/'runs/alpha'
        (root/'baseline').mkdir(mode=0o700)
        class PartialFixture:
            calls = 0

            def __init__(self, *args):
                pass

            def closeout(self):
                self.__class__.calls += 1
                if self.calls==1:
                    raise TimeoutError('injected removal timeout')
                return dict(cleanup_complete=True,reset_verified=False,old_access_denied=False,protected_state_verified=False)

        with closing(run.Ledger(root/'controller.jsonl')) as ledger:
            ledger.append('admitted',lane='baseline')
            with self.assertRaises(TimeoutError):
                run.close_lane(PartialFixture,self.record,root,'baseline',ledger)
            with self.assertRaisesRegex(ValueError,'resources closed'):
                run.close_lane(PartialFixture,self.record,root,'baseline',ledger)
        state = run.execute('status',self.path,'alpha')['lanes']['baseline']
        self.assertTrue(state['closed'])
        self.assertFalse(state['accepted'] or state['reset_verified'])
        self.assertEqual(PartialFixture.calls,2)

    def staged(self, operation_seconds=60, cleanup_seconds=120):
        config = self.private/'selected.json'
        run.install_config.write_json(config,dict(private_root=str(self.private),operation_seconds=operation_seconds,
                                                  cleanup_seconds=cleanup_seconds))
        self.record['config_sha256'] = run.identity(config)
        self.record['cleanup_seconds'] = cleanup_seconds
        run.install_config.write_json(self.path,self.record)
        run.execute('init',self.path,'alpha')
        root = self.private/'runs/alpha'
        hashes = {}
        for role in run.ROLES:
            directory = root/'stage'/role
            directory.mkdir(parents=True)
            (directory/'sample').write_text(role)
            hashes[role] = run.tree_id(directory)
        with closing(run.Ledger(root/'controller.jsonl')) as ledger:
            ledger.append('staged',hashes=hashes)
        return config, root

    def test_auto_cleanup_reverifies_after_expired_admission(self):
        config, root = self.staged()
        scopes = []
        active = []
        expired = False

        @contextmanager
        def verified(path, *, transport=None, cleanup=False):
            self.assertEqual(path,config)
            self.assertFalse(active)
            self.assertTrue(cleanup or not expired)
            scopes.append(cleanup)
            active.append(cleanup)
            try:
                yield self.record
            finally:
                active.pop()

        class InterruptedFixture:
            def __init__(self, *_):
                pass

            def healthy(self):
                return {'healthy':True}

            def activate(self):
                nonlocal expired
                expired = True
                raise TimeoutError('synthetic window expired')

            def closeout(self):
                if active != [True]:
                    raise AssertionError('cleanup attempted with normal or unverified access')
                return {'cleanup_complete':True}

        with patch.object(run.installation,'verified_installation',verified):
            with self.assertRaisesRegex(ValueError,'resources closed'):
                run.execute('baseline',self.path,'alpha',config=config,factory=InterruptedFixture)
        self.assertEqual(scopes,[False,True])
        with closing(run.Ledger(root/'controller.jsonl')) as ledger:
            phase, = [row for row in ledger.events if row['event']=='phase_complete']
            self.assertEqual(phase['phase_result_sha256'],run.digest({'healthy':True}))
        self.assertEqual(run.execute('status',self.path,'alpha')['lanes']['baseline']['disposition'],'closed_incomplete')

    def test_verification_can_time_out_before_admission(self):
        config, root = self.staged()

        @contextmanager
        def slow_verification(path, *, transport=None):
            self.assertGreater(run.signal.getitimer(run.signal.ITIMER_REAL)[0],0)
            time.sleep(0.3)
            self.fail('verification not interrupted')
            yield self.record

        with patch.object(run,'OPERATION_CAP',0.1), patch.object(run.installation,'verified_installation',slow_verification):
            with self.assertRaisesRegex(TimeoutError,'acceptance command deadline'):
                run.execute('baseline',self.path,'alpha',config=config)
        self.assertFalse((root/'baseline').exists())
        self.assertEqual(run.execute('status',self.path,'alpha')['lanes'],{})

    def test_phase_only_gets_time_left_and_auto_closeout_cannot_renew_it(self):
        config, _ = self.staged()
        now = time.monotonic()
        scopes = []
        observed = []

        @contextmanager
        def verify(path, *, transport=None, cleanup=False):
            nonlocal now
            scopes.append(cleanup)
            now += 45
            yield self.record

        class InterruptedFixture:
            def __init__(self,*_):
                pass

            def healthy(self):
                nonlocal now
                observed.append(run.signal.getitimer(run.signal.ITIMER_REAL)[0])
                now += 16
                raise TimeoutError('fixture transport exhausted remaining wait')

        with patch.object(run,'time',wraps=time) as clock, patch.object(run.installation,'verified_installation',verify):
            clock.monotonic.side_effect = lambda: now
            with self.assertRaisesRegex(TimeoutError,'acceptance command deadline'):
                run.execute('baseline',self.path,'alpha',config=config,factory=InterruptedFixture)
        self.assertEqual(len(observed),1)
        self.assertTrue(0 < observed[0] <= 15)
        self.assertEqual(scopes,[False])
        self.assertEqual(run.execute('status',self.path,'alpha')['lanes']['baseline']['disposition'],'requires_closeout')

    def test_explicit_cleanup_has_one_cap_for_verification_and_both_lanes(self):
        self.record['session_expires_at'] = time.time()-1
        config, root = self.staged(cleanup_seconds=1600)
        with closing(run.Ledger(root/'controller.jsonl')) as ledger:
            for lane in ('baseline','episode'):
                ledger.append('admitted',lane=lane)
        now = time.monotonic()
        observed = []

        @contextmanager
        def verify(path, *, transport=None, cleanup=False):
            nonlocal now
            self.assertTrue(cleanup)
            self.assertTrue(0 < run.signal.getitimer(run.signal.ITIMER_REAL)[0] <= 1200)
            now += 900
            yield self.record

        class CleanupFixture:
            def __init__(self, record, root, lane):
                self.lane = lane

            def closeout(self):
                nonlocal now
                observed.append((self.lane,run.signal.getitimer(run.signal.ITIMER_REAL)[0]))
                now += 301
                return dict(cleanup_complete=True,reset_verified=True,old_access_denied=True,protected_state_verified=True)

        with patch.object(run,'time',wraps=time) as clock, patch.object(run.installation,'verified_installation',verify):
            clock.monotonic.side_effect = lambda: now
            with self.assertRaisesRegex(TimeoutError,'acceptance command deadline'):
                run.execute('closeout',self.path,'alpha',config=config,factory=CleanupFixture)
        (lane, seconds), = observed
        self.assertEqual(lane,'baseline')
        self.assertTrue(0 < seconds <= 300)
        self.assertFalse((root/'episode').exists())
        self.assertEqual(run.execute('status',self.path,'alpha')['lanes']['episode']['disposition'],'requires_closeout')

    def test_readiness_transport_uncertainty_keeps_hold_and_diagnostic(self):
        from run_relay import compatibility
        terms = {'request_hold_usd':'0.5','allocated_usd':'0.5'}
        policy = {'purpose':'readiness','source_commit':self.commit,'terms':terms,'request_limit':1,'expires_at':time.time()+60}
        def unavailable(role, value):
            self.assertEqual(role,'provider')
            self.assertEqual(value['body']['tool_choice']['name'],'inspect_service')
            raise EOFError('simulated interrupted provider pipe')
        with self.assertRaises(EOFError):
            compatibility(self.private,policy,unavailable)
        with closing(Allowance(self.private/'allowance.jsonl')) as account:
            self.assertEqual(len(account.pending()),1)
            failure, = [row for row in account.events if row['event']=='provider_failure']
            self.assertEqual(failure['diagnostic']['dispatch'],'unknown')
            self.assertNotIn('simulated interrupted',str(failure))


if __name__=='__main__':
    unittest.main()
