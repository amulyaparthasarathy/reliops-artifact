#!/usr/bin/env python3
"""Trusted two-stage ownership checks. Reads evidence only; never operates cloud."""
import datetime
import copy
import base64
import gzip
import hashlib
import io
import json
import pathlib
import sys
import time
from urllib.parse import urlsplit
import yaml


def require(value, message):
    if not value:
        raise ValueError(message)


def gate_a(plan, read, subscription, tenant, now):
    account, user, aks = read('account'), read('user'), read('aks-before')
    require(account['id'] == subscription and account['tenantId'] == tenant, 'account mismatch')
    require(hashlib.sha256(user['id'].encode()).hexdigest() == plan['user_object_id_sha256'], 'owner mismatch')
    require(aks['name'] == 'withheld-cluster-name.invalid' and aks['location'] == 'withheld-location.invalid'
            and aks['nodeResourceGroup'] == 'withheld-node-resource-group.invalid', 'cluster mismatch')
    require(aks['id'].lower() == f'/subscriptions/{subscription}/resourcegroups/withheld-resource-group.invalid/providers/microsoft.containerservice/managedclusters/withheld-cluster-name.invalid'.lower(), 'resource ID mismatch')
    require(aks['provisioningState'] == 'Succeeded', 'lifecycle operation in progress')
    power = aks['powerState']['code']
    require(power in ('Running', 'Stopped'), 'unknown power')
    require(0 <= now-plan['preflight_epoch'] <= 3600 and 0 <= plan['forecast_usd'] <= 300, 'stale/cost gate')
    for key in ('same_owner_activity_verified', 'no_active_operator_or_experiment',
                'both_rg_inventory_and_locks_verified', 'retail_and_cost_evidence_complete',
                'offline_gate_passed', 'local_shared_session_records_verified'):
        require(plan[key] is True, key)
    require(plan['campaign_seconds'] == 7200 and plan['admissions_seconds'] == 5400, 'campaign limits')
    require(aks['sku'] == {'name': 'Base', 'tier': 'Free'}, 'hosting tier changed')
    pools = aks['agentPoolProfiles']
    require(len(pools) == 1, 'unexpected pool')
    pool = pools[0]
    require(pool['vmSize'] == 'withheld-node-size.invalid' and pool['count'] == 2
            and pool['mode'] == 'System' and pool['osDiskType'] == 'Ephemeral'
            and pool['maxPods'] == 50 and pool['upgradeSettings']['maxSurge'] == '1'
            and not pool.get('enableAutoScaling'), 'hosting changed')
    require(aks['disableLocalAccounts'] and aks['enableRbac'] and aks['aadProfile']['managed'] and aks['aadProfile']['enableAzureRbac'] is False
            and aks['aadProfile']['tenantId'] == tenant, 'identity configuration changed')
    require(aks['networkProfile']['networkPluginMode'] == 'overlay'
            and aks['networkProfile']['networkDataplane'] == 'cilium', 'networking changed')
    events = read('activity-before')
    require(len(events) < 1000, 'activity may be truncated')
    stops = []
    for event in events:
        stamp = datetime.datetime.fromisoformat(event['eventTimestamp'].replace('Z', '+00:00')).timestamp()
        if event.get('resourceType', {}).get('value', '').lower() != 'microsoft.containerservice/managedclusters':
            continue
        claims = event.get('claims', {})
        require(claims.get('http://schemas.microsoft.com/identity/claims/objectidentifier', claims.get('oid')) == user['id'], 'foreign/unknown cluster operator')
        if event['operationName']['value'].lower().endswith('/stop/action') and event['status']['value'] == 'Succeeded':
            stops.append(stamp)
    if power == 'Stopped':
        require(stops and now-max(stops) >= 1800, '30 minutes since actual completed stop required')
    else:
        require(plan.get('running_session_owned') is True and plan.get('running_session_id') == plan['session'], 'running session not positively attributed')
    return {'gate': 'A', 'passed': True, 'power': power, 'gate_b': 'deferred-until-running'}


