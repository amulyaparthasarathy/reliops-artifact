"""Operator-only lifecycle for one dedicated Azure public-cloud installation."""

import argparse
import base64
import contextlib
from functools import partial
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_config import Refused, lock, names, pins, private_file, read_config, require, sha, write_json


REPO = Path(__file__).resolve().parents[2]
NETWORK_ROLE = '4d97b98b-1d4f-4787-a291-c67834d212e7'
AKS_SERVER = '6dae42f8-4368-4678-94ff-3960e28e3630'
POOL_NAME = 'system'
POOL_TYPE = 'VirtualMachineScaleSets'
MACHINE_API = '2026-03-01'
COMMANDS = ('check', 'plan', 'preflight', 'create', 'ready', 'install', 'status', 'stop', 'remove', 'export')


def source_commit():
    from source_identity import identify
    return identify(REPO)


def run_cli(argv, deadline, *, private_root):
    remaining = deadline - time.monotonic()
    require(remaining > 0, 'operation deadline expired')
    env = {key: os.environ[key] for key in ('PATH', 'HOME', 'AZURE_CONFIG_DIR', 'LANG', 'LC_ALL', 'TMPDIR',
                                             'HTTPS_PROXY', 'NO_PROXY', 'SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE')
           if key in os.environ}
    env.update(AZURE_EXTENSION_USE_DYNAMIC_INSTALL='no', AZURE_CORE_COLLECT_TELEMETRY='no',
               AZURE_CORE_ONLY_SHOW_ERRORS='yes', PYTHONDONTWRITEBYTECODE='1')
    if argv[:3] == ['az', 'aks', 'get-credentials']:
        require(argv.count('--file') == 1 and argv[-1] != '--file', 'expected one credential destination')
        destination = Path(argv[argv.index('--file') + 1])
        require(destination.name == 'user-config' and destination.parent.parent == private_root and
                destination == destination.resolve() and os.pathsep not in str(destination) and
                not os.path.lexists(destination), 'expected a fresh private credential destination')
        info = destination.parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
                'credential destination directory must be private')
        env['KUBECONFIG'] = str(destination)
    with subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=True) as process:
        try:
            output, diagnostics = process.communicate(timeout=remaining)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise
        require(process.returncode == 0, f'{argv[0]} {argv[1]} failed (exit {process.returncode}); inspect target status')
    if argv in (['az', 'aks', 'create', '--help'], ['kubelogin', '--version']):
        return (output or diagnostics).decode()
    return json.loads(output) if output.strip() else None


def same(left, right):
    return isinstance(left, str) and isinstance(right, str) and left.casefold() == right.casefold()


def quota_count(value):
    require((type(value) is int and value >= 0) or (isinstance(value, str) and re.fullmatch('[0-9]+', value)),
            'invalid VM quota count; expected a nonnegative integer')
    return int(value)


def tail(resource):
    return resource.rsplit('/', 1)[1]


def boot_id():
    return str(uuid.UUID(Path('/proc/sys/kernel/random/boot_id').read_text().strip()))


