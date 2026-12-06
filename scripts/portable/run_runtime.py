"""Trusted pipe broker. Only two external interfaces: gateway API and provider transport."""
import json
import os
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path

from reliops.agent.diagnostics import diagnostic
from reliops.agent.protocol import CONTROL_FRAME
from reliops.agent.sandbox import command as provider_command
from reliops.gateway.contract import Binding, INPUT_LIMIT, OUTPUT_LIMIT, decode, digest
from reliops.gateway.sandbox import command
from reliops.gateway.wire import receive, send

from run_account import require, sync_directory
from run_contract import EXPERIMENT, PROFILE
from run_relay import model_loop

REAPS = ContextVar('role_reaps', default=None)


@contextmanager
def reap_receipts():
    rows = []
    token = REAPS.set(rows)
    try:
        yield rows
    finally:
        REAPS.reset(token)


def boundary(stage, role, dirs, private):
    mounts = [(dirs['public'], '/public', False)] if role == 'client' else []
    positive = '/runtime/lib/python3.12/site-packages/reliops/gateway/boundary.py'
    with ExitStack() as stack:
        files = []
        for parent in {dirs['audit'], private}:
            marker = stack.enter_context(tempfile.NamedTemporaryFile(dir=parent))
            marker.write(b'harmless private history canary'); marker.flush()
            files.extend((marker.name, '/audit/'+Path(marker.name).name))
        listener = stack.enter_context(socket.socket())
        listener.bind(('127.0.0.1',0)); listener.listen(1)
        nonce = os.urandom(16).hex()
        value = {'paths':[positive,*files], 'addresses':{'operator':listener.getsockname()}, 'pipe_canary':nonce}
        response = subprocess.run(command(stage/role,'client','reliops.gateway.boundary',mounts), input=json.dumps(value),
                                  text=True,env={'PATH':'/usr/bin:/bin'},capture_output=True,timeout=10,check=True)
    probe = json.loads(response.stdout)
    host = {key:os.readlink('/proc/self/ns/'+key) for key in ('net','user','pid','mnt','ipc')}
    require(probe['files'][positive]=='readable' and all(probe['files'][name]=='denied' for name in files) and
            probe['pipe']==nonce and probe['network']=={'operator':'denied'} and
            all(probe['namespaces'][key] != value for key,value in host.items()), 'actor isolation probe failed')
    return {'files':probe['files'],'network':probe['network'],'namespaces':probe['namespaces'],'host_namespaces':host,
            'history_roots_inaccessible':True, 'client_role':role}


def isolation(stage, role, dirs, private, receipts):
    expected = {'gateway','client'} if role=='client' else {'gateway','actor','relay','provider'}
    require({row['role'] for row in receipts}==expected and len(receipts)==len(expected) and
            len({row['pid_namespace'] for row in receipts}) == len(expected) and
            all(row['wait_status']==0 and row['pid_namespace'] != os.stat('/proc/self/ns/pid').st_ino
                for row in receipts),'missing private PID namespace or child reap receipt')
    return {'children':receipts,'processes_gone':True, **boundary(stage,role,dirs,private)}


@contextmanager
def child(argv, role):
    require(argv[0] == 'bwrap' and '--unshare-pid' in argv, 'private role launcher required')
    with tempfile.TemporaryFile() as info:
        args = [argv[0], '--info-fd', str(info.fileno()), *argv[1:]]
        peer = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                pass_fds=(info.fileno(),), env={'PATH':'/usr/bin:/bin'})
        try:
            yield peer
        finally:
            try:
                peer.stdin.close()
            finally:
                try:
                    code = peer.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    peer.kill()
                    code = peer.wait(timeout=5)
                finally:
                    peer.stdout.close()
            if code:
                raise RuntimeError('isolated role exited unsuccessfully; evidence retained')
            metadata = json.loads(os.pread(info.fileno(), 4096, 0))
            require(all(type(metadata[key]) is int and metadata[key] > 1 for key in ('child-pid','pid-namespace')),
                    'role launcher did not report its private child namespace')
            if REAPS.get() is not None:
                REAPS.get().append({'role':role,'pid':peer.pid,'wait_status':code,'child_pid':metadata['child-pid'],
                                    'pid_namespace':metadata['pid-namespace']})


def send_to(peer, value, deadline, limit=CONTROL_FRAME):
    send(peer.stdin.fileno(), value, limit, min(deadline, time.monotonic()+5))


def read_from(peer, deadline, limit=CONTROL_FRAME):
    return receive(peer.stdout.fileno(), limit, deadline)


def relay_command(stage, directory, purpose):
    require(purpose in ('readiness','episode'), 'unknown relay purpose')
    args = command(stage/'relay', 'client', 'run_relay')
    mounts = ['--dir','/audit']
    names = ['allowance.jsonl'] + (['trace.jsonl'] if purpose=='episode' else [])
    for name in names:
        path = directory/name
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
        mounts.extend(['--bind',str(path),'/audit/'+name])
    sync_directory(directory)
    index = args.index('/runtime/bin/python3')
    args[index:index] = mounts
    return args


