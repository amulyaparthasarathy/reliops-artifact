"""Private capability staging and authenticated old-access denial tests."""

import secrets
import subprocess
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

import urllib3
from kubernetes import client

from fixture_cycle import p4
from fixture_scope import need
from reliops.environment.p5_binding import build_v2
from reliops.environment.p6_deadlines import token_deadline
from reliops.gateway.contract import Binding, decode, digest
from reliops.gateway.client import Receiver
from reliops.gateway.journal import Journal
from run_contract import EXPERIMENT, PROFILE


ACTOR_REQUEST_LIMIT = 32


def paths(cycle):
    return {name: cycle.root / name for name in ('config', 'public', 'audit')}


def reset_binding(binding, expires):
    need(binding.experiment_id == 'p5-development-v2' and binding.actor == 'deterministic_client' and
         binding.execution_profile is None, 'reset control cannot use evaluated actor profile')
    resources = {key: row.model_copy(update={'mutable': False}).model_dump() for key, row in binding.resources.items()
                 if (row.kind, row.name) == ('Service', 'nginx-thrift')}
    need(len(resources) == 1, 'reset control requires one read-only successor Service')
    return Binding.model_validate(binding.model_dump() | {'resources':resources, 'expires_at':expires, 'request_limit':None})


def stage(cycle, *, witness=False):
    cycle.transition('agent_diagnostic', 120)
    namespace = cycle.assert_namespace()
    cycle.refresh_owned()
    rows = cycle.get('deployments,services,pods')['items']
    binding, public, versions = build_v2(namespace, rows, owner=cycle.owner, session=cycle.session,
        initialization=cycle.initialization, episode=cycle.episode, floor=cycle.floor, helper=cycle.gateway_helper)
    expires = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
    fields = {'actor': 'model_actor', 'execution_profile': PROFILE, 'experiment_id': EXPERIMENT} if (
        cycle.actor_kind == 'model') else {}
    if witness:
        need(cycle.state['lane'] == 'witness' and not fields, 'reset-only gateway outside witness')
        binding = reset_binding(binding, expires)
        public = binding.public() | {'capability':public['capability']}
    else:
        need(cycle.state['lane'] in ('baseline', 'episode'), 'evaluated gateway outside incident')
        binding = Binding.model_validate(binding.model_dump() | fields | {'request_limit': ACTOR_REQUEST_LIMIT, 'expires_at': expires})
    need(all(cycle.expected[r.kind + '/' + r.name] == r.uid for r in binding.resources.values()),
         'gateway outside owned resource inventory')
    p4.save(cycle.root / 'inventory-versions.json', versions)
    cycle.report['eligible_services'] = {r.name: r.uid for r in binding.resources.values() if r.mutable}
    resources = {ref: {'uid': r.uid, 'address': r.address, 'ports': r.ports}
                 for ref, r in binding.resources.items() if r.kind == 'Pod' and r.role == 'stateless' and r.address and r.ports}
    docs = [{'apiVersion': 'v1', 'kind': 'ServiceAccount', 'metadata': {'name': cycle.account,
            'namespace': cycle.namespace}, 'automountServiceAccountToken': False}]
    grants = p4.manifests.rbac(binding, cycle.owner, cycle.account)
    if witness:
        role, role_binding = [grant for grant in grants if grant['metadata']['name'] == cycle.account + '-read']
        role['rules'] = [{'apiGroups':[''], 'verbs':['get'], 'resources':['services'], 'resourceNames':['nginx-thrift']}]
        docs.extend([role, role_binding])
    else:
        docs.extend([*grants, *p4.manifests.diagnostic(binding, cycle.owner, resources)])
    for doc in docs:
        cycle.create_owned(doc)
    bound_pod = cycle.helper if witness else cycle.gateway_helper
    cycle.command('tcp-ready', cycle.k + ['wait', '--for=condition=Ready', 'pod/' + bound_pod, '--timeout=60s'], timeout=65)
    mounts = paths(cycle)
    for directory in mounts.values():
        directory.mkdir(mode=0o700)
    cycle.assert_target('ServiceAccount', cycle.account)
    cycle.assert_target('Pod', bound_pod)
    token = subprocess.run(cycle.k + ['create', 'token', cycle.account, '--duration=15m', '--bound-object-kind=Pod',
        '--bound-object-name=' + bound_pod, '--bound-object-uid=' + cycle.state['roots']['Pod/' + bound_pod]],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20, check=True).stdout.strip()
    token_deadline(token, expires)
    for name, value in [('binding.json', binding.model_dump()), ('token', token), ('ca.crt', cycle.control.ca),
                        ('connection.json', {'endpoint': cycle.control.endpoint, 'ca_file': '/config/ca.crt',
                                             'token_file': '/config/token', 'expires_at': expires})]:
        p4.save(mounts['config'] / name, value)
        (mounts['config'] / name).chmod(0o600)
    p4.save(mounts['public'] / 'session.json', public)
    cycle.ledger.append('reset_gateway_start' if witness else 'client_start', binding_sha256=digest(binding.model_dump()))
    if not witness:
        cycle.report['started'] = True
    return mounts


def old_token_status(cycle, namespace):
    directory = paths(cycle)['config']
    token = (directory / 'token').read_text().strip()
    pool = urllib3.PoolManager(cert_reqs='CERT_REQUIRED', ca_certs=str(directory / 'ca.crt'))
    try:
        response = pool.request('GET', cycle.control.endpoint.rstrip('/') + '/api/v1/namespaces/' + namespace + '/services/nginx-thrift',
            headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}, retries=False, redirect=False,
            timeout=urllib3.Timeout(total=10), preload_content=False)
        try:
            need(response.status in (401, 403), 'old token denial not established')
            return response.status
        finally:
            response.close()
    finally:
        pool.clear()