class Installation:
    def __init__(self, config, digest, root, record, transport, deadline):
        self.config, self.digest, self.root = config, digest, root
        self.record, self.call, self.deadline = record, transport, deadline
        self.ids = names(config, record['owner_nonce'][:12])
        self.tags = {'reliops-installation': config['installation_id'], 'reliops-owner': record['owner_nonce']}
        self.group = ['--resource-group', tail(self.ids['group'])]
        self.cluster = [*self.group, '--name', tail(self.ids['cluster'])]

    def save(self):
        write_json(self.root / 'installation.json', self.record)

    def az(self, *args, account=False):
        scope = [] if account else ['--subscription', self.config['subscription_id']]
        return self.call(['az', *args, *scope, '--only-show-errors', '--output', 'json'], self.deadline)

    def account(self):
        value = self.az('account', 'show', account=True)
        operator = value.get('user', {}).get('name')
        require(same(value.get('id'), self.config['subscription_id']) and
                same(value.get('tenantId'), self.config['tenant_id']) and value.get('state') == 'Enabled' and
                value.get('environmentName') == 'AzureCloud' and value.get('user', {}).get('type') == 'user' and
                isinstance(operator, str) and operator,
                'active public-cloud subscription/tenant or identity mismatch; no mutation permitted')
        principal = sha(operator.casefold().encode())
        require(self.record.get('operator_sha256', principal) == principal, 'operator identity changed')
        self.record['operator_sha256'] = principal

    def group_info(self, kind):
        group_id = self.ids[kind]
        exists = self.az('group', 'exists', '--name', tail(group_id))
        require(type(exists) is bool, 'invalid resource-group existence response')
        if not exists:
            return None
        group = self.az('group', 'show', '--name', tail(group_id))
        require(same(group.get('id'), group_id) and same(group.get('location'), self.config['location']),
                'resource group ID/location mismatch')
        return group

    def owned(self, kind, value):
        require(kind in self.record['intents'] and same(value.get('id'), self.ids[kind]) and
                all((value.get('tags') or {}).get(key) == tag for key, tag in self.tags.items()),
                f'{kind}: resource collision, foreign ownership, or no durable creation intent')

    def inventory(self):
        group = self.group_info('group')
        nodes = self.group_info('nodes')
        found = {}
        if group:
            self.owned('group', group)
            found['group'] = group
            for row in self.az('resource', 'list', *self.group):
                kind = next((key for key in ('cluster', 'identity', 'vnet') if same(row.get('id'), self.ids[key])), None)
                require(kind is not None and kind not in found, 'unexpected resource in dedicated group; refusing mutation')
                self.owned(kind, row)
                found[kind] = row
        if nodes:
            require('cluster' in self.record['intents'] and same(nodes.get('managedBy'), self.ids['cluster']),
                    'foreign or unbound AKS node resource group')
            self.managed_inventory(nodes)
            found['nodes'] = nodes
        return found

    def managed_inventory(self, group):
        require(all((group.get('tags') or {}).get(key) == tag for key, tag in self.tags.items()),
                'AKS-managed group missing installation ownership tags')
        inventory = self.az('resource', 'list', '--resource-group', tail(self.ids['nodes']))
        require(len(inventory) <= 32, 'unexpected number of managed resources')
        allowed = {'microsoft.compute/virtualmachinescalesets', 'microsoft.network/networksecuritygroups',
                   'microsoft.network/loadbalancers', 'microsoft.network/publicipaddresses',
                   'microsoft.managedidentity/userassignedidentities'}
        for row in inventory:
            prefix = self.ids['nodes'].lower() + '/providers/' + row['type'].lower() + '/'
            require(row['type'].lower() in allowed and row['id'].lower().startswith(prefix) and
                    re.fullmatch(r'[^/]+', row['id'][len(prefix):]), 'unrecognized resource in AKS-managed group')
            require(all((row.get('tags') or {}).get(key) == tag for key, tag in self.tags.items()),
                    'AKS-managed resource missing installation ownership tags')
        seen = sorted(row['id'].lower() for row in inventory)
        require(len(seen) == len(set(seen)), 'duplicate managed resource ID')
        frozen = self.record.get('bound_managed_resources')
        require(frozen is None or set(seen) <= set(frozen), 'unexpected addition to bound AKS-managed group')
        self.record['managed_inventory'] = seen

    def pool(self, cluster):
        pools = cluster.get('agentPoolProfiles') or []
        require(len(pools) == 1 and pools[0].get('name') == POOL_NAME and pools[0].get('mode') == 'System'
                and pools[0].get('type') == POOL_TYPE, 'expected one explicitly named VMSS system pool')
        return pools[0]

    def pool_instances(self):
        path = self.ids['cluster'] + f'/agentPools/{POOL_NAME}/machines'
        url = 'https://management.azure.com' + path + '?api-version=' + MACHINE_API
        seen_pages, machines, instances = set(), set(), set()
        expected_count = self.config['node_count']
        while True:
            require(url not in seen_pages and len(seen_pages) < expected_count + 1, 'unbounded AKS machine inventory')
            seen_pages.add(url)
            page = self.az('rest', '--method', 'get', '--url', url)
            rows = page.get('value')
            require(isinstance(rows, list) and len(rows) + len(machines) <= expected_count,
                    'unexpected AKS machine count')
            for row in rows:
                machine = row.get('id')
                instance = (row.get('properties') or {}).get('resourceId')
                require(isinstance(machine, str) and re.fullmatch(re.escape(path) + r'/[^/]+', machine, re.I)
                        and isinstance(instance, str) and machine.lower() not in machines and instance.lower() not in instances,
                        'invalid or duplicate AKS machine or underlying instance')
                machines.add(machine.lower())
                instances.add(instance.lower())
            url = page.get('nextLink')
            if url is None:
                break
            require(isinstance(url, str) and len(url) <= 8192 and url.isascii() and
                    all(33 <= ord(char) <= 126 for char in url), 'invalid AKS machine continuation')
            parts = urlsplit(url)
            require(parts.scheme == 'https' and parts.netloc.lower() == 'management.azure.com' and
                    same(parts.path, path) and not parts.fragment and
                    parse_qs(parts.query, keep_blank_values=True).get('api-version') == [MACHINE_API],
                    'AKS machine continuation left the selected pool or API version')
        require(len(instances) == expected_count, 'incomplete AKS machine inventory; inspect allocation')
        return instances

    def bind_managed(self, cluster):
        self.pool(cluster)
        if self.record.get('bound_managed_resources') is not None:
            return
        base = self.ids['nodes'].lower() + '/providers/'
        members = set(self.record['managed_inventory'])
        def member(value, prefix):
            require(isinstance(value, str) and value.lower() in members and value.lower().startswith(base + prefix + '/'),
                    'AKS resource graph references a missing or foreign resource')
            return value.lower()
        expected = set()
        for instance_id in self.pool_instances():
            vmss, sep, instance = instance_id.rpartition('/virtualmachines/')
            require(sep and re.fullmatch(r'[0-9]+', instance), 'machine lacks a scale-set instance ID')
            expected.add(member(vmss, 'microsoft.compute/virtualmachinescalesets'))
        require(len(expected) == 1, 'expected exactly one scale set')
        scale_set_id = next(iter(expected))
        scale_set = self.az('vmss', 'show', '--resource-group', tail(self.ids['nodes']), '--name', tail(scale_set_id),
                            '--query', '{id:id,securityGroups:virtualMachineProfile.networkProfile.'
                            'networkInterfaceConfigurations[].networkSecurityGroup.id}')
        require(isinstance(scale_set, dict) and same(scale_set.get('id'), scale_set_id), 'managed scale set ID mismatch')
        require(isinstance(scale_set.get('securityGroups'), list), 'invalid scale set NIC security groups')
        for security_group in scale_set['securityGroups']:
            expected.add(member(security_group, 'microsoft.network/networksecuritygroups'))
        identities = list((cluster.get('identityProfile') or {}).values()) + [addon['identity'] for addon in
                     (cluster.get('addonProfiles') or {}).values() if addon.get('enabled') and addon.get('identity')]
        for identity in identities:
            expected.add(member(identity['resourceId'], 'microsoft.managedidentity/userassignedidentities'))
        outbound = cluster['networkProfile']['loadBalancerProfile']
        ips = outbound.get('effectiveOutboundIPs', outbound.get('effectiveOutboundIps'))
        require(isinstance(ips, list) and len(ips) == 1, 'expected one bound Standard Load Balancer outbound IP')
        address = member(ips[0]['id'], 'microsoft.network/publicipaddresses')
        expected.add(address)
        frontend = self.az('network', 'public-ip', 'show', '--ids', address, '--query', 'ipConfiguration.id')
        lb, sep, frontend_name = frontend.lower().rpartition('/frontendipconfigurations/')
        require(sep and frontend_name, 'outbound IP does not identify a load balancer frontend')
        expected.add(member(lb, 'microsoft.network/loadbalancers'))
        require(members == expected, 'managed group contains resources not identified by AKS or its infrastructure')
        self.record['bound_managed_resources'] = sorted(expected)
        self.save()

    def details(self, kind):
        command = {'identity': ['identity'], 'vnet': ['network', 'vnet'], 'cluster': ['aks']}[kind]
        value = self.az(*command, 'show', *self.group, '--name', tail(self.ids[kind]))
        self.owned(kind, value)
        require(same(value.get('location'), self.config['location']), f'{kind} location drift')
        uid = {'cluster': value.get('resourceUid', value.get('resourceUID')),
               'identity': value.get('principalId'), 'vnet': value.get('resourceGuid')}[kind]
        key = 'azure_' + kind + '_uid'
        require(isinstance(uid, str) and uid and self.record.get(key, uid) == uid,
                f'{kind} resource UID missing or changed at the same ARM ID')
        self.record[key] = uid
        return value

    def vnet(self):
        value = self.details('vnet')
        network = self.config['network']
        subnets = value.get('subnets') or []
        require(value.get('addressSpace', {}).get('addressPrefixes') == [network['vnet_cidr']] and
                not value.get('virtualNetworkPeerings') and len(subnets) == 1 and
                same(subnets[0].get('id'), self.ids['subnet']) and
                subnets[0].get('addressPrefix') == network['node_cidr'], 'unexpected VNet/subnet or peering')
        subnet = subnets[0]
        require(not any(subnet.get(key) for key in ('delegations', 'privateEndpoints', 'natGateway', 'routeTable',
                    'serviceAssociationLinks', 'resourceNavigationLinks', 'serviceEndpoints', 'networkSecurityGroup')) and
                all(item['id'].lower().startswith(self.ids['nodes'].lower() + '/providers/')
                    for item in subnet.get('ipConfigurations') or []), 'shared or externally attached subnet')
        return subnet

    def role(self):
        identity = self.details('identity')
        principal = str(uuid.UUID(identity['principalId']))
        require(same(identity.get('tenantId'), self.config['tenant_id']), 'identity belongs to wrong tenant')
        scope = self.ids['subnet']
        name = str(uuid.uuid5(uuid.UUID(self.record['owner_nonce']), scope.lower() + NETWORK_ROLE))
        assignments = self.az('role', 'assignment', 'list', '--scope', scope, '--fill-principal-name', 'false',
                              '--fill-role-definition-name', 'false')
        direct = [item for item in assignments if same(item.get('scope'), scope)]
        role_id = scope + '/providers/Microsoft.Authorization/roleAssignments/' + name
        require(not direct or ('role' in self.record['intents'] and len(direct) == 1 and
                same(direct[0].get('id'), role_id) and same(direct[0].get('principalId'), principal) and
                same(tail(direct[0]['roleDefinitionId']), NETWORK_ROLE)), 'unexpected or reused subnet role assignment')
        return bool(direct), role_id, principal

    def observe(self, kind, resource_id):
        self.record['created_resources'][kind] = resource_id
        self.record['pending'].pop(kind, None)
        self.save()

    def mutate(self, kind, action, args):
        self.account()
        require(kind not in self.record['pending'], f'{kind}: unresolved prior request; inspect status, do not replay')
        if action == 'create':
            self.record['intents'].append(kind)
        self.record['pending'][kind] = action
        self.save()
        self.az(*args)

    def preflight(self):
        require(not self.inventory(), 'preflight requires unused resource groups')
        help_text = self.call(['az', 'aks', 'create', '--help'], self.deadline)
        require(all(word in help_text for word in self.cluster_args() if word.startswith('--')),
                'Azure CLI lacks a required AKS flag; inspect local CLI version before provisioning')
        kubectl = self.call(['kubectl', 'version', '--client', '--output', 'json'], self.deadline)['clientVersion']
        require(kubectl['major'] == '1' and re.fullmatch(r'(35|36|37)\+?', kubectl['minor']),
                'kubectl must be within one minor of the pinned Kubernetes API')
        kubelogin = self.call(['kubelogin', '--version'], self.deadline)
        require(isinstance(kubelogin, str) and 0 < len(kubelogin) <= 2000, 'unable to establish kubelogin version')
        for namespace in ('Microsoft.ContainerService', 'Microsoft.Compute', 'Microsoft.Network',
                          'Microsoft.ManagedIdentity', 'Microsoft.Authorization'):
            provider = self.az('provider', 'show', '--namespace', namespace)
            require(provider.get('registrationState') == 'Registered' or provider.get('registrationPolicy') == 'RegistrationFree',
                    f'register {namespace} separately first')
        location = self.config['location']
        versions = self.az('aks', 'get-versions', '--location', location)
        require(any(self.config['kubernetes_version'] in entry.get('patchVersions', {}) and not entry.get('isPreview')
                    for entry in versions['values']), 'selected non-preview AKS patch not offered')
        skus = self.az('vm', 'list-skus', '--location', location, '--size', self.config['node_vm_size'],
                       '--resource-type', 'virtualMachines', '--all')
        matches = [row for row in skus if row['name'] == self.config['node_vm_size'] and not row.get('restrictions')]
        require(len(matches) == 1, 'selected worker SKU unavailable or restricted')
        caps = {item['name']: item['value'] for item in matches[0]['capabilities']}
        require(caps.get('CpuArchitectureType', '').lower() in ('x64', 'amd64') and
                caps.get('EphemeralOSDiskSupported', '').lower() == 'true', 'worker architecture/disk unsupported')
        usage = self.az('vm', 'list-usage', '--location', location)
        require(isinstance(usage, list), 'invalid VM quota response')
        required = {'cores', matches[0]['family'].lower()}
        available = {}
        for row in usage:
            name = row.get('name') if isinstance(row, dict) else None
            key = name.get('value') if isinstance(name, dict) else None
            require(isinstance(key, str) and key, 'invalid VM quota row name')
            key = key.lower()
            if key not in required:
                continue
            require(key not in available, 'duplicate required VM quota row')
            available[key] = quota_count(row.get('limit')) - quota_count(row.get('currentValue'))
        require(available.keys() == required, 'missing required VM quota row')
        cores = int(caps['vCPUs']) * (self.config['node_count'] + 1)
        require(min(available.values()) >= cores, 'regional/family quota insufficient for two workers and one surge')
        self.record.update(state='preflight', versions={'azure_cli': self.az('version', account=True)['azure-cli'],
                           'kubectl': kubectl['gitVersion'], 'kubelogin': kubelogin.splitlines()[0],
                           'requested_kubernetes': self.config['kubernetes_version']}, preflight_at=time.time())
        self.save()

    def cluster_args(self):
        net = self.config['network']
        return ['aks', 'create', *self.cluster, '--location', self.config['location'], '--node-resource-group',
                tail(self.ids['nodes']), '--nrg-lockdown-restriction-level', 'ReadOnly', '--tier', 'free',
                '--kubernetes-version', self.config['kubernetes_version'], '--nodepool-name', POOL_NAME, '--vm-set-type', POOL_TYPE,
                '--node-count', '2', '--node-vm-size', self.config['node_vm_size'], '--os-sku', 'Ubuntu2404',
                '--node-osdisk-type', 'Ephemeral', '--max-pods', '50', '--network-plugin', 'azure',
                '--network-plugin-mode', 'overlay', '--network-dataplane', 'cilium', '--vnet-subnet-id',
                self.ids['subnet'], '--pod-cidr', net['pod_cidr'], '--service-cidr', net['service_cidr'],
                '--dns-service-ip', net['dns_service_ip'], '--outbound-type', 'loadBalancer', '--load-balancer-sku',
                'standard', '--load-balancer-managed-outbound-ip-count', '1', '--api-server-authorized-ip-ranges',
                self.config['operator_ipv4_cidr'], '--enable-managed-identity', '--assign-identity', self.ids['identity'],
                '--skip-subnet-role-assignment', '--enable-aad', '--aad-tenant-id', self.config['tenant_id'],
                '--aad-admin-group-object-ids', self.config['admin_group_id'], '--disable-local-accounts', '--no-ssh-key',
                '--auto-upgrade-channel', 'none', '--node-os-upgrade-channel', 'None', '--nodepool-tags',
                *(f'{key}={value}' for key, value in self.tags.items())]

    def create(self):
        require(self.record['state'] in ('preflight', 'creating', 'created'), 'create needs successful preflight')
        if self.record['state'] == 'preflight':
            require(0 <= time.time() - self.record['preflight_at'] < 1800, 'stale preflight; repeat preflight')
            self.record.update(state='creating', session_expires_at=time.time() + self.config['session_seconds'],
                               boot_id=boot_id(), session_monotonic_end=time.monotonic() + self.config['session_seconds'])
            self.save()
        tags = ['--tags', *(f'{key}={value}' for key, value in self.tags.items())]
        specs = {'group': ['group', 'create', '--name', tail(self.ids['group']), '--location', self.config['location']],
                 'vnet': ['network', 'vnet', 'create', *self.group, '--location', self.config['location'],
                          '--name', tail(self.ids['vnet']), '--address-prefixes', self.config['network']['vnet_cidr'],
                          '--subnet-name', 'nodes', '--subnet-prefixes', self.config['network']['node_cidr']],
                 'identity': ['identity', 'create', *self.group, '--name', tail(self.ids['identity']),
                              '--location', self.config['location']], 'cluster': self.cluster_args()}
        for kind in ('group', 'vnet', 'identity', 'role', 'cluster'):
            found = self.inventory()
            if kind == 'role':
                self.vnet()
                exists, role_id, principal = self.role()
                if not exists:
                    require(kind not in self.record['intents'], 'previously requested subnet role is absent')
                    self.mutate(kind, 'create', ['role', 'assignment', 'create', '--name', tail(role_id),
                                '--assignee-object-id', principal, '--assignee-principal-type', 'ServicePrincipal',
                                '--role', NETWORK_ROLE, '--scope', self.ids['subnet']])
                require(self.role()[0], 'role not visible yet; inspect and resume once visible')
                self.observe(kind, role_id)
                continue
            if kind not in found:
                require(kind not in self.record['intents'], f'previously requested {kind} absent; do not replay')
                if kind == 'cluster':
                    require('nodes' not in found, 'node group must not already exist')
                self.mutate(kind, 'create', specs[kind] + tags)
                found = self.inventory()
            require(kind in found, f'{kind} not yet visible; inspect status and resume once visible')
            if kind == 'vnet':
                self.vnet()
            if kind == 'identity':
                self.details(kind)
            if kind == 'cluster':
                value = self.details(kind)
                require(value.get('provisioningState') == 'Succeeded', 'AKS creation incomplete; inspect status')
                require('nodes' in found, 'AKS-managed group not yet bound')
                self.bind_managed(value)
                self.record['created_resources']['nodes'] = self.ids['nodes']
            self.observe(kind, self.ids[kind])
        self.record['state'] = 'created'
        self.save()

    def profile(self):
        found = self.inventory()
        require(all(key in found for key in ('group', 'nodes', 'cluster', 'vnet', 'identity')),
                'dedicated installation incomplete')
        self.vnet()
        require(self.role()[0], 'missing expected subnet role')
        value = self.details('cluster')
        net = value.get('networkProfile') or {}
        aad = value.get('aadProfile') or {}
        access = value.get('apiServerAccessProfile') or {}
        pool = self.pool(value)
        identities = value.get('identity', {}).get('userAssignedIdentities') or {}
        require(value.get('provisioningState') == 'Succeeded' and value.get('powerState', {}).get('code') == 'Running'
                and same(value.get('nodeResourceGroup'), tail(self.ids['nodes'])) and
                value.get('nodeResourceGroupProfile', {}).get('restrictionLevel') == 'ReadOnly' and
                value.get('disableLocalAccounts') is True and value.get('enableRbac') is True and
                aad.get('managed') is True and not aad.get('enableAzureRbac') and
                same(aad.get('tenantId'), self.config['tenant_id']) and
                [str(item).lower() for item in aad.get('adminGroupObjectIDs', aad.get('adminGroupObjectIds', []))] ==
                [self.config['admin_group_id']] and access.get('authorizedIpRanges') == [self.config['operator_ipv4_cidr']]
                and not access.get('enablePrivateCluster') and list(map(str.lower, identities)) == [self.ids['identity'].lower()],
                'AKS power, ownership, authentication or API access drift')
        require(value.get('kubernetesVersion') == self.config['kubernetes_version'] and pool.get('count') == self.config['node_count'] and
                not pool.get('enableAutoScaling') and pool.get('vmSize') == self.config['node_vm_size'] and
                same(pool.get('vnetSubnetId'), self.ids['subnet']) and pool.get('osDiskType') == 'Ephemeral' and
                pool.get('osSku', pool.get('osSKU')) == 'Ubuntu2404' and
                net.get('networkPlugin') == 'azure' and net.get('networkPluginMode') == 'overlay' and
                net.get('networkDataplane') == 'cilium' and net.get('podCidr') == self.config['network']['pod_cidr'] and
                net.get('serviceCidr') == self.config['network']['service_cidr'] and
                net.get('dnsServiceIp') == self.config['network']['dns_service_ip'] and
                same(net.get('outboundType'), 'loadBalancer'), 'selected AKS profile mismatch')
        fqdn = value.get('fqdn')
        require(isinstance(fqdn, str) and re.fullmatch(r'[a-zA-Z0-9.-]+\.azmk8s\.io', fqdn), 'invalid AKS public FQDN')
        return fqdn.lower()

    def kubectl(self, *args, kubeconfig=None):
        return self.call(['kubectl', '--kubeconfig', str(kubeconfig or self.record['kubeconfig']),
                          '--request-timeout=30s', *args, '--output', 'json'], self.deadline)

    def authenticate(self, initial=False):
        fqdn = self.profile()
        name = tail(self.ids['cluster'])
        with tempfile.TemporaryDirectory(dir=self.root) as temporary:
            downloaded = Path(temporary) / 'user-config'
            self.az('aks', 'get-credentials', *self.cluster, '--file', str(downloaded), '--context', name,
                    '--format', 'exec')
            fetched = self.kubectl('config', 'view', '--raw', kubeconfig=downloaded)
        contexts = fetched['contexts']
        require(fetched['current-context'] == name and len(contexts) == len(fetched['clusters']) == len(fetched['users']) == 1
                and contexts[0]['name'] == name and contexts[0]['context']['cluster'] == fetched['clusters'][0]['name']
                and contexts[0]['context']['user'] == fetched['users'][0]['name'], 'unexpected Azure credential context')
        settings = fetched['clusters'][0]['cluster']
        require(set(settings) == {'server', 'certificate-authority-data'} and
                settings['server'].lower() in ('https://' + fqdn, 'https://' + fqdn + ':443'), 'AKS endpoint/CA binding mismatch')
        ca = base64.b64decode(settings['certificate-authority-data'], validate=True)
        require(ca.startswith(b'-----BEGIN CERTIFICATE-----') and ca.strip().endswith(b'-----END CERTIFICATE-----'),
                'missing AKS CA certificate')
        user = fetched['users'][0]['user']
        require(set(user) == {'exec'} and user['exec']['command'] == 'kubelogin' and AKS_SERVER in user['exec']['args'],
                'expected AKS public-cloud user credential, not admin or another authentication path')
        binding = {'fqdn': fqdn, 'ca_sha256': sha(ca), 'context': name}
        require(self.record.get('api_binding', binding if initial else None) == binding,
                'AKS endpoint or CA changed; do not operate')
        selected = Path(self.record['kubeconfig'])
        config = {'apiVersion': 'v1', 'kind': 'Config', 'current-context': name,
                  'clusters': [{'name': name, 'cluster': settings}],
                  'contexts': [{'name': name, 'context': {'cluster': name, 'user': name}}],
                  'users': [{'name': name, 'user': {'exec': {'apiVersion': 'client.authentication.k8s.io/v1beta1',
                            'interactiveMode': 'Never', 'command': 'kubelogin', 'args': ['get-token', '--login',
                            'azurecli', '--server-id', AKS_SERVER, '--tenant-id', self.config['tenant_id']]}}}]}
        if selected.exists() or selected.is_symlink():
            private_file(selected)
            require(json.loads(selected.read_bytes()) == config, 'saved kubeconfig differs from fresh scoped credential')
        else:
            require(initial and 'api_binding' not in self.record, 'previously bound kubeconfig missing')
            write_json(selected, config)
        namespace = self.kubectl('get', 'namespace', 'kube-system')
        uid = str(uuid.UUID(namespace['metadata']['uid']))
        require(self.record.get('kube_system_uid', uid if initial else None) == uid, 'different kube-system UID')
        self.record.update(api_binding=binding, kube_system_uid=uid)
        if initial:
            self.save()

    def ready(self):
        require(self.record['state'] in ('created', 'ready', 'installing', 'installed'), 'installation not ready for this phase')
        self.authenticate(initial=True)
        workers = self.kubectl('get', 'nodes')['items']
        require(len(workers) == self.config['node_count'] and all(
                item['status']['nodeInfo'].get('architecture') == 'amd64' and
                item['status']['nodeInfo'].get('operatingSystem') == 'linux' and
                item['status']['nodeInfo'].get('kubeletVersion') == 'v' + self.config['kubernetes_version'] and
                not item.get('spec', {}).get('unschedulable') and any(
                    row['type'] == 'Ready' and row['status'] == 'True' for row in item['status']['conditions']) for item in workers),
                'expected two schedulable Ready linux/amd64 nodes on exact Kubernetes patch')
        for kind, target, available in [('deployment', 'replicas', 'availableReplicas'),
                                        ('daemonset', 'desiredNumberScheduled', 'numberReady')]:
            items = self.kubectl('get', kind, '--namespace', 'kube-system')['items']
            require(items and all(item['status'].get('observedGeneration') == item['metadata']['generation'] and
                    item['status'].get(available, 0) >= item['spec' if kind == 'deployment' else 'status'][target]
                    for item in items), 'kube-system workloads not ready')
        if self.record['state'] == 'created':
            self.record['state'] = 'ready'
        self.record['ready_at'] = time.time()
        self.save()

    def status(self):
        found = self.inventory()
        value = self.details('cluster') if 'cluster' in found else {}
        return {'state': self.record['state'], 'present': sorted(found), 'pending': self.record['pending'],
                'power': (value.get('powerState') or {}).get('code'), 'provisioning': value.get('provisioningState'),
                'session_expires_at': self.record['session_expires_at']}

    def stop(self):
        require(self.record['state'] != 'removed', 'installation already removed')
        found = self.inventory()
        require('cluster' in found and 'nodes' in found, 'no verified AKS cluster to stop')
        value = self.details('cluster')
        power = (value.get('powerState') or {}).get('code')
        if power != 'Stopped':
            require(power == 'Running' and value.get('provisioningState') == 'Succeeded', 'cluster not stable; inspect status')
            require(value.get('nodeResourceGroupProfile', {}).get('restrictionLevel') == 'ReadOnly', 'node group not locked')
            self.record['state'] = 'stopping'
            self.mutate('cluster', 'stop', ['aks', 'stop', *self.cluster])
            value = self.details('cluster')
        require(value.get('provisioningState') == 'Succeeded' and value.get('powerState', {}).get('code') == 'Stopped',
                'cluster stop not yet confirmed')
        self.record['pending'].pop('cluster', None)
        self.record.update(state='stopped', stopped_at=time.time())
        self.save()

    def snapshot(self):
        path = self.root / 'before-removal.json'
        if not (path.exists() or path.is_symlink()):
            require('before_removal_sha256' not in self.record, 'pre-removal evidence missing; inspect private backup')
            found = self.inventory()
            status = self.status()
            captured = {key: self.record[key] for key in ('schema', 'installation_id', 'config_sha256', 'source_commit',
                        'owner_nonce', 'cluster_id', 'resource_ids', 'created_resources', 'reused_resources', 'intents',
                        'pending', 'deleted', 'state', 'application_pins', 'session_expires_at')}
            captured.update(observed_at=time.time(), snapshot='before-removal-v1', status=status,
                            observed_resource_ids={key: value['id'] for key, value in found.items()},
                            managed_inventory=self.record.get('managed_inventory', []),
                            scientific_reset='not assessed by infrastructure removal')
            with tempfile.TemporaryDirectory(dir=self.root) as temporary:
                part = Path(temporary) / 'snapshot'
                write_json(part, captured)
                part.chmod(0o400)
                os.link(part, path)
        private_file(path)
        require(path.stat().st_size <= 131072, 'unexpected size for private pre-removal snapshot')
        raw = path.read_bytes()
        value = json.loads(raw)
        require(value.get('snapshot') == 'before-removal-v1' and all(value[key] == self.record[key] for key in
                ('owner_nonce', 'source_commit', 'cluster_id', 'config_sha256')) and
                self.record.get('before_removal_sha256', sha(raw)) == sha(raw), 'pre-removal snapshot identity changed')
        self.record['before_removal_sha256'] = sha(raw)
        self.save()

    def remove(self):
        if self.record['state'] == 'removed':
            require(not self.inventory(), 'removed name reused; inspect manually')
            return
        self.snapshot()
        self.record['state'] = 'removing'
        self.save()
        for kind in ('cluster', 'role', 'identity', 'vnet', 'group'):
            found = self.inventory()
            pending = self.record['pending'].get(kind)
            if kind == 'cluster' and 'vnet' in found:
                self.vnet()
                if 'identity' in found:
                    self.role()
            if kind == 'role':
                exists = False
                if 'identity' in found and 'vnet' in found:
                    exists, role_id, _ = self.role()
                elif kind in self.record['intents'] and 'vnet' in found and 'role' not in self.record['deleted']:
                    raise Refused('subnet still present but role identity missing; manual review required')
                if exists:
                    args = ['role', 'assignment', 'delete', '--ids', role_id]
            else:
                exists = kind in found
                if kind != 'cluster':
                    require('nodes' not in found, 'AKS-managed group remains; never delete it directly')
                if kind == 'cluster' and exists:
                    value = self.details('cluster')
                    require('nodes' in found and same(value.get('nodeResourceGroup'), tail(self.ids['nodes'])) and
                            value.get('nodeResourceGroupProfile', {}).get('restrictionLevel') == 'ReadOnly',
                            'cannot verify AKS-managed node group lockdown; manual reconciliation required')
                    self.bind_managed(value)
                    args = ['aks', 'delete', *self.cluster, '--yes']
                elif kind == 'vnet' and exists:
                    self.vnet()
                    args = ['network', 'vnet', 'delete', *self.group, '--name', tail(self.ids[kind])]
                elif kind == 'identity' and exists:
                    self.details('identity')
                    args = ['identity', 'delete', '--ids', self.ids[kind]]
                elif kind == 'group' and exists:
                    require(set(found) == {'group'}, 'never recursively delete a nonempty group')
                    args = ['group', 'delete', '--name', tail(self.ids[kind]), '--yes']
            if exists:
                require(kind not in self.record['deleted'], 'resource reappeared after confirmed deletion')
                if kind == 'cluster' and pending == 'stop':
                    require(value.get('provisioningState') == 'Succeeded' and value.get('powerState', {}).get('code') == 'Stopped',
                            'prior stop not yet confirmed; inspect status before removal')
                    self.record['pending'].pop('cluster')
                    self.save()
                if pending == 'create':
                    self.observe(kind, role_id if kind == 'role' else self.ids[kind])
                self.mutate(kind, 'delete', args)
                gone = not self.role()[0] if kind == 'role' else kind not in self.inventory()
                require(gone, f'{kind} removal not yet observed; retain pending state')
            elif pending and pending != 'delete':
                raise Refused(f'{kind}: missing after uncertain {pending}; do not claim cleanup')
            if kind in self.record['intents']:
                self.record['pending'].pop(kind, None)
                if kind not in self.record['deleted']:
                    self.record['deleted'].append(kind)
                self.save()
        require(not self.inventory() and not self.record['pending'], 'cleanup not yet verified')
        Path(self.record['kubeconfig']).unlink(missing_ok=True)
        self.record.update(state='removed', removed_at=time.time())
        self.save()


