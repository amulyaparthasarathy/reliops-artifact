"""Acquire the pinned application and install its checked render, create-only."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time

import yaml


NAMESPACE = 'reliops-socialnetwork-dev'
OWNER = 'reliops.org/install-owner'
SPEC = 'reliops.org/render-sha256'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def chart_digest(chart):
    entries = []
    for path in sorted(chart.rglob('*')):
        if path.is_symlink():
            raise ValueError('symlink in prepared chart')
        if path.is_file():
            entries.append(sha(path) + '  ' + str(path.relative_to(chart)))
    return hashlib.sha256(('\n'.join(entries) + '\n').encode()).hexdigest()


def persist(path, value):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as handle:
        json.dump(value, handle, sort_keys=True, indent=2)
        handle.write('\n')
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(handle.name, path)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def invoke(argv, deadline, *, env=None, body=None):
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise TimeoutError('application deadline exhausted')
    process = subprocess.Popen(argv, env=env, start_new_session=True, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        output, _ = process.communicate(body, timeout=timeout)
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        raise
    if process.returncode:
        raise RuntimeError(f'{Path(argv[0]).name} {Path(argv[1]).name}: exit {process.returncode}')
    return output


def verify_platforms(images):
    pins = {}
    for item in images['images']:
        child = item['amd64_digest']
        if (item['config_platform'] != {'architecture': 'amd64', 'os': 'linux'} or item['metadata_status'] != 'passed'
                or not re.fullmatch(r'sha256:[0-9a-f]{64}', child)
                or not re.fullmatch(r'sha256:[0-9a-f]{64}', item['resolved_digest'])
                or not item['effective'].endswith('@' + item['resolved_digest'])
                or {'architecture': 'amd64', 'os': 'linux'} not in item['platforms']):
            raise ValueError('invalid Linux AMD64 image lock')
        pins[item['effective']] = child
    if len(pins) != 9:
        raise ValueError('expected nine distinct pinned images')
    return pins


def prepare_application(repo, private_root, deadline):
    fixture = repo / 'infra/socialnetwork'
    source = json.loads((fixture / 'source.lock.json').read_text())
    images = verify_platforms(json.loads((fixture / 'images.lock.json').read_text()))
    work = Path(tempfile.mkdtemp(prefix='acquired-', dir=private_root))
    home = work / 'home'
    home.mkdir(mode=0o700)
    env = {key: value for key, value in os.environ.items() if key in (
        'PATH', 'HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy', 'NO_PROXY', 'no_proxy',
        'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE')}
    helm = work / 'bin/helm'
    env.update(HOME=str(home), TMPDIR=str(work), LANG='C.UTF-8', GIT_TERMINAL_PROMPT='0',
               GIT_CONFIG_NOSYSTEM='1', P2_PYTHON=sys.executable, P2_HELM=str(helm))
    checkout = work / 'upstream'
    invoke(['bash', str(fixture / 'install-helm.sh'), str(helm.parent)], deadline, env=env)
    invoke(['bash', str(fixture / 'prepare.sh'), str(checkout), str(work / 'render')], deadline, env=env)
    chart = checkout / source['chart_path']
    rendered = work / 'render/rendered.yaml'
    result = dict(chart=str(chart), chart_sha256=chart_digest(chart), rendered=str(rendered),
                  rendered_sha256=sha(rendered), helm=str(helm), helm_sha256=sha(helm),
                  helm_version=source['helm'], revision=source['revision'], amd64_pins=images,
                  source_lock_sha256=sha(fixture / 'source.lock.json'),
                  images_lock_sha256=sha(fixture / 'images.lock.json'))
    persist(work / 'prepared.json', result)
    return result


def checked_metadata(live, owner, expected_spec, uid):
    meta = live['metadata']
    if (meta.get('labels', {}).get(OWNER) != owner or not meta.get('uid')
            or meta.get('deletionTimestamp') or (uid and uid != meta['uid'])
            or (expected_spec and meta.get('annotations', {}).get(SPEC) != expected_spec)):
        raise ValueError('foreign, replaced, deleting or differently rendered installation object')
    return meta['uid']


def admitted_spec(live):
    contents = {key: live[key] for key in ('spec', 'data', 'binaryData', 'immutable') if key in live}
    return hashlib.sha256(json.dumps(contents, sort_keys=True).encode()).hexdigest()


def check_admitted_images(intended, live):
    if intended['kind'] not in ('Deployment', 'Pod'):
        return
    def images(document):
        spec = document['spec'] if document['kind'] == 'Pod' else document['spec']['template']['spec']
        return sorted((group, container['name'], container['image'], container['imagePullPolicy'])
                      for group in ('containers', 'initContainers', 'ephemeralContainers') for container in spec.get(group, []))
    if images(intended) != images(live):
        raise ValueError('admitted container inventory differs from pinned workload')


def rolled_out(row):
    status = row.get('status', {})
    return (row['spec']['replicas'] == 1 and status.get('availableReplicas') == 1
            and status.get('updatedReplicas') == 1 and status.get('observedGeneration') == row['metadata']['generation'])


def verify_installed(repo, private_root, kubeconfig, deadline, receipt):
    """Recheck an installed record against live objects, without creation or journal edits."""
    state = json.loads((private_root / 'application-journal.json').read_bytes())
    expected = state['uids']
    pins = state['prepared']
    fixture = repo / 'infra/socialnetwork'
    if (state['phase'] != 'ready' or state['pending'] is not None or len(expected) != 82
            or expected.keys() != state['specs'].keys() or receipt != dict(pins, namespace=NAMESPACE,
                namespace_uid=expected['namespace/' + NAMESPACE], ready_deployments=27)
            or any(sha(fixture / (key + '.lock.json')) != pins[key + '_lock_sha256'] for key in ('source', 'images'))):
        raise ValueError('application receipt and ready journal do not match')
    command = ['kubectl', '--kubeconfig', str(kubeconfig), '--request-timeout=30s']
    namespace = json.loads(invoke([*command, 'get', 'namespace', NAMESPACE, '-o', 'json'], deadline))
    scoped = json.loads(invoke([*command, '-n', NAMESPACE, 'get', 'deployments,services,configmaps', '-o', 'json'], deadline))
    seen = set()
    for row in [namespace, *scoped['items']]:
        kind, meta = row['kind'], row['metadata']
        ref = kind.lower() + '/' + meta['name']
        if row is not namespace and meta.get('namespace') != NAMESPACE:
            raise ValueError('unexpected namespace in application response')
        if ref == 'configmap/kube-root-ca.crt':
            continue
        if ref not in expected or ref in seen:
            raise ValueError('unexpected installation inventory')
        checked_metadata(row, state['owner'], None, expected[ref])
        if admitted_spec(row) != state['specs'][ref] or (kind == 'Deployment' and not rolled_out(row)):
            raise ValueError('installed application changed or is not ready: ' + ref)
        seen.add(ref)
    if seen != expected.keys() or sum(ref.startswith('deployment/') for ref in seen) != 27:
        raise ValueError('installed application object missing')


def install_application(repo, private_root, kubeconfig, deadline):
    """Caller serializes operations and verifies the AKS/kubeconfig identity first."""
    journal = private_root / 'application-journal.json'
    if journal.exists():
        state = json.loads(journal.read_text())
    else:
        state = {'owner': secrets.token_hex(16), 'uids': {}, 'specs': {}, 'pending': None, 'phase': 'acquiring'}
        persist(journal, state)
    owner = state['owner']
    fixture = repo / 'infra/socialnetwork'
    try:
        if 'prepared' not in state:
            state['prepared'] = prepare_application(repo, private_root, deadline)
            persist(journal, state)
        pins = state['prepared']
        if (chart_digest(Path(pins['chart'])) != pins['chart_sha256']
                or sha(Path(pins['helm'])) != pins['helm_sha256']
                or sha(Path(pins['rendered'])) != pins['rendered_sha256']
                or sha(fixture / 'images.lock.json') != pins['images_lock_sha256']
                or sha(fixture / 'source.lock.json') != pins['source_lock_sha256']):
            raise ValueError('prepared bundle changed; preserve the installation journal')

        def kubectl(*args, body=None):
            return invoke(['kubectl', '--kubeconfig', str(kubeconfig), '--request-timeout=30s', *args],
                          deadline, body=body)

        namespace = yaml.safe_load((fixture / 'namespace.yaml').read_text())
        objects = [namespace, *filter(None, yaml.safe_load_all(Path(pins['rendered']).read_text()))]
        state['phase'] = 'creating'
        persist(journal, state)
        for document in objects:
            meta = document['metadata']
            ref = document['kind'].lower() + '/' + meta['name']
            expected_spec = hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()
            meta.setdefault('labels', {})[OWNER] = owner
            meta.setdefault('annotations', {})[SPEC] = expected_spec
            scope = [] if document['kind'] == 'Namespace' else ['--namespace', NAMESPACE]
            if scope:
                active = json.loads(kubectl('get', 'namespace', NAMESPACE, '-o', 'json'))
                checked_metadata(active, owner, None, state['uids']['namespace/' + NAMESPACE])
            prior = kubectl(*scope, 'get', ref, '--ignore-not-found', '-o', 'json')
            if prior.strip():
                if ref not in state['uids'] and state['pending'] != ref:
                    raise ValueError('installation did not create or reserve ' + ref)
                live = json.loads(prior)
            else:
                if ref in state['uids']:
                    raise ValueError('previously bound object is missing: ' + ref)
                state['pending'] = ref
                persist(journal, state)
                live = json.loads(kubectl(*scope, 'create', '-f', '-', '-o', 'json', body=json.dumps(document)))
            state['uids'][ref] = checked_metadata(live, owner, expected_spec, state['uids'].get(ref))
            check_admitted_images(document, live)
            actual = admitted_spec(live)
            if ref in state['specs'] and state['specs'][ref] != actual:
                raise ValueError('admitted object specification changed: ' + ref)
            state['specs'][ref] = actual
            if state['pending'] == ref:
                state['pending'] = None
            persist(journal, state)
        state['phase'] = 'waiting for deployments'
        persist(journal, state)
        while time.monotonic() < deadline:
            deployments = json.loads(kubectl('-n', NAMESPACE, 'get', 'deployments', '-l', f'{OWNER}={owner}', '-o', 'json'))['items']
            expected = {key[11:]: uid for key, uid in state['uids'].items() if key.startswith('deployment/')}
            if len(expected) != 27 or {row['metadata']['name']: row['metadata']['uid'] for row in deployments} != expected:
                raise ValueError('readiness inventory differs from installation')
            if any(admitted_spec(row) != state['specs']['deployment/' + row['metadata']['name']] for row in deployments):
                raise ValueError('deployment specification changed during readiness')
            if all(rolled_out(row) for row in deployments):
                state.update(phase='ready', failure=None)
                persist(journal, state)
                return dict(pins, namespace=NAMESPACE, namespace_uid=state['uids']['namespace/' + NAMESPACE],
                            ready_deployments=27)
            time.sleep(min(3, max(0, deadline - time.monotonic())))
        raise TimeoutError('application rollout incomplete')
    except Exception as exc:
        state['failure'] = {'during': state['phase'], 'type': type(exc).__name__}
        persist(journal, state)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Acquire and verify the public chart only; no cluster access.')
    parser.add_argument('output', type=Path, help='new absolute private directory outside any checkout')
    options = parser.parse_args()
    repo = Path(__file__).resolve().parents[2]
    root = options.output
    if not root.is_absolute() or root != root.resolve() or root.is_relative_to(repo) or any((p / '.git').exists() for p in root.parents):
        parser.error('select an absolute, non-symlink path outside version control')
    root.mkdir(mode=0o700)
    print(json.dumps(prepare_application(repo, root, time.monotonic() + 600), indent=2))
