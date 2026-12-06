"""Opt-in Linux ARM64 control-plane check; never uses a configured cluster.

Run with a Python that has PyYAML and openssl on the system PATH:
  python -IB tests/portable/test_application_envtest.py ARCHIVE PREPARED_JSON NEW_OUTPUT

ARCHIVE is the controller-tools envtest-v1.36.2-linux-arm64.tar.gz release
asset. PREPARED_JSON is the output of scripts/portable/application.py. Use a
new directory outside version control for NEW_OUTPUT. No downloads or pods.
"""

import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[2]
ARCHIVE_SHA256 = 'd5eebb129f149a68f8b7bbd7b4c8e51a19f280b3bda1743c94de27f82da78d2e'


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def extract_binaries(archive, target):
    with archive.open('rb') as handle:
        require(hashlib.file_digest(handle, 'sha256').hexdigest() == ARCHIVE_SHA256,
                'wrong controller-tools envtest archive')
        handle.seek(0)
        with tarfile.open(fileobj=handle, mode='r:gz') as bundle:
            for name in ('etcd', 'kube-apiserver', 'kubectl'):
                member = bundle.getmember('controller-tools/envtest/' + name)
                require(member.isfile(), 'expected regular executable')
                with bundle.extractfile(member) as source, (target / name).open('xb') as dest:
                    shutil.copyfileobj(source, dest)
                (target / name).chmod(0o700)


def credentials(work):
    def openssl(*args):
        subprocess.run(['openssl', *args], cwd=work, check=True, capture_output=True, timeout=20)

    openssl('req', '-x509', '-newkey', 'rsa:2048', '-noenc', '-days', '1', '-subj', '/CN=envtest-CA',
            '-addext', 'basicConstraints=critical,CA:TRUE', '-keyout', 'ca.key', '-out', 'ca.crt')
    for name, subject, extensions in (
        ('server', '/CN=localhost', 'extendedKeyUsage=serverAuth,clientAuth\nsubjectAltName=IP:127.0.0.1'),
        ('client', '/CN=local-check/O=system:masters', 'extendedKeyUsage=clientAuth'),
    ):
        (work / 'extensions').write_text(extensions + '\n')
        openssl('req', '-new', '-newkey', 'rsa:2048', '-noenc', '-subj', subject,
                '-keyout', name + '.key', '-out', name + '.csr')
        openssl('x509', '-req', '-days', '1', '-in', name + '.csr', '-CA', 'ca.crt',
                '-CAkey', 'ca.key', '-CAcreateserial', '-extfile', 'extensions', '-out', name + '.crt')
    openssl('genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048', '-out', 'sa.key')


@contextmanager
def daemon(command, work, output):
    with (output / (command[0] + '.log')).open('xb') as log:
        process = subprocess.Popen(command, cwd=work, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def ports():
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(3)]
        for listener in sockets:
            listener.bind(('127.0.0.1', 0))
        return [listener.getsockname()[1] for listener in sockets]


def control_plane(stack, work, output):
    client_port, peer_port, api_port = ports()
    client, peer, api = [f'https://127.0.0.1:{port}' for port in (client_port, peer_port, api_port)]
    kubefile = work / 'kubeconfig'
    kubefile.write_text(json.dumps({'apiVersion': 'v1', 'kind': 'Config', 'current-context': 'local',
        'clusters': [{'name': 'local', 'cluster': {'server': api, 'certificate-authority': 'ca.crt'}}],
        'users': [{'name': 'local', 'user': {'client-certificate': 'client.crt', 'client-key': 'client.key'}}],
        'contexts': [{'name': 'local', 'context': {'cluster': 'local', 'user': 'local'}}]}))
    etcd = stack.enter_context(daemon(['etcd', '--data-dir=db', '--name=local',
        '--listen-client-urls=' + client, '--advertise-client-urls=' + client,
        '--listen-peer-urls=' + peer, '--initial-advertise-peer-urls=' + peer, '--initial-cluster=local=' + peer,
        '--client-cert-auth', '--cert-file=server.crt', '--key-file=server.key', '--trusted-ca-file=ca.crt',
        '--peer-client-cert-auth', '--peer-cert-file=server.crt', '--peer-key-file=server.key',
        '--peer-trusted-ca-file=ca.crt'], work, output))
    server = stack.enter_context(daemon(['kube-apiserver', '--bind-address=127.0.0.1',
        '--advertise-address=127.0.0.1', f'--secure-port={api_port}', '--cert-dir=' + str(work),
        '--etcd-servers=' + client, '--etcd-cafile=ca.crt', '--etcd-certfile=client.crt', '--etcd-keyfile=client.key',
        '--tls-cert-file=server.crt', '--tls-private-key-file=server.key', '--client-ca-file=ca.crt',
        '--service-account-issuer=' + api, '--service-account-signing-key-file=sa.key', '--service-account-key-file=sa.key',
        '--service-cluster-ip-range=10.42.0.0/24', '--authorization-mode=RBAC', '--anonymous-auth=false'], work, output))

    def kubectl(*args, check=True, body=None):
        return subprocess.run(['kubectl', '--kubeconfig', str(kubefile), '--request-timeout=3s', *args],
                              input=body, text=True, capture_output=True, timeout=10, check=check)

    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        require(etcd.poll() is None and server.poll() is None, 'control plane exited; see private logs')
        if kubectl('get', '--raw=/readyz', check=False).stdout.strip() == 'ok':
            return kubefile, kubectl
        time.sleep(0.25)
    raise TimeoutError('loopback API readiness')