@contextlib.contextmanager
def controller(command, config_path, transport):
    config_path = Path(config_path).absolute()
    config, digest = read_config(config_path, REPO, operational=True,
                                 synthetic_transport=transport is not None)
    root = Path(config['private_root'])
    commit = source_commit()
    locks = pins(REPO)
    with lock(root, command == 'preflight'):
        path = root / 'installation.json'
        if path.exists():
            private_file(path)
            record = json.loads(path.read_bytes())
        else:
            nonce = uuid.uuid4().hex
            ids = names(config, nonce[:12])
            record = {'schema': 1, 'installation_id': config['installation_id'], 'config_sha256': digest,
                      'source_commit': commit, 'owner_nonce': nonce, 'resource_ids': ids, 'cluster_id': ids['cluster'],
                      'kubeconfig': str(root / 'kubeconfig'), 'private_root': str(root), 'state': 'new',
                      'tenant_id': config['tenant_id'], 'subscription_id': config['subscription_id'],
                      'application_pins': locks, 'session_expires_at': None, 'cleanup_seconds': config['cleanup_seconds'],
                      'created_resources': {}, 'reused_resources': [], 'intents': [], 'pending': {}, 'deleted': [], 'history': []}
        ids = names(config, record['owner_nonce'][:12])
        require(record['config_sha256'] == digest and record['source_commit'] == commit and
                record['application_pins'] == locks and record['installation_id'] == config['installation_id'] and
                record['private_root'] == str(root) and record['kubeconfig'] == str(root / 'kubeconfig') and
                record['cluster_id'] == ids['cluster'] and record['resource_ids'] == ids and not record['reused_resources'],
                'configuration, source, paths, lock, ownership mode, or resource identities changed')
        budget = config['cleanup_seconds'] if command in ('stop', 'remove', 'verified_cleanup') else config['operation_seconds']
        end = record['session_expires_at']
        if command in ('create', 'ready', 'install', 'verified') and end is not None:
            require(boot_id() == record['boot_id'] and time.time() >= record.get('preflight_at', 0),
                    'operator rebooted or wall clock moved before preflight; inspect or close out only')
            budget = min(budget, min(end - time.time(), record['session_monotonic_end'] - time.monotonic()) - config['cleanup_seconds'])
        require(budget > 0, 'session cleanup reserve reached; only inspection and cleanup remain')
        client = Installation(config, digest, root, record, transport or partial(run_cli, private_root=root),
                              time.monotonic() + budget)
        try:
            if command != 'export':
                client.account()
            yield client
        except Exception as error:
            message = str(error) if isinstance(error, Refused) else type(error).__name__
            record['history'].append({'command': command, 'time': time.time(), 'outcome': 'failed', 'reason': message})
            client.save()
            raise


