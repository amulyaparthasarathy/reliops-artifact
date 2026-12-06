"""Local-only validation, planning, and durable private records for one installation."""

import contextlib
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid


class Refused(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Refused(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f'duplicate JSON field: {key}')
        result[key] = value
    return result


def fields(value, expected):
    require(isinstance(value, dict) and set(value) == set(expected.split()),
            'expected exactly these fields: ' + expected)


def outside_git(path, repo):
    require(path.is_absolute() and path == path.resolve() and path != Path('/') and
            not path.is_relative_to(repo) and not repo.is_relative_to(path) and
            not any((parent / '.git').exists() for parent in (path, *path.parents)),
            'expected an absolute path outside checkouts without symlinks or traversal')


def read_config(path, repo, operational, synthetic_transport=False):
    if operational:
        outside_git(path.absolute(), repo)
        private_file(path)
    raw = path.read_bytes()
    config = json.loads(raw, object_pairs_hook=unique)
    fields(config, 'installation_id private_root tenant_id subscription_id admin_group_id location '
           'kubernetes_version node_vm_size node_count architecture operator_ipv4_cidr network '
           'operation_seconds session_seconds cleanup_seconds')
    for field in set(config) - {'network', 'node_count', 'operation_seconds', 'session_seconds', 'cleanup_seconds'}:
        require(isinstance(config[field], str), 'expected a string: ' + field)
    for field in ('tenant_id', 'subscription_id', 'admin_group_id'):
        require(str(uuid.UUID(config[field])) == config[field] and uuid.UUID(config[field]).int,
                'expected a nonzero lowercase UUID: ' + field)
    require(len({config[key] for key in ('tenant_id', 'subscription_id', 'admin_group_id')}) == 3,
            'account and admin group IDs must be distinct')
    require(re.fullmatch('[a-z][a-z0-9-]{0,18}[a-z0-9]', config['installation_id']) and
            re.fullmatch('[a-z][a-z0-9]{1,30}', config['location']), 'invalid installation ID or Azure region')
    require(config['architecture'] == 'amd64' and config['node_vm_size'] == 'Standard_D4ads_v6' and
            type(config['node_count']) is int and config['node_count'] == 2 and
            config['kubernetes_version'] == '1.36.5',
            'this path requires two D4ads_v6 linux/amd64 workers and Kubernetes 1.36.5')
    for key, lower, upper in [('session_seconds', 900, 14400), ('operation_seconds', 60, 3600),
                              ('cleanup_seconds', 300, 3600)]:
        require(type(config[key]) is int and lower <= config[key] <= upper, f'{key}: expected {lower}..{upper}')
    require(config['session_seconds'] > config['cleanup_seconds'] + config['operation_seconds'],
            'session must exceed one operation plus the cleanup reserve')
    operator = ipaddress.IPv4Network(config['operator_ipv4_cidr'])
    require(operator.prefixlen == 32 and not operator.network_address.is_multicast and
            (not operational or operator.network_address.is_global or
             (synthetic_transport and operator.subnet_of(ipaddress.IPv4Network('192.0.2.0/24')))),
            'public API route requires one public IPv4 /32')
    network = config['network']
    fields(network, 'vnet_cidr node_cidr pod_cidr service_cidr dns_service_ip')
    require(all(isinstance(item, str) for item in network.values()), 'network values must be strings')
    vnet, node, pod, service = (ipaddress.IPv4Network(network[key]) for key in
                                ('vnet_cidr', 'node_cidr', 'pod_cidr', 'service_cidr'))
    private_blocks = [ipaddress.IPv4Network(item) for item in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')]
    require(all(any(item.subnet_of(block) for block in private_blocks) for item in (vnet, pod, service)) and
            node.subnet_of(vnet) and node.prefixlen <= 27 and pod.prefixlen <= 22 and 16 <= service.prefixlen <= 24 and
            not (vnet.overlaps(pod) or vnet.overlaps(service) or pod.overlaps(service)) and
            not any(item.overlaps(ipaddress.IPv4Network('172.30.0.0/16')) or
                    item.overlaps(ipaddress.IPv4Network('172.31.0.0/16')) for item in (vnet, pod, service)),
            'invalid, reserved, overlapping, or undersized private address ranges')
    dns = ipaddress.IPv4Address(network['dns_service_ip'])
    require(dns in service and service[1] < dns < service.broadcast_address, 'invalid service DNS address')
    outside_git(Path(config['private_root']), repo)
    if operational:
        require(not path.is_relative_to(Path(config['private_root'])), 'keep config separate from new installation root')
    return config, sha(raw)


def private_file(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not (info.st_mode & 0o077) and
            info.st_nlink == 1, f'expected single-link operator-owned private file: {path.name}')


def pins(repo):
    directory = repo / 'infra/socialnetwork'
    raw = (directory / 'images.lock.json').read_bytes()
    images = json.loads(raw)['images']
    require(images and all(item.get('config_platform') == {'os': 'linux', 'architecture': 'amd64'} and
                           item.get('metadata_status') == 'passed' and
                           re.fullmatch('sha256:[0-9a-f]{64}', item.get('amd64_digest', ''))
                           for item in images), 'image lock lacks verified linux/amd64 digests')
    source = (directory / 'source.lock.json').read_bytes()
    return {'images_lock_sha256': sha(raw), 'source_lock_sha256': sha(source),
            'source_revision': json.loads(source)['revision'], 'image_count': len(images)}


def names(config, suffix):
    stem = 'reliops-' + config['installation_id'] + '-' + suffix
    group = 'rg-' + stem
    base = f'/subscriptions/{config["subscription_id"]}/resourceGroups/{group}'
    network = base + '/providers/Microsoft.Network/virtualNetworks/vnet-' + stem
    return {'group': base, 'nodes': base + '-nodes', 'vnet': network, 'subnet': network + '/subnets/nodes',
            'identity': base + '/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-' + stem,
            'cluster': base + '/providers/Microsoft.ContainerService/managedClusters/aks-' + stem}


def write_json(path, data):
    descriptor, filename = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    try:
        with os.fdopen(descriptor, 'w') as output:
            json.dump(data, output, indent=2, allow_nan=False)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.replace(filename, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(filename).unlink(missing_ok=True)


@contextlib.contextmanager
def lock(root, initialize):
    if initialize and not root.exists():
        root.mkdir(mode=0o700)
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            'installation root must be a dedicated operator-owned 0700 directory')
    lockfile = root / '.installation.lock'
    descriptor = os.open(lockfile, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        private_file(lockfile)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not (root / 'installation.json').exists():
            require(initialize and set(root.iterdir()) == {lockfile}, 'refusing nonempty or uninitialized root')
        yield
    finally:
        os.close(descriptor)