def verify_system_releases(releases, resources):
    """Recognize only the observed AKS overlay metadata release; never adopt it."""
    manifests = []
    for release in releases:
        name = 'aks-managed-overlay-upgrade-data'
        require(release['name'] == name and release['namespace'] == 'kube-system'
                and release['status'] == 'deployed', 'unknown Helm release requires review')
        secrets = [r for r in resources if r['kind'] == 'Secret'
                   and r['metadata'].get('namespace') == 'kube-system'
                   and r.get('type') == 'helm.sh/release.v1'
                   and r['metadata'].get('labels', {}).get('name') == name
                   and r['metadata']['labels'].get('owner') == 'helm'
                   and r['metadata']['labels'].get('status') == 'deployed'
                   and r['metadata']['labels'].get('version') == str(release['revision'])]
        require(len(secrets) == 1, 'incomplete/ambiguous system Helm ownership')
        encoded = secrets[0]['data']['release']
        require(len(encoded) <= 2_000_000, 'oversize Helm evidence')
        compressed = base64.b64decode(base64.b64decode(encoded, validate=True), validate=True)
        with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
            raw = stream.read(2_000_001)
        require(len(raw) <= 2_000_000, 'oversize Helm manifest')
        record = json.loads(raw)
        require(record['name'] == name and record['namespace'] == 'kube-system'
                and record['version'] == int(release['revision'])
                and record['info']['status'] == 'deployed', 'Helm release identity mismatch')
        docs = list(yaml.safe_load_all(record['manifest']))
        require(len(docs) == 1, 'unexpected system release manifest')
        obj = docs[0]; meta = obj['metadata']
        require(obj['kind'] == 'ConfigMap' and meta['name'] == 'overlay-upgrade-data'
                and meta['namespace'] == 'kube-system'
                and meta['labels']['k8s-app'] == 'overlay-upgrade'
                and meta['labels']['helm.toolkit.fluxcd.io/name'] == 'overlay-upgrade-data-adapter-helmrelease',
                'unexpected system release contents')
        actual = [r for r in resources if r['kind'] == 'ConfigMap'
                  and r['metadata'].get('namespace') == 'kube-system'
                  and r['metadata']['name'] == meta['name']]
        require(len(actual) == 1, 'missing system release object')
        current = actual[0]; labels = current['metadata'].get('labels', {})
        annotations = current['metadata'].get('annotations', {})
        require(current['metadata'].get('uid') and labels.get('app.kubernetes.io/managed-by') == 'Helm'
                and all(labels.get(k) == v for k, v in meta['labels'].items())
                and annotations.get('meta.helm.sh/release-name') == name
                and annotations.get('meta.helm.sh/release-namespace') == 'kube-system'
                and current.get('data') == obj.get('data'), 'system release ownership/content mismatch')
        manifests.append({'name': name, 'revision': release['revision'],
                          'manifest_sha256': hashlib.sha256(record['manifest'].encode()).hexdigest(),
                          'secret_uid': secrets[0]['metadata']['uid'], 'configmap_uid': current['metadata']['uid']})
    require(len(manifests) <= 1, 'duplicate system release')
    return manifests


SYSTEM_SNAPSHOT = 'system-helm-adjacent-snapshot-v1'