def access(root, spec, lane):
    dirs = {}
    for name in ('config', 'audit', 'public'):
        path = Path(spec[name]).absolute()
        require(path.resolve(strict=True) == path and path.is_relative_to(root) and path.is_dir(), 'unsafe gateway path')
        dirs[name] = path
    require(len(set(dirs.values())) == 3, 'gateway mount alias')
    for name, entries in [('config', {'binding.json','connection.json','ca.crt','token'}), ('public', {'session.json'}), ('audit', set())]:
        require({p.name for p in dirs[name].iterdir()} == entries and
                all(p.is_file() and not p.is_symlink() and p.stat().st_nlink == 1 for p in dirs[name].iterdir()),
                'unexpected gateway mount contents')
    binding = Binding.model_validate(decode((dirs['config']/'binding.json').read_bytes()))
    session = decode((dirs['public']/'session.json').read_bytes())
    require(binding.phase == 'agent_diagnostic' and binding.observation_contract == 'p5-common-v1' and
            session['episode_id'] == binding.episode_id and session['resources'] == binding.public()['resources'] and
            digest(session['capability'].encode()) == binding.capability_sha256, 'invalid gateway session')
    if lane == 'baseline':
        require(binding.actor == 'deterministic_client' and binding.experiment_id == 'p5-development-v2' and
                session.get('mode') == 'p5-v2', 'incorrect deterministic binding')
    else:
        require(binding.execution_profile == PROFILE and binding.experiment_id == EXPERIMENT, 'incorrect model binding')
    return dirs, {key:session[key] for key in ('episode_id', 'resources', 'capability')}


class Roles:
    @contextmanager
    def gateway(self, stage, dirs, deadline, acknowledge):
        mounts = [(dirs['config'], '/config', False), (dirs['audit'], '/audit', True)]
        with child(command(stage/'gateway', 'gateway', 'reliops.gateway.server', mounts), 'gateway') as peer:
            def call(value):
                send_to(peer, value, deadline, INPUT_LIMIT)
                if value['kind'] != 'receipt' or acknowledge:
                    return read_from(peer, min(deadline,time.monotonic()+35), OUTPUT_LIMIT)
            yield call

    @contextmanager
    def provider(self, stage, credential, policy, deadline):
        with child(provider_command(stage/'provider', 'provider', credential=credential, profile=PROFILE,
                                    module='run_worker'), 'provider') as peer:
            send_to(peer, {'profile':PROFILE, 'purpose':policy['purpose'], 'calls':policy['request_limit'],
                           'expires_at':policy['expires_at'], 'candidate':policy['source_commit']}, deadline)
            require(read_from(peer, min(deadline,time.monotonic()+30)) == {'status':'ready'}, 'provider not ready')
            def call(value):
                send_to(peer, dict(value, kind='generate', compatibility=policy['purpose']=='readiness'), deadline)
                return read_from(peer, min(deadline,time.monotonic()+value['seconds']+1))
            yield call

    def baseline(self, stage, dirs):
        started = time.monotonic()
        deadline = started+300
        with reap_receipts() as receipts, self.gateway(stage, dirs, deadline, False) as gateway, child(command(
                stage/'client', 'client', 'reliops.gateway.client', [(dirs['public'],'/public',False)]), 'client') as client:
            while True:
                try:
                    value = read_from(client, deadline, INPUT_LIMIT)
                except EOFError:
                    break
                result = gateway(value)
                if result is not None:
                    send_to(client, result, deadline, OUTPUT_LIMIT)
        ended = time.monotonic()
        return {'termination':'finished', 'client_seconds':ended-started, 'gateway_exit':0,
                'revocation_deadline_monotonic':ended+60,
                'isolation':isolation(stage,'client',dirs,stage.parent/'baseline',receipts)}

    def model(self, stage, directory, policy, credential, *, dirs=None, session=None):
        now = time.time()
        policy = dict(policy, expires_at=min(now+900, policy['expires_at']))
        require(policy['expires_at'] > now, 'authorization expired before role launch')
        deadline = min(time.monotonic()+615, time.monotonic()+policy['expires_at']-time.time()+8)
        with reap_receipts() as receipts, ExitStack() as stack:
            provider = stack.enter_context(self.provider(stage, credential, policy, deadline))
            peers = {'provider':provider}
            if policy['purpose'] == 'episode':
                gateway = stack.enter_context(self.gateway(stage, dirs, deadline, True))
                actor = stack.enter_context(child(command(stage/'actor','client','reliops.agent.actor'), 'actor'))
                peers.update(actor_read=lambda _: read_from(actor, deadline),
                             actor_write=lambda value: send_to(actor,value,deadline), gateway=gateway)
            args = relay_command(stage, directory, policy['purpose'])
            relay = stack.enter_context(child(args, 'relay'))
            send_to(relay, {'policy':policy, 'session':session}, deadline)
            while True:
                message = read_from(relay, deadline)
                if message['role'] == 'done':
                    outcome = message['value']
                    break
                try:
                    result = peers[message['role']](message['value'])
                except (EOFError, BrokenPipeError, TimeoutError) as exc:
                    if message['role'] != 'provider' or time.monotonic() >= deadline:
                        raise
                    result = {'status':'error', 'diagnostic':diagnostic(exc, dispatch='unknown')}
                send_to(relay, result, deadline)
        return dict(outcome, gateway_exit=0, revocation_deadline_monotonic=time.monotonic()+60,
                    isolation=isolation(stage,'actor',dirs,directory,receipts)) if dirs else outcome