@contextlib.contextmanager
def verified_installation(config_path, *, transport=None, cleanup=False):
    with controller('verified_cleanup' if cleanup else 'verified', config_path, transport) as client:
        require(client.record['state'] == 'installed' and not client.record['pending'], 'run needs installed cluster')
        client.authenticate()
        yield client.record


def execute(command, config_path, *, transport=None, application=None):
    require(command in COMMANDS, 'unknown installation command')
    if command in ('check', 'plan'):
        config, digest = read_config(Path(config_path), REPO, operational=False)
        result = {'installation_id': config['installation_id'], 'config_sha256': digest, 'application_pins': pins(REPO)}
        if command == 'plan':
            ids = names(config, 'ALLOCATION')
            result.update(config=config, resource_ids=ids,
                          ownership='new dedicated group; preflight assigns a random allocation suffix',
                          node_pool={'name': POOL_NAME, 'type': POOL_TYPE, 'mode': 'System'},
                          create_order=[{'new_group':ids['group']}, {'new_vnet':ids['vnet'], 'subnet':ids['subnet']},
                                        {'new_identity':ids['identity']}, {'role':NETWORK_ROLE, 'scope':ids['subnet'],
                                        'assignee':ids['identity']}, {'new_aks':ids['cluster'], 'managed_group':ids['nodes']}],
                          network='Azure CNI Overlay / Cilium, one public API /32',
                          cleanup='stop retains resources; remove verifies AKS deletion and both groups absent')
        return result
    with controller(command, config_path, transport) as client:
        record = client.record
        if command == 'preflight':
            require(record['state'] in ('new', 'preflight') and not record['intents'], 'cannot reinitialize an allocation')
            client.preflight()
        elif command == 'install':
            client.ready()
            require(record['state'] in ('ready', 'installing', 'installed'), 'installation not ready')
            if record['state'] == 'installed':
                from application import verify_installed
                verify_installed(REPO, client.root, Path(record['kubeconfig']), client.deadline, record['application'])
            else:
                record['state'] = 'installing'
                client.save()
                if application is None:
                    from application import install_application as application
                receipt = application(REPO, client.root, Path(record['kubeconfig']), client.deadline)
                require(isinstance(receipt, dict), 'missing application installation receipt')
                record.update(application=receipt, state='installed')
        elif command == 'export':
            public_fields = ('schema', 'source_commit', 'application_pins', 'state', 'versions', 'ready_at',
                             'session_expires_at', 'stopped_at', 'removed_at')
            evidence = {key: record[key] for key in public_fields if key in record}
            evidence.update(history=record['history'], created_kinds=sorted(record['created_resources']),
                            pending=record['pending'], deleted=record['deleted'])
            write_json(client.root / 'installation-evidence.json', evidence)
        elif command == 'status':
            return client.status()
        else:
            getattr(client, command)()
        record['history'].append({'command': command, 'time': time.time(), 'outcome': 'ok'})
        client.save()
        return {'state': record['state'], 'installation_id': record['installation_id'], 'record': str(client.root / 'installation.json')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=COMMANDS)
    parser.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(execute(args.command, args.config), indent=2))
    except Exception as error:
        print(str(error) if isinstance(error, Refused) else f'configuration/lifecycle failure: {type(error).__name__}',
              file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