def verify_system_snapshot(releases, resources):
    """Prospective read join, never a replacement historical Helm-list receipt.

    Permit only one forward revision with byte-identical rendered manifest and
    chart. Both release records must be present in the later resource snapshot;
    the original content/ownership reader still checks the deployed object.
    """
    require(len(releases) <= 1, 'duplicate system release')
    if not releases:
        return verify_system_releases(releases, resources)
    release = releases[0]
    name = 'aks-managed-overlay-upgrade-data'
    require(release['name'] == name and release['namespace'] == 'kube-system'
            and release['status'] == 'deployed', 'unknown Helm release requires review')
    secrets = [r for r in resources if r['kind'] == 'Secret'
               and r['metadata'].get('namespace') == 'kube-system'
               and r.get('type') == 'helm.sh/release.v1'
               and r['metadata'].get('labels', {}).get('name') == name
               and r['metadata']['labels'].get('owner') == 'helm']
    deployed = [r for r in secrets if r['metadata']['labels'].get('status') == 'deployed']
    require(len(deployed) == 1, 'incomplete/ambiguous system Helm ownership')
    current = deployed[0]
    listed = str(release['revision'])
    revision = current['metadata']['labels']['version']
    if revision == listed:
        return verify_system_releases(releases, resources)
    require(listed.isdecimal() and revision.isdecimal() and int(revision) == int(listed) + 1,
            'system Helm snapshot is not one forward revision')
    previous = [r for r in secrets if r['metadata']['labels'].get('version') == listed]
    require(len(previous) == 1 and previous[0]['metadata']['labels'].get('status') == 'superseded'
            and len([r for r in secrets if r['metadata']['labels'].get('version') == revision]) == 1,
            'missing/ambiguous superseded system Helm record')
    previous = previous[0]
    require(previous['metadata'].get('uid') and current['metadata'].get('uid')
            and previous['metadata']['uid'] != current['metadata']['uid'], 'system Helm record identity')

    def decode(secret, expected_revision, status):
        encoded = secret['data']['release']
        require(len(encoded) <= 2_000_000, 'oversize Helm evidence')
        compressed = base64.b64decode(base64.b64decode(encoded, validate=True), validate=True)
        with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
            raw = stream.read(2_000_001)
        require(len(raw) <= 2_000_000, 'oversize Helm manifest')
        record = json.loads(raw)
        require(record['name'] == name and record['namespace'] == 'kube-system'
                and record['version'] == int(expected_revision) and record['info']['status'] == status,
                'Helm release identity mismatch')
        chart = record.get('chart')
        metadata = chart.get('metadata') if isinstance(chart, dict) else None
        templates = chart.get('templates') if isinstance(chart, dict) else None
        require(isinstance(metadata, dict) and all(isinstance(metadata.get(k), str) and metadata[k]
                for k in ('name', 'version', 'apiVersion')) and isinstance(templates, list) and templates
                and all(isinstance(t, dict) and isinstance(t.get('name'), str) and t['name']
                        and isinstance(t.get('data'), str) and t['data'] for t in templates)
                and len({t['name'] for t in templates}) == len(templates), 'incomplete system Helm chart')
        require(isinstance(record.get('manifest'), str) and record['manifest'].strip(),
                'incomplete system Helm manifest')
        return record, hashlib.sha256(raw).hexdigest()

    old, old_hash = decode(previous, listed, 'superseded')
    new, new_hash = decode(current, revision, 'deployed')
    require(old['manifest'] == new['manifest'] and old.get('chart') == new.get('chart'),
            'system Helm snapshot changed rendered contents/chart')
    # This projection is explicitly derived from the later resource record. It
    # is not written back as a Helm-list observation or historical gate receipt.
    projected = copy.deepcopy(release)
    projected['revision'] = revision
    result = verify_system_releases([projected], resources)
    result[0]['snapshot_join'] = {'version': SYSTEM_SNAPSHOT, 'listed_revision': listed,
                                 'superseded_record_sha256': old_hash,
                                 'deployed_record_sha256': new_hash}
    return result