def exercise(app, prepared, output, kubefile, kubectl, phase_seconds, record):
    namespace = app.NAMESPACE
    primary, foreign = output / 'install', output / 'second-install'
    for root in (primary, foreign):
        root.mkdir()

    def phase(label, root, expected_error, phase_name, detail):
        start = time.monotonic()
        try:
            with patch.object(app, 'prepare_application', return_value=prepared):
                app.install_application(REPO, root, kubefile, start + phase_seconds)
        except expected_error as error:
            require(detail in str(error), f'{label}: unexpected {type(error).__name__}: {error}')
        else:
            raise AssertionError(f'{label}: accepted an unready or foreign installation')
        state = json.loads((root / 'application-journal.json').read_text())
        require(state['failure'] == {'type': expected_error.__name__, 'during': phase_name},
                f'{label}: wrong journal failure')
        record(label, {'seconds': round(time.monotonic() - start, 2), 'uids': len(state['uids']), **state['failure']})
        return state

    paused_name = 'home-timeline-redis'
    policy = {'apiVersion': 'admissionregistration.k8s.io/v1', 'kind': 'ValidatingAdmissionPolicy',
              'metadata': {'name': 'envtest-pause'}, 'spec': {'failurePolicy': 'Fail',
              'matchConstraints': {'resourceRules': [{'apiGroups': [''], 'apiVersions': ['v1'],
                                                       'operations': ['CREATE'], 'resources': ['configmaps']}]},
              'validations': [{'expression': f'object.metadata.name != "{paused_name}"', 'message': 'envtest pause'}]}}
    binding = {'apiVersion': policy['apiVersion'], 'kind': 'ValidatingAdmissionPolicyBinding',
               'metadata': policy['metadata'], 'spec': {'policyName': 'envtest-pause', 'validationActions': ['Deny']}}
    for document in (policy, binding):
        kubectl('create', '-f', '-', body=json.dumps(document))

    def wait_for_policy(deny):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            probe = kubectl('-n', 'default', 'create', 'configmap', paused_name, '--dry-run=server', check=False)
            if (deny and probe.returncode and 'envtest pause' in probe.stderr) or (not deny and not probe.returncode):
                return
            time.sleep(0.1)
        raise TimeoutError('test admission-policy propagation')

    wait_for_policy(True)
    partial = phase('admission_denied', primary, RuntimeError, 'creating', 'kubectl')
    require(0 < len(partial['uids']) < 82 and partial['pending'] == 'configmap/' + paused_name,
            'missing partial create evidence')
    require(not kubectl('-n', namespace, 'get', partial['pending'], '--ignore-not-found', '-o', 'name').stdout,
            'denied object exists')
    for document in (binding, policy):
        kubectl('delete', document['kind'], document['metadata']['name'])
    wait_for_policy(False)
    timeout = ('waiting for deployments', 'application rollout incomplete')
    first = phase('first_install', primary, TimeoutError, *timeout)
    require(first['owner'] == partial['owner'] and partial['uids'].items() <= first['uids'].items()
            and first['pending'] is None, 'partial installation was not resumed')
    inventory = {f'namespace/{namespace}': json.loads(kubectl('get', 'namespace', namespace, '-o', 'json').stdout)['metadata']['uid']}
    counts = {}
    for kind in ('ConfigMap', 'Deployment', 'Service'):
        response = json.loads(kubectl('-n', namespace, 'get', kind, '-l', f'{app.OWNER}={first["owner"]}', '-o', 'json').stdout)
        counts[kind] = len(response['items'])
        for row in response['items']:
            inventory[f'{kind.lower()}/{row["metadata"]["name"]}'] = row['metadata']['uid']
    require(counts == dict.fromkeys(('ConfigMap', 'Deployment', 'Service'), 27), '81 admitted objects required')
    require(first['uids'] == inventory, 'server inventory differs from journal')
    for resource in ('nodes', 'pods'):
        require(not json.loads(kubectl('get', resource, '-A', '-o', 'json').stdout)['items'], 'expected no ' + resource)
    record('admission', {**counts, 'Namespace': 1, 'nodes': 0, 'pods': 0})
    second = phase('owned_restart', primary, TimeoutError, *timeout)
    require(first['owner'] == second['owner'] and inventory == second['uids'], 'restart rebound UIDs')
    rejected = phase('foreign_install', foreign, ValueError, 'creating', 'did not create or reserve')
    require(not rejected['uids'] and rejected['owner'] != first['owner'], 'foreign installer adopted the namespace')
    key = next(ref for ref in inventory if ref.startswith('configmap/'))
    previous = json.loads(kubectl('-n', namespace, 'get', key, '-o', 'json').stdout)
    kubectl('-n', namespace, 'patch', key, '--type=merge', '-p', '{"data":{"envtest-canary":"changed"}}')
    drift = phase('owned_data_changed', primary, ValueError, 'creating', 'specification changed')
    require(drift['specs'] == first['specs'] and drift['uids'] == inventory, 'drift overwrote evidence')
    replaced = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'data': previous.get('data', {}),
                'metadata': {name: previous['metadata'][name] for name in ('name', 'labels', 'annotations')}}
    kubectl('-n', namespace, 'delete', key)
    new = json.loads(kubectl('-n', namespace, 'create', '-f', '-', '-o', 'json', body=json.dumps(replaced)).stdout)
    require(inventory[key] != new['metadata']['uid'], 'replacement has original UID')
    refused = phase('uid_replacement', primary, ValueError, 'creating', 'replaced')
    require(refused['uids'] == inventory, 'replacement rewrote journal')
    require(json.loads(kubectl('-n', namespace, 'get', key, '-o', 'json').stdout)['metadata']['uid'] == new['metadata']['uid'],
            'replacement overwritten')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ('archive', 'prepared', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--phase-seconds', type=int, default=60, choices=range(10, 301), metavar='10..300')
    args = parser.parse_args()
    require(platform.system() == 'Linux' and platform.machine() == 'aarch64' and os.geteuid() != 0,
            'requires non-root Linux ARM64')
    output = args.output.resolve()
    require(not any((path / '.git').exists() for path in [output, *output.parents]), 'output must be outside Git')
    os.umask(0o077)
    output.mkdir(mode=0o700)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(REPO / 'scripts/portable'))
    import application as app
    prepared = json.loads(args.prepared.read_text())

    def record(phase, values):
        with (output / 'events.jsonl').open('a') as events:
            print(json.dumps({'phase': phase, **values}, sort_keys=True), file=events)
        print(phase, values, flush=True)

    def interrupted(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, interrupted)
    record('source', {'application_sha256': app.sha(REPO / 'scripts/portable/application.py'),
                      'check_sha256': app.sha(Path(__file__)), 'rendered_sha256': prepared['rendered_sha256'],
                      'phase_seconds': args.phase_seconds, 'python': platform.python_version(), 'arch': platform.machine()})
    with tempfile.TemporaryDirectory(dir=output) as temporary, ExitStack() as stack:
        work = Path(temporary)
        binaries = work / 'bin'
        binaries.mkdir()
        extract_binaries(args.archive, binaries)
        os.environ.clear()
        os.environ.update(PATH=f'{binaries}:/usr/bin:/bin', HOME=str(work), TMPDIR=str(work), LANG='C.UTF-8')
        credentials(work)
        kubefile, kubectl = control_plane(stack, work, output)
        record('loopback_ready', {'apiserver': json.loads(kubectl('get', '--raw=/version').stdout)['gitVersion'],
                                  'etcd': subprocess.check_output(['etcd', '--version'], text=True).splitlines()[0],
                                  'archive_sha256': ARCHIVE_SHA256})
        exercise(app, prepared, output, kubefile, kubectl, args.phase_seconds, record)
    record('complete', {'control_plane_stopped': True, 'temporary_credentials_removed': True, 'live_rollout': False})


if __name__ == '__main__':
    main()
