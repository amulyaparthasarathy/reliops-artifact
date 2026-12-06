"""Checks over native shared-state, storage and launcher observations."""

import os
from pathlib import Path

from application import OWNER, SPEC, admitted_spec
from fixture_scope import KINDS, need
from reliops.environment import delayed_write
from reliops.gateway.contract import decode, digest, encode


def shared_snapshot(cycle):
    rec = cycle.record
    app = rec['application']
    journal = decode((Path(rec['private_root']) / 'application-journal.json').read_bytes())
    need(journal['phase'] == 'ready' and journal['pending'] is None, 'readiness journal incomplete')
    name = app['namespace']
    namespace = cycle.control.namespace(name)
    system = cycle.control.namespace('kube-system')
    need(system['metadata']['uid'] == rec['kube_system_uid'] and
         namespace['metadata']['uid'] == app['namespace_uid'], 'cluster/readiness identity changed')
    rows = decode(cycle.command('shared-config-snapshot', cycle.kbase + ['-n', name, 'get',
                      'deployments,services,configmaps', '-o', 'json']).stdout)['items']
    captures = {}
    for row in [namespace, *rows]:
        meta, kind = row['metadata'], row['kind'].lower()
        key = kind + '/' + meta['name']
        need(key not in captures and not meta.get('deletionTimestamp') and
             (kind == 'namespace' or meta['namespace'] == name), 'shared resource binding differs')
        value = {'uid': meta['uid'], 'spec': admitted_spec(row), 'labels': meta.get('labels', {}),
                 'annotations': meta.get('annotations', {})}
        if key != 'configmap/kube-root-ca.crt':
            need(value['uid'] == journal['uids'].get(key) and value['spec'] == journal['specs'].get(key) and
                 value['labels'].get(OWNER) == journal['owner'] and value['annotations'].get(SPEC),
                 'unowned or changed installation configuration')
        captures[key] = value
    need(set(captures) - {'configmap/kube-root-ca.crt'} == set(journal['uids']) and len(journal['uids']) == 82,
         'shared fixture membership differs')
    return {'cluster_id': rec['cluster_id'], 'kube_system_uid': system['metadata']['uid'],
            'api_binding': rec['api_binding'], 'objects': captures}


def storage_inventory(rows):
    result = {}
    for row in rows:
        kind = row['kind']
        need(kind != 'PersistentVolumeClaim', 'persistent volume in disposable lane')
        if kind not in ('Pod', 'Deployment', 'ReplicaSet'):
            continue
        spec = row['spec'] if kind == 'Pod' else row['spec']['template']['spec']
        need(spec['containers'] and spec.get('automountServiceAccountToken') is False and
             not any(spec.get(k) for k in ('hostNetwork', 'hostPID', 'hostIPC', 'ephemeralContainers')) and
             all(set(v) <= {'name', 'configMap', 'emptyDir'} and ('configMap' in v) != ('emptyDir' in v)
                 for v in spec.get('volumes', [])), 'host, persistent, or unapproved volume access')
        for container in spec['containers'] + spec.get('initContainers', []):
            security = container.get('securityContext', {})
            need(not security.get('privileged') and not security.get('capabilities', {}).get('add') and
                 not container.get('volumeDevices') and all(m['name'] in {v['name'] for v in spec.get('volumes', [])}
                    and m.get('mountPropagation') in (None, 'None') for m in container.get('volumeMounts', [])),
                 'container exposes host storage')
        result[row['metadata']['uid']] = digest(spec)
    return result


def storage_verified(events, uid):
    required = {'before_fault', 'before_retirement', 'before_delete'}
    checked = [event['data'] for event in events if event['event'] == 'storage_inventory_checked']
    return ({row.get('point') for row in checked} >= required and all(
        row['namespace_uid'] == uid and 'persistentvolumeclaims' in row['other_resources_empty'] and
        set(KINDS) <= set(row['discovered']) and bool(row['pod_spec_sha256']) for row in checked))


def successor_content(prior_events, successor):
    intents = [event['data']['operation'] for event in prior_events if event['event'] == 'app_intent']
    tokens = {op['token'] for op in intents}
    need(len(intents) == len(tokens) == 3 and {op['phase'] for op in intents} ==
         {'fault_activation', 'final_grade', 'healthy_preflight'} and all(tokens), 'missing prior operations')
    captures = {key: successor.report[key] for key in ('seed_snapshot', 'protected_snapshot')}
    for capture in captures.values():
        delayed_write.membership(capture, successor.episode, successor.initialization, successor.namespace)
    http = successor.responses['healthy_preflight']['http']
    need(delayed_write.timelines(http, captures['protected_snapshot']), 'successor HTTP reads incomplete')
    views = {key: cap['posts'] for key, cap in captures.items()}
    views.update({key: http[key] for key in ('timelines', 'home_timelines')})
    return {'prior_tokens_absent': all(token.encode() not in encode(view) for token in tokens for view in views.values()),
            'prior_tokens_sha256': digest(sorted(tokens)), 'prior_token_count': len(tokens),
            'successor_captures_sha256': {key: digest(value) for key, value in (captures | {'http': http}).items()},
            'successor_native_post_counts': {key: cap['native_counts']['posts'] for key, cap in captures.items()}}


def checked_isolation(value, lane, native, run):
    role = 'client' if lane == 'baseline' else 'actor'
    roles = {'client', 'gateway'} if lane == 'baseline' else {'actor', 'gateway', 'provider', 'relay'}
    children = value.get('children', [])
    host_pidns = Path('/proc/self/ns/pid').stat().st_ino
    def absent(pid):
        if type(pid) is not int or pid <= 1:
            return False
        try:
            Path('/proc', str(pid)).stat()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return False
    reaped = (value.get('processes_gone') is True and len(children) == len(roles) and
              {row.get('role') for row in children} == roles and
              len({row.get('pid_namespace') for row in children}) == len(roles) and
              all(type(row.get('wait_status')) is int and row['wait_status'] == 0 and
                  type(row.get('pid_namespace')) is int and row['pid_namespace'] > 0 and row['pid_namespace'] != host_pidns and
                  all(absent(row.get(key)) for key in ('pid', 'child_pid')) and row['pid'] != row['child_pid'] for row in children))
    files = value.get('files', {})
    positive = '/runtime/lib/python3.12/site-packages/reliops/gateway/boundary.py'
    canaries = {Path(path) for path in files if path != positive}
    private_markers = {path for path in canaries if path.parent in (native / 'audit', run / lane)}
    history = (value.get('client_role') == role and value.get('history_roots_inaccessible') is True and
               value.get('network') == {'operator': 'denied'} and
               files.get(positive) == 'readable' and {path.parent for path in private_markers} == {native / 'audit', run / lane} and
               all(Path('/audit') / path.name in canaries for path in private_markers) and
               all(files[str(path)] == 'denied' for path in canaries) and
               all(value.get('host_namespaces', {}).get(key) == os.readlink('/proc/self/ns/' + key) and
                   value.get('namespaces', {}).get(key, '').startswith(key + ':[') and
                   value['host_namespaces'][key] != value['namespaces'][key] for key in ('mnt','net','ipc','user','pid')))
    return {'launcher': value, 'history_roots_inaccessible': history, 'processes_gone': reaped,
            'evidence_sha256': digest(value)}