def gate_b(plan, read):
    aks, config = read('aks-running'), read('context')
    require(config['current-context'] == 'withheld-cluster-name.invalid', 'wrong context')
    cluster, = config['clusters']
    server = cluster['cluster']['server']
    require(server.startswith('https://') and not any(ord(c) <= 32 for c in server), 'malformed API URL')
    endpoint = urlsplit(server)
    require(endpoint.scheme == 'https' and endpoint.hostname == aks['fqdn']
            and endpoint.netloc in (aks['fqdn'], aks['fqdn']+':443')
            and endpoint.port in (None, 443) and endpoint.path in ('', '/')
            and not endpoint.username and not endpoint.password and not endpoint.query
            and not endpoint.fragment, 'current FQDN mismatch')
    require(not cluster['cluster'].get('insecure-skip-tls-verify'), 'TLS verification disabled')
    inventories = {name: read(name) for name in ('nodes', 'namespaces-before', 'resources-before', 'system-pods')}
    require(all(not obj.get('metadata', {}).get('continue') for obj in inventories.values()), 'incomplete paginated inventory')
    nodes = inventories['nodes']['items']
    require(len(nodes) == 2 and all(n['metadata']['labels']['kubernetes.io/arch'] == 'amd64'
            and n['metadata']['labels']['node.kubernetes.io/instance-type'] == 'withheld-node-size.invalid'
            and any(c['type'] == 'Ready' and c['status'] == 'True' for c in n['status']['conditions']) for n in nodes), 'expected ready nodes absent')
    namespaces = inventories['namespaces-before']['items']
    system = {'default', 'kube-system', 'kube-public', 'kube-node-lease'}
    retained = plan['retained_namespace_uids']
    require({n['metadata']['name'] for n in namespaces} == system | set(retained), 'missing/unexpected namespace inventory')
    for ns in namespaces:
        meta = ns['metadata']
        require(meta['uid'] and meta['name'] in system | set(retained), 'unknown namespace/session')
        if meta['name'] in retained:
            require(meta['uid'] == retained[meta['name']], 'retained namespace identity changed')
    # System release is inspected, never adopted or modified. App releases fail.
    resources = inventories['resources-before']['items']
    snapshot = plan.get('system_release_snapshot_policy')
    require(snapshot in (None, SYSTEM_SNAPSHOT), 'unknown system release snapshot policy')
    verify_releases = verify_system_snapshot if snapshot == SYSTEM_SNAPSHOT else verify_system_releases
    system_releases = verify_releases(read('releases-before'), resources)
    for row in resources:
        meta = row['metadata']; namespace = meta.get('namespace')
        require(meta.get('uid'), 'resource UID missing')
        if namespace in {'kube-system', 'kube-public', 'kube-node-lease'}:
            continue
        allowed = ((row['kind'] == 'Service' and namespace == 'default' and meta['name'] == 'kubernetes')
                   or (row['kind'] == 'ServiceAccount' and meta['name'] == 'default')
                   or (row['kind'] == 'ConfigMap' and meta['name'] == 'kube-root-ca.crt'))
        require(allowed, 'active non-system resource/lease; no P4 writes')
    pods = inventories['system-pods']['items']
    cilium = [p for p in pods if p['metadata'].get('labels', {}).get('k8s-app') == 'cilium']
    require(len(cilium) == 2 and all(any(c['type'] == 'Ready' and c['status'] == 'True'
            for c in p['status'].get('conditions', [])) for p in cilium), 'Cilium not ready')
    planned = plan['namespaces']
    total = 4
    if 'm2' in plan:
        witnesses = 16
        if plan.get('task_budget', {}).get('version') in ('m2-successor-task-budget-v1','m2-doc-task-budget-v1','m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
            from reliops.experiments.m2_successor_policy import POLICY
            from reliops.agent.m2_policy import SUCCESSOR_POLICY
            if plan['task_budget']['version']=='m2-doc-task-budget-v1':
                from reliops.experiments.m2_doc_policy import POLICY
                from reliops.agent.m2_policy import DOC_POLICY as SUCCESSOR_POLICY
            if plan['task_budget']['version']=='m2-doc-recovery-task-budget-v1':
                from reliops.experiments.m2_recovery_policy import POLICY
                from reliops.agent.m2_policy import DOC_POLICY as SUCCESSOR_POLICY
            if plan['task_budget']['version']=='m2-doc-completion-task-budget-v1':
                from reliops.experiments.m2_completion_policy import POLICY
                from reliops.agent.m2_policy import DOC_POLICY as SUCCESSOR_POLICY
            require(plan['m12']['policy'] == POLICY and
                    plan['shared_a']['policy'] == SUCCESSOR_POLICY and
                    len(plan['campaign_paths']) == 4, 'M2 successor finite policy')
            witnesses = 4
        require(plan['m2']['version']=='m2-development-plan-v1' and
                plan['shared_a']['profile'] in ('m2-six-condition-v1','m2-doc-six-condition-v1') and
                len(planned)==12 and len(plan['witness_namespaces'])==witnesses,'M2 finite slot counts')
        planned=planned+plan['witness_namespaces'];total=12+witnesses
    elif 'm1' in plan:
        require(plan['m1']['version'] == 'm1-target-admission-v1' and len(planned) == 6 and len(plan['witness_namespaces']) == (16 if plan['task_budget']['version']=='m1-m2-task-budget-v2' else 8), 'M1 finite slot counts')
        planned = planned + plan['witness_namespaces']
        total = 6 + len(plan['witness_namespaces'])
    elif 'p7' in plan:
        require(plan['p7']['version'] == 'p7-stage-plan-v1' and
                plan['shared_a']['profile'] == 'p7-no-memory-v1' and
                len(planned) == len(plan['witness_namespaces']) == 4,
                'P7 incident/witness slot count')
        planned = planned + plan['witness_namespaces']
        total = 8
    elif 'shared_a' in plan:
        require(len(planned) == 2 and len(plan['witness_namespaces']) == 2,
                'shared incident/witness slot count')
        planned = planned + plan['witness_namespaces']
    require(len(planned) == total and len(set(planned)) == total
            and not set(planned) & {n['metadata']['name'] for n in namespaces}, 'planned name collision')
    return {'gate': 'B', 'passed': True, 'system_releases': system_releases,
            'namespace_uids': {n['metadata']['name']: n['metadata']['uid'] for n in namespaces}}


if __name__ == '__main__':
    stage, plan_path, root, *identity = sys.argv[1:]
    plan = json.loads(pathlib.Path(plan_path).read_text())
    read = lambda name: json.loads((pathlib.Path(root)/(name+'.json')).read_text())
    result = gate_a(plan, read, *identity, time.time()) if stage == 'A' else gate_b(plan, read)
    print(json.dumps(result, sort_keys=True))