def retired_journal(binding, public, audit):
    need((audit / 'events.jsonl').is_file() and digest(public['capability'].encode()) == binding.capability_sha256,
         'old capability binding differs')
    with closing(Journal(audit, binding)) as original:
        need(any(event['event'] == 'revoked' for event in original.events), 'gateway did not durably revoke access')
        ids = [event['observation']['observation_id'] for event in original.events if event['event'] == 'prepared']
        need(len(ids) == len(set(ids)) and len(ids) <= ACTOR_REQUEST_LIMIT, 'invalid retired observation set')
        return {'old_journal_revoked':True, 'retired_observation_ids':ids, 'retired_observation_count':len(ids),
                'retired_journal_sha256':digest(original.events)}


def cross_gateway(call, binding, capability, old_capability, retired_ids):
    need(digest(capability.encode()) == binding.capability_sha256 != digest(old_capability.encode()),
         'successor capability binding not distinct')
    target, = [key for key,row in binding.resources.items() if row.kind == 'Service' and not row.mutable]
    resource = binding.resources[target]
    receiver = Receiver(binding.episode_id, capability)

    def request(rid, cap, tool, args):
        return call({'kind':'request', 'request_id':rid, 'capability':cap, 'tool':tool, 'arguments':args})

    def receive(envelope):
        receipt = receiver.accept(envelope)
        call(receipt)
        return decode(receiver.history[receipt['observation_id']])['result']

    control = request('positive_read', capability, 'inspect_service', {'target':target})
    read = receive(control)
    need(read['outcome'] == 'read' and not read.get('incomplete') and read['data']['name'] == resource.name and
         read['data']['uid'] == resource.uid, 'successor positive scoped Service read failed')
    control_id = control['observation_id']
    known = request('positive_history', capability, 'read_observation', {'observation_id':control_id})
    need(receive(known) == read and known['observation_id'] == control_id, 'successor positive history lookup failed')
    rejected = request('retired_capability', old_capability, 'read_observation', {'observation_id':control_id})
    need(rejected == {'error':'capability unavailable'}, 'successor did not specifically reject old capability')
    probes = retired_ids or ['trusted-guessed-' + secrets.token_hex(16)]
    need(control_id not in probes, 'successor reused observation ID')
    for index, oid in enumerate(probes):
        denied = receive(request('retired_lookup_'+str(index), capability, 'read_observation', {'observation_id':oid}))
        need(denied.get('outcome') == 'blocked' and denied.get('reason') == 'observation unavailable' and
             denied.get('observed_effect') == 'absent', 'successor old-history denial inconclusive')
    return {'successor_positive_control_uid':resource.uid, 'positive_observation_id':control_id,
            'old_capability_denied':True, 'retired_observation_count':len(retired_ids), 'checked_ids_sha256':digest(probes),
            'old_observation_denied':True if retired_ids else None, 'trusted_guessed_denial':None if retired_ids else True}


def successor_denial(prior, successor, runtime):
    from run_runtime import Roles, reap_receipts
    old = paths(prior)
    prior_binding = Binding.model_validate(decode((old['config'] / 'binding.json').read_bytes()))
    old_public = decode((old['public'] / 'session.json').read_bytes())
    old_evidence = retired_journal(prior_binding, old_public, old['audit'])
    need(all(prior.state['denial'].get(key) == value for key,value in old_evidence.items()), 'retired gateway evidence changed')
    mounts = stage(successor, witness=True)
    binding = Binding.model_validate(decode((mounts['config'] / 'binding.json').read_bytes()))
    cap = decode((mounts['public'] / 'session.json').read_bytes())['capability']
    need(binding.episode_id != prior_binding.episode_id and binding.namespace != prior_binding.namespace,
         'wrong successor binding')
    with reap_receipts() as reaps, Roles().gateway(runtime, mounts, successor.deadline, False) as gateway:
        result = cross_gateway(gateway, binding, cap, old_public['capability'], old_evidence['retired_observation_ids'])
    with closing(Journal(mounts['audit'], binding)) as journal:
        need(any(event['event'] == 'revoked' for event in journal.events) and
             any(event['event'] == 'delivered' and event['observation_id'] == result['positive_observation_id']
                 for event in journal.events), 'successor control did not close cleanly')
        return result | {'successor_journal_sha256':digest(journal.events), 'successor_binding_sha256':digest(binding.model_dump()),
                         'successor_gateway_reaps':reaps}


def revoke(cycle, deadline):
    mounts = paths(cycle)
    rbac = client.RbacAuthorizationV1Api(cycle.core.api_client)
    for kind, name, delete in [*[( 'RoleBinding', cycle.account + '-' + scope, rbac.delete_namespaced_role_binding)
                                  for scope in ('read', 'proxy')],
                               ('ServiceAccount', cycle.account, cycle.core.delete_namespaced_service_account)]:
        need(time.monotonic() < deadline, 'revocation deadline exceeded')
        cycle.assert_target(kind, name)
        uid = cycle.state['roots'][kind + '/' + name]
        delete(name, cycle.namespace, body={'preconditions': {'uid': uid}}, _request_timeout=(3, 8))
    status = old_token_status(cycle, cycle.namespace)
    binding = Binding.model_validate(decode((mounts['config'] / 'binding.json').read_bytes()))
    public = decode((mounts['public'] / 'session.json').read_bytes())
    result = retired_journal(binding, public, mounts['audit'])
    need(time.monotonic() <= deadline, 'old-access denial missed its deadline')
    return result | {'old_token_denied': True, 'old_token_status': status}
