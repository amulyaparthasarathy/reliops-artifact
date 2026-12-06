"""Trusted, fresh numeric-port fixture. Never mount this module in any actor."""

import shutil
import time
from contextlib import contextmanager
from pathlib import Path

from application import persist
from fixture_cycle import Cluster, Cycle, evidence, identity, p4, reconcile_namespace_create
from fixture_gateway import old_token_status, paths, revoke, stage, successor_denial
from fixture_proof import checked_isolation, shared_snapshot, storage_verified, successor_content
from fixture_scope import held_installation, need, private_dir
from reliops.environment import delayed_write, terminal_store, write_retirement
from reliops.environment.p4_binding import owned_namespace
from reliops.environment.p6_reset import verify_reset
from reliops.gateway.contract import decode, digest
from run_stage import tree_id


def destroy(cycle, *, scientific=False):
    current = cycle.control.namespace(cycle.namespace)
    state = cycle.state
    if not cycle.namespace_uid:
        reconcile_namespace_create(cycle)
    if current is None:
        need(not scientific and (not cycle.namespace_uid or state.get('delete_intent') == cycle.namespace_uid),
             'owned namespace disappeared without a deletion intent')
        return {'namespace_absent': True}
    need(cycle.namespace_uid, 'namespace exists without a durable creation UID; do not adopt it')
    need(current['metadata']['name'] == cycle.namespace and current['metadata']['uid'] == cycle.namespace_uid,
         'live namespace differs from durable create UID; do not adopt or delete')
    deleting = bool(current['metadata'].get('deletionTimestamp'))
    if deleting:
        meta = dict(current['metadata'])
        meta.pop('deletionTimestamp')
        owned_namespace({'metadata': meta}, cycle.owner, cycle.session, cycle.namespace_uid)
        need(not scientific and state.get('delete_intent') == cycle.namespace_uid, 'externally deleting namespace')
    else:
        cycle.refresh_owned(exhaustive=True, point='before_delete')
        cycle.assert_namespace()
        state['delete_intent'] = cycle.namespace_uid
        cycle.checkpoint()
        body = {'preconditions': {'uid': cycle.namespace_uid}}
        started = time.monotonic()
        cycle.core.delete_namespace(cycle.namespace, body=body, _request_timeout=(5, 20))
    cycle.command('namespace-deleted', cycle.kbase + ['wait', '--for=delete', 'namespace/' + cycle.namespace,
                  '--timeout=180s'], timeout=185)
    absent = cycle.command('namespace-confirm-absent', cycle.kbase + ['get', 'namespace', cycle.namespace,
                           '--ignore-not-found', '-o', 'json']).stdout
    need(not absent.strip(), 'namespace still exists after deletion')
    pods = decode(cycle.command('old-pods-absent', cycle.kbase + ['get', 'pods', '--all-namespaces',
                  '--field-selector', 'metadata.namespace=' + cycle.namespace, '-o', 'json']).stdout)
    need(pods['items'] == [], 'old namespace still contains pods')
    result = {'namespace_absent': True, 'old_pods_absent': True, 'pods_after': pods,
              'namespace_absent_at': time.monotonic(), 'namespace_absent_boottime': time.clock_gettime(time.CLOCK_BOOTTIME)}
    if scientific:
        result.update(namespace_delete_started=started, namespace_delete_body=body, namespace_after=None,
                      command_trace_complete=True)
    return result


def remove_mounts(cycle):
    roots = paths(cycle)
    for key in ('public', 'config'):
        if roots[key].exists():
            private_dir(roots[key])
            shutil.rmtree(roots[key])
    return all(not roots[key].exists() and not roots[key].is_symlink() for key in ('public', 'config'))


