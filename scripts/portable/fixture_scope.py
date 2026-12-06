"""Ownership and input checks for the trusted disposable fixture only."""

import os
from pathlib import Path

from application import chart_digest, sha, verify_platforms
from reliops.gateway.contract import decode


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'infra/socialnetwork'
KINDS = ('deployments.apps', 'replicasets.apps', 'services', 'pods', 'endpoints',
         'endpointslices.discovery.k8s.io', 'configmaps', 'serviceaccounts',
         'roles.rbac.authorization.k8s.io', 'rolebindings.rbac.authorization.k8s.io',
         'networkpolicies.networking.k8s.io')


def need(condition, message):
    if not condition:
        raise ValueError(message)


def private_dir(path):
    path = Path(path)
    need(path.is_absolute() and path == path.resolve() and path.is_dir() and
         path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o077,
         'private operator-owned nonsymlink directory required')
    return path


def held_installation(record, run_dir):
    run_dir = private_dir(run_dir)
    root = private_dir(run_dir.parent.parent)
    need(run_dir.parent.name == 'runs' and root != ROOT and not root.is_relative_to(ROOT) and
         all(not (item / '.git').exists() for item in (root, *root.parents)), 'invalid run location')
    need(record == decode((root / 'installation.json').read_bytes()) and record['state'] == 'installed',
         'fixture installation record is stale or uninstalled')
    lock = (root / '.installation.lock').stat()
    for line in Path('/proc/locks').read_text().splitlines():
        fields = line.split()
        if len(fields) < 8 or fields[1:5] != ['FLOCK', 'ADVISORY', 'WRITE', str(os.getpid())]:
            continue
        major, minor, inode = fields[5].split(':')
        if (int(major, 16), int(minor, 16), int(inode)) == (
                os.major(lock.st_dev), os.minor(lock.st_dev), lock.st_ino):
            return root
    raise ValueError('enter installation.verified_installation before dispatch')


def checked_pins(record, root):
    app = record['application']
    source = decode((FIXTURE / 'source.lock.json').read_bytes())
    paths = {key: Path(app[key]) for key in ('chart', 'rendered', 'helm')}
    for path in paths.values():
        need(path.is_absolute() and path == path.resolve() and path.is_relative_to(root),
             'prepared fixture path outside selected installation')
    need(app['revision'] == source['revision'] and app['helm_version'] == source['helm'] and
         paths['chart'].is_dir() and chart_digest(paths['chart']) == app['chart_sha256'] and
         sha(paths['rendered']) == app['rendered_sha256'] and sha(paths['helm']) == app['helm_sha256'] and
         all(sha(FIXTURE / (key + '.lock.json')) == app[key + '_lock_sha256'] for key in ('source', 'images')) and
         verify_platforms(decode((FIXTURE / 'images.lock.json').read_bytes())) == app['amd64_pins'],
         'application acquisition receipt mismatch')
    return paths


def owned_inventory(rows, namespace, owner, session, roots, expected):
    accepted = {}
    pending = list(rows)
    while pending:
        remaining = []
        for row in pending:
            meta, kind = row['metadata'], row['kind']
            name, uid = meta['name'], meta['uid']
            key = f'{kind}/{name}'
            need(meta['namespace'] == namespace and uid and key not in accepted and
                 expected.get(key, uid) == uid, 'foreign namespace or replaced object; quarantine')
            if key in roots:
                labels = meta.get('labels', {})
                need(roots[key] == uid and labels.get('reliops-owner') == owner and
                     labels.get('reliops-session') == session, 'created object ownership differs')
            elif kind == 'CiliumEndpoint':
                refs = meta.get('ownerReferences', [])
                need(row.get('apiVersion') == 'cilium.io/v2' and len(refs) == 1 and
                     (refs[0].get('apiVersion'), refs[0].get('kind'), refs[0].get('name')) == ('v1', 'Pod', name),
                     'Cilium endpoint without a unique matching Pod owner')
                if accepted.get('Pod/' + name) != refs[0].get('uid') or not refs[0].get('uid'):
                    remaining.append(row)
                    continue
            elif key not in ('ServiceAccount/default', 'ConfigMap/kube-root-ca.crt'):
                parent = {'ReplicaSet': 'Deployment', 'Pod': 'ReplicaSet',
                          'EndpointSlice': 'Service', 'Endpoints': 'Service'}.get(kind)
                refs = [ref for ref in meta.get('ownerReferences', []) if ref.get('controller') is True]
                if kind == 'Endpoints' and not refs and f'Service/{name}' in accepted and (
                        meta.get('labels', {}).get('endpoints.kubernetes.io/managed-by') == 'endpoint-controller'):
                    pass
                elif not (len(refs) == 1 and refs[0]['kind'] == parent and
                          accepted.get(f"{parent}/{refs[0]['name']}") == refs[0]['uid']):
                    remaining.append(row)
                    continue
            accepted[key] = uid
        need(len(remaining) < len(pending), 'unowned namespace contents; quarantine instead of deletion')
        pending = remaining
    return accepted