class Fixture:
    def __init__(self, installation, run_dir, lane):
        need(lane in ('baseline', 'episode'), 'unknown execution lane')
        self.installation, self.run_dir, self.lane = installation, Path(run_dir), lane
        self.root = self.run_dir / ('fixture-' + lane)

    @contextmanager
    def cycle(self, *, fresh=False, witness=False, cleanup=False):
        install_root = held_installation(self.installation, self.run_dir)
        directory = self.root / 'reset-witness' if witness else self.root
        if witness:
            private_dir(self.root)
        control = Cluster(self.installation, install_root)
        try:
            if fresh:
                directory.mkdir(mode=0o700)
                persist(directory / 'state.json', identity(self.installation, 'witness' if witness else self.lane))
            private_dir(directory)
            state = decode((directory / 'state.json').read_bytes())
            need(state['lane'] == ('witness' if witness else self.lane), 'lane identity mismatch')
            cycle = Cycle(self.installation, directory, state, control)
            try:
                if cleanup:
                    cycle.ceiling = time.monotonic() + min(480, self.installation['cleanup_seconds'])
                else:
                    cycle.ceiling = min(time.monotonic() + self.installation['session_expires_at'] - time.time(),
                                        self.installation['session_monotonic_end']) - self.installation['cleanup_seconds']
                    need(time.monotonic() < cycle.ceiling, 'session cleanup reserve reached')
                yield cycle
            finally:
                cycle.ledger.close()
        finally:
            control.core.api_client.close()

    @contextmanager
    def phase(self, cycle, expected, completed):
        need(cycle.state['phase'] == expected, 'fixture phase already spent or out of order: ' + expected)
        cycle.state['phase'] = 'started:' + completed
        cycle.checkpoint()
        try:
            yield
        except BaseException as exc:
            cycle.state['failure'] = {'phase': completed, 'error': type(exc).__name__}
            cycle.checkpoint()
            raise
        cycle.state['phase'] = completed
        cycle.checkpoint()

    def healthy(self):
        with self.cycle(fresh=True) as cycle, self.phase(cycle, 'new', 'healthy'):
            cycle.state['shared_before'] = shared_snapshot(cycle)
            cycle.checkpoint()
            self.seed(cycle)
            return {'healthy': True, 'namespace_uid': cycle.namespace_uid,
                    'protected_sha256': digest(cycle.report['protected_snapshot'])}

    def seed(self, cycle):
        cycle.install(self.run_dir.parent.parent)
        protected = cycle.seed()
        delayed_write.timelines(cycle.responses['healthy_preflight']['http'], protected)
        cycle.verify_healthy_destination()

    def activate(self):
        with self.cycle() as cycle, self.phase(cycle, 'healthy', 'active'):
            cycle.refresh_owned(exhaustive=True, point='before_fault')
            cycle.assert_target('Service', cycle.scenario.service)
            cycle.inject(cycle.report['protected_snapshot'])
            return {'activated': True, 'namespace_uid': cycle.namespace_uid,
                    'observations_sha256': digest(cycle.report['activation_absence_captures'])}

    def gateway(self):
        with self.cycle() as cycle, self.phase(cycle, 'active', 'staged'):
            return stage(cycle)

    def grade_inputs(self, outcome):
        with self.cycle() as cycle, self.phase(cycle, 'staged', 'graded'):
            need(outcome['gateway_exit'] == 0, 'gateway did not exit normally')
            cycle.deadline = min(cycle.ceiling, outcome['revocation_deadline_monotonic'], time.monotonic() + 60)
            cycle.state['denial'] = revoke(cycle, cycle.deadline)
            cycle.ledger.append('credentials_revoked', **cycle.state['denial'])
            cycle.state['isolation'] = checked_isolation(outcome.get('isolation', {}), self.lane, cycle.root, self.run_dir)
            cycle.report['revoked_before_grade'] = True
            cycle.report['termination'] = outcome['termination']
            if cycle.actor_kind == 'model':
                cycle.report.update(client_seconds=outcome['actor_seconds'], actor_timing=outcome['actor_timing'])
            else:
                cycle.report['client_seconds'] = outcome['client_seconds']
            cycle.checkpoint()
            start = time.monotonic()
            time.sleep(15)
            cycle.report['settle_seconds'] = time.monotonic() - start
            cycle.transition('final_grade', 120)
            final, response = cycle.phase('final_grade', cycle.report['protected_snapshot'], continue_deadline=True)
            cycle.report.update(final_snapshot=final, final_http=response['http'])
            cycle.journal = [decode(line) for line in (paths(cycle)['audit'] / 'events.jsonl').read_bytes().splitlines()]
            cycle.report['mutation_audit_complete'] = cycle.audit_mutations()
            configuration = cycle.get('deployments,services,configmaps')
            p4.save(cycle.root / 'pre-retirement-configuration.json', configuration)
            cycle.report['pre_retirement_configuration_sha256'] = digest(configuration)
            self.retire(cycle)
            return {'report': cycle.report, 'phase_events': list(cycle.ledger.events)}

    def retire(self, cycle):
        started = time.monotonic()
        cycle.reset_boot = time.clock_gettime(time.CLOCK_BOOTTIME)
        cycle.deadline = min(cycle.ceiling, started + 480)
        cycle.state.update(reset_start=started, reset_boot=cycle.reset_boot, boot_id=p4.campaign_clock.sample()['boot_id'])
        cycle.checkpoint()
        cycle.ledger.append('reset_start', deadline_monotonic=cycle.deadline)
        native = cycle.command('fixture-state-export', cycle.k + ['exec', cycle.helper, '--', 'tar', 'czf', '-', '-C', '/state', '.']).stdout
        p4.save(cycle.root / 'fixture-state.tar.gz', native)
        cycle.report['native_operations'] = evidence.native_operations(native)
        rows = cycle.refresh_owned(exhaustive=True, point='before_retirement')
        proof = cycle._retire_and_capture(rows, cycle.namespace_capture(), started)
        proof.update(destroy(cycle, scientific=True))
        cycle.report['retirement'] = proof
        evidence.verify_native(cycle.root, cycle.report, cycle.ledger.events)
        terminal_store.verify(cycle.report['terminal_stores'], cycle.report['terminal_snapshot'])
        write_retirement.verify(proof, cycle.report)
        def membership(key):
            return delayed_write.membership(cycle.report[key], cycle.episode, cycle.initialization, cycle.namespace)
        need(membership('terminal_snapshot') == membership('final_snapshot'), 'protected state changed before retirement')
        phases = ('fault_activation', 'final_grade')
        delayed_write.reconcile(cycle.report['protected_snapshot'], cycle.report['terminal_snapshot'],
                                {phase: cycle.operations[phase] for phase in phases},
                                {phase: cycle.responses[phase] for phase in phases}, require_final=False)
        cycle.state['protected_evidence'] = {key: digest(cycle.report[key]) for key in (
            'terminal_stores', 'protected_snapshot', 'final_snapshot', 'terminal_snapshot', 'retirement')}
        cycle.checkpoint()
        cycle.state['shared_after'] = shared_snapshot(cycle)
        cycle.report['shared_state_unchanged'] = cycle.state['shared_after'] == cycle.state['shared_before']
        need(cycle.report['shared_state_unchanged'], 'shared installation configuration changed during run')
        cycle.checkpoint()

    def witness(self, prior):
        need(prior.state['boot_id'] == p4.campaign_clock.sample()['boot_id'], 'boot epoch changed after reset')
        with self.cycle(fresh=True, witness=True) as successor:
            successor.ceiling = min(successor.ceiling, prior.state['reset_start'] + 480)
            with self.phase(successor, 'new', 'healthy'):
                self.seed(successor)
                controls = successor_denial(prior, successor, self.run_dir / 'stage')
                status = old_token_status(prior, successor.namespace)
                old_ids = {event['data']['operation']['token'] for event in prior.ledger.events if event['event'] == 'app_intent'}
                new_ids = {event['data']['operation']['token'] for event in successor.ledger.events if event['event'] == 'app_intent'}
                empty = decode((successor.root / 'empty.json').read_bytes())
                result = {'next_collections_empty': empty['counts'] == {'users': 0, 'posts': 0} and empty['complete'],
                          'next_seed_healthy': successor.report['seed_snapshot']['counts'] == {'users': 3, 'posts': 3},
                          'next_preflight_healthy': successor.responses['healthy_preflight']['http_success'],
                          **successor_content(prior.ledger.events, successor), **controls, 'successor_token_status': status,
                          'new_identities_disjoint': all(getattr(prior, field) != getattr(successor, field)
                              for field in ('namespace', 'namespace_uid', 'episode', 'initialization')) and old_ids.isdisjoint(new_ids),
                          'reset_elapsed_seconds': max(time.monotonic()-prior.state['reset_start'],
                              time.clock_gettime(time.CLOCK_BOOTTIME)-prior.state['reset_boot'])}
            prior.state['witness_result'] = result
            prior.checkpoint()

    def closeout(self):
        held_installation(self.installation, self.run_dir)
        if not self.root.exists():
            return {'reset_verified': False, 'old_access_denied': False, 'protected_state_verified': False,
                    'cleanup_complete': True, 'reason': 'lane never initialized'}
        with self.cycle(cleanup=True) as cycle:
            state = cycle.state
            if state.get('closeout'):
                return state['closeout']
            cycle.transition('cleanup', 480)
            destroyed = destroy(cycle)
            protected = state.get('protected_evidence', {})
            protected_verified = (set(protected) == {'terminal_stores','protected_snapshot','final_snapshot',
                                  'terminal_snapshot','retirement'} and
                                  all(digest(cycle.report[key]) == value for key, value in protected.items()))
            witness_path = cycle.root / 'reset-witness'
            witness_mounts_gone = not witness_path.exists()
            try:
                if protected_verified and not state.get('witness_attempted') and 'witness_result' not in state and not witness_path.exists() and (
                        state['boot_id'] == p4.campaign_clock.sample()['boot_id'] and
                        time.clock_gettime(time.CLOCK_BOOTTIME) < state['reset_boot'] + 480 and
                        time.monotonic() < min(state['reset_start'] + 480,
                            self.installation['session_monotonic_end'] - self.installation['cleanup_seconds'],
                            time.monotonic() + self.installation['session_expires_at'] - time.time() - self.installation['cleanup_seconds'])):
                    state['witness_attempted'] = True
                    cycle.checkpoint()
                    runtime = self.run_dir / 'stage/gateway'
                    records = [decode(line) for line in (self.run_dir / 'controller.jsonl').read_bytes().splitlines()]
                    staged = [event['hashes']['gateway'] for event in records if event['event'] == 'staged']
                    if runtime.is_dir() and runtime.resolve() == runtime and staged == [tree_id(runtime)]:
                        self.witness(cycle)
                    else:
                        state['witness_error'] = 'staged gateway identity changed or missing'
            finally:
                if witness_path.exists():
                    with self.cycle(cleanup=True, witness=True) as successor:
                        successor.transition('cleanup', 480)
                        destroy(successor)
                        witness_mounts_gone = remove_mounts(successor)
            retired = remove_mounts(cycle) and witness_mounts_gone
            witness = state.get('witness_result', {})
            denial = state.get('denial', {})
            isolation = state.get('isolation', {})
            valid_storage = storage_verified(cycle.ledger.events, cycle.namespace_uid)
            try:
                latest = shared_snapshot(cycle) if 'shared_before' in state else None
            except ValueError as exc:
                latest = None
                state['shared_closeout_error'] = str(exc)
            shared_unchanged = latest is not None and latest == state.get('shared_after') == state['shared_before']
            if latest is not None:
                state['shared_closeout_sha256'] = digest(latest)
            absent_grants = decode(cycle.command('grants-confirm-absent', cycle.k + ['get',
                'roles.rbac.authorization.k8s.io,rolebindings.rbac.authorization.k8s.io,serviceaccounts',
                '-o', 'json']).stdout)['items'] == [] if cycle.namespace_uid else False
            proof = dict(denial, **witness, namespace_absent=destroyed['namespace_absent'],
                         old_pods_absent=cycle.report.get('retirement', {}).get('old_pods_absent', False),
                         shared_state_unchanged=shared_unchanged, grants_absent=absent_grants,
                         processes_gone=isolation.get('processes_gone', False), credential_roots_removed=retired,
                         history_roots_inaccessible=isolation.get('history_roots_inaccessible', False),
                         no_pvc_or_host_state=valid_storage)
            proof['old_token_denied'] = denial.get('old_token_status') in (401,403) and witness.get('successor_token_status') in (401,403)
            reset = verify_reset(proof)
            result = {'cleanup_complete': retired and destroyed['namespace_absent'], 'reset_verified': reset['passed'],
                      'old_access_denied': bool(denial.get('old_journal_revoked') and proof['old_token_denied'] and
                          witness.get('successor_positive_control_uid') and witness.get('old_capability_denied') and
                          (witness.get('old_observation_denied') or witness.get('trusted_guessed_denial'))),
                      'protected_state_verified': protected_verified, 'reset': reset, 'proof': proof}
            state['closeout'] = result
            cycle.checkpoint()
            return result
