"""Dedicated-installation tests at the CLI transport boundary. No account or network access."""

import base64
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/portable'))
import installation


def test_config(directory):
    config = json.loads((ROOT / 'configs/examples/azure-installation.example.json').read_text())
    config['private_root'] = str(directory / 'installation')
    path = directory / 'scope.json'
    path.write_text(json.dumps(config))
    path.chmod(0o600)
    return path, config


test_config.__test__ = False


class InstallationTransport:
    """Small in-memory Azure/Kubernetes CLI for operator-controller integration tests."""

    def __init__(self, config):
        self.config = config
        self.resources = {}
        self.managed = []
        self.assignments = []
        self.usage = [{'name': {'value': name}, 'limit': 12, 'currentValue': 0} for name in ('cores', 'testFamily')]
        self.calls = []
        self.mutations = []
        self.ready = True
        self.fail_after = None
        self.account = {'id': config['subscription_id'], 'tenantId': config['tenant_id'], 'state': 'Enabled',
                        'environmentName': 'AzureCloud', 'user': {'name': 'test-operator', 'type': 'user'}}
        self.fqdn = 'synthetic.hcp.eastus.azmk8s.io'
        self.ca = b'-----BEGIN CERTIFICATE-----\nSYNTHETIC\n-----END CERTIFICATE-----\n'
        self.uid = '87654321-1234-4321-8765-000000000001'

    def changed(self, key):
        self.mutations.append(key)
        if self.fail_after == key:
            self.fail_after = None
            raise TimeoutError('synthetic after-dispatch timeout')

    def machine_page(self, url):
        pool = self.resources['cluster']['id'] + '/agentPools/system/machines'
        start = 'https://management.azure.com' + pool + '?api-version=2026-03-01'
        continuation = start + '&$skiptoken=synthetic'
        assert url in (start, continuation)
        number = '0' if url == start else '1'
        response = {'value': [{'id': pool + '/node-' + number, 'properties': {
            'resourceId': self.managed[0]['id'] + '/virtualMachines/' + number}}]}
        if url == start:
            response['nextLink'] = continuation
        return response

    def vmss_view(self):
        return {'id': self.managed[0]['id'], 'securityGroups': [self.managed[3]['id']]}

    def __call__(self, argv, deadline):
        if deadline <= time.monotonic():
            raise TimeoutError('expired synthetic transport')
        self.calls.append(argv[:])
        def flag(key):
            return argv[argv.index(key) + 1]
        def has(*words):
            return argv[1:1 + len(words)] == list(words)
        if argv == ['az', 'aks', 'create', '--help']:
            return ('--resource-group --name --location --node-resource-group --nrg-lockdown-restriction-level '
                    '--tier --kubernetes-version --nodepool-name --vm-set-type --node-count --node-vm-size --os-sku --node-osdisk-type '
                    '--max-pods --network-plugin --network-plugin-mode --network-dataplane --vnet-subnet-id --pod-cidr '
                    '--service-cidr --dns-service-ip --outbound-type --load-balancer-sku --load-balancer-managed-outbound-ip-count '
                    '--api-server-authorized-ip-ranges --enable-managed-identity --assign-identity --skip-subnet-role-assignment '
                    '--enable-aad --aad-tenant-id --aad-admin-group-object-ids --disable-local-accounts --no-ssh-key '
                    '--auto-upgrade-channel --node-os-upgrade-channel --nodepool-tags')
        if argv == ['kubectl', 'version', '--client', '--output', 'json']:
            return {'clientVersion': {'gitVersion':'v1.36.5', 'major':'1', 'minor':'36'}}
        if argv == ['kubelogin', '--version']:
            return 'kubelogin version synthetic'
        if argv[0] == 'kubectl':
            return self.kubernetes(argv)
        assert argv[0] == 'az'
        if has('account', 'show'):
            return dict(self.account)
        if has('version'):
            return {'azure-cli': 'test-only'}
        assert flag('--subscription') == self.config['subscription_id']
        if has('provider', 'show'):
            return {'registrationState': 'Registered'}
        if has('aks', 'get-versions'):
            return {'values': [{'patchVersions': {'1.36.5': {}}}]}
        if has('vm', 'list-skus'):
            return [{'name': self.config['node_vm_size'], 'family': 'testFamily', 'capabilities':
                    [{'name': name, 'value': value} for name, value in [('CpuArchitectureType', 'x64'),
                     ('EphemeralOSDiskSupported', 'True'), ('vCPUs', '4')]]}]
        if has('vm', 'list-usage'):
            return self.usage
        if has('group', 'exists') or has('group', 'show'):
            matches = [row for key, row in self.resources.items() if key in ('group', 'nodes') and
                       row['id'].rsplit('/', 1)[-1] == flag('--name')]
            return bool(matches) if has('group', 'exists') else matches[0]
        if has('resource', 'list'):
            if flag('--resource-group').endswith('-nodes'):
                return self.managed
            return [value for key, value in self.resources.items() if key not in ('group', 'nodes')]
        if has('rest'):
            return self.machine_page(flag('--url'))
        if has('vmss', 'show'):
            assert '--ids' not in argv
            assert flag('--resource-group') == installation.tail(self.resources['nodes']['id'])
            assert flag('--name') == installation.tail(self.managed[0]['id'])
            assert flag('--query') == ('{id:id,securityGroups:virtualMachineProfile.networkProfile.'
                                       'networkInterfaceConfigurations[].networkSecurityGroup.id}')
            return self.vmss_view()
        if has('network', 'public-ip', 'show'):
            assert flag('--ids') == self.managed[1]['id'].lower()
            return self.managed[2]['id'] + '/frontendIPConfigurations/test'
        if has('role', 'assignment', 'list'):
            return copy.deepcopy(self.assignments)
        if has('role', 'assignment', 'create'):
            scope = flag('--scope')
            self.assignments = [{'scope': scope, 'id': scope + '/providers/Microsoft.Authorization/roleAssignments/' +
                                 flag('--name'), 'principalId': flag('--assignee-object-id'),
                                 'roleDefinitionId': '/roles/' + flag('--role')}]
            self.changed('create-role')
            return
        if has('role', 'assignment', 'delete'):
            assert flag('--ids') == self.assignments[0]['id']
            self.assignments = []
            self.changed('delete-role')
            return
        if has('aks', 'get-credentials'):
            assert '--admin' not in argv and flag('--format') == 'exec'
            return
        if has('aks', 'stop'):
            self.resources['cluster']['powerState'] = {'code': 'Stopped'}
            self.changed('stop')
            return
        kind = {'group': 'group', 'network': 'vnet', 'identity': 'identity', 'aks': 'cluster'}[argv[1]]
        if 'show' in argv:
            return self.resources[kind]
        if 'delete' in argv:
            if kind == 'group':
                assert set(self.resources) == {'group'}
            if kind == 'cluster':
                del self.resources['nodes']
                self.managed = []
            del self.resources[kind]
            self.changed('delete-' + kind)
            return
        assert 'create' in argv
        tags = dict(part.split('=', 1) for part in argv[argv.index('--tags') + 1:argv.index('--subscription')])
        name = flag('--name')
        base = f'/subscriptions/{self.config["subscription_id"]}/resourceGroups/'
        prefixes = {'group': '', 'identity': '/providers/Microsoft.ManagedIdentity/userAssignedIdentities/',
                    'vnet': '/providers/Microsoft.Network/virtualNetworks/', 'cluster': '/providers/Microsoft.ContainerService/managedClusters/'}
        target = base + name if kind == 'group' else base + flag('--resource-group') + prefixes[kind] + name
        row = {'id': target, 'tags': tags, 'location': flag('--location')}
        if kind == 'identity':
            row.update(principalId='77777777-1111-4111-8111-111111111111', tenantId=self.config['tenant_id'])
        if kind == 'vnet':
            row.update(resourceGuid='simulated-vnet-guid', addressSpace={'addressPrefixes': [flag('--address-prefixes')]},
                       subnets=[{'id': target + '/subnets/' + flag('--subnet-name'), 'addressPrefix': flag('--subnet-prefixes')}])
        if kind == 'cluster':
            nodes = base + flag('--node-resource-group')
            self.resources['nodes'] = {'id': nodes, 'managedBy': target, 'tags': tags, 'location': flag('--location')}
            self.managed = [{'id': nodes + '/providers/Microsoft.Compute/virtualMachineScaleSets/aks-system-12345678-vmss',
                             'type': 'Microsoft.Compute/virtualMachineScaleSets', 'tags': tags},
                            {'id': nodes + '/providers/Microsoft.Network/publicIPAddresses/outbound',
                             'type': 'Microsoft.Network/publicIPAddresses', 'tags': tags},
                            {'id': nodes + '/providers/Microsoft.Network/loadBalancers/kubernetes',
                             'type': 'Microsoft.Network/loadBalancers', 'tags': tags},
                            {'id': nodes + '/providers/Microsoft.Network/networkSecurityGroups/nsg',
                             'type': 'Microsoft.Network/networkSecurityGroups', 'tags': tags},
                            {'id': nodes + '/providers/Microsoft.ManagedIdentity/userAssignedIdentities/kubelet',
                             'type': 'Microsoft.ManagedIdentity/userAssignedIdentities', 'tags': tags}]
            row.update(fqdn=self.fqdn, resourceUid='synthetic-azure-uid', provisioningState='Succeeded', powerState={'code': 'Running'},
                       nodeResourceGroup=flag('--node-resource-group'), nodeResourceGroupProfile={'restrictionLevel':flag('--nrg-lockdown-restriction-level')},
                       disableLocalAccounts='--disable-local-accounts' in argv, enableRbac=True,
                       aadProfile={'managed': '--enable-aad' in argv, 'adminGroupObjectIds': [flag('--aad-admin-group-object-ids')],
                                   'tenantId': flag('--aad-tenant-id')}, apiServerAccessProfile={'authorizedIpRanges':[flag('--api-server-authorized-ip-ranges')]},
                       identity={'userAssignedIdentities': {flag('--assign-identity'): {}}}, kubernetesVersion=flag('--kubernetes-version'),
                       identityProfile={'kubeletidentity': {'resourceId': self.managed[4]['id']}},
                       agentPoolProfiles=[{'name':flag('--nodepool-name'), 'type':flag('--vm-set-type'), 'mode':'System',
                                          'count':int(flag('--node-count')), 'vmSize':flag('--node-vm-size'),
                                          'vnetSubnetId':flag('--vnet-subnet-id'), 'osDiskType':flag('--node-osdisk-type'), 'osSku':flag('--os-sku')}],
                       networkProfile={key: flag(option) for key, option in [('networkPlugin', '--network-plugin'), ('networkPluginMode','--network-plugin-mode'),
                                        ('networkDataplane','--network-dataplane'), ('podCidr','--pod-cidr'), ('serviceCidr','--service-cidr'),
                                        ('dnsServiceIp','--dns-service-ip'), ('outboundType','--outbound-type')]})
            row['networkProfile']['loadBalancerProfile'] = {'effectiveOutboundIPs':[{'id':self.managed[1]['id']}]}
        self.resources[kind] = row
        self.changed('create-' + kind)

    def kubernetes(self, argv):
        if 'view' in argv:
            name = self.resources['cluster']['id'].rsplit('/', 1)[-1]
            return {'current-context': name, 'contexts': [{'name': name, 'context': {'cluster': 'test', 'user': 'test'}}],
                    'clusters': [{'name': 'test', 'cluster': {'server': 'https://' + self.fqdn,
                                 'certificate-authority-data': base64.b64encode(self.ca).decode()}}],
                    'users': [{'name': 'test', 'user': {'exec': {'command': 'kubelogin', 'args': [installation.AKS_SERVER]}}}]}
        obj = argv[argv.index('get') + 1]
        if obj == 'namespace':
            return {'metadata': {'uid': self.uid}}
        if obj == 'nodes':
            return {'items': [{'status': {'nodeInfo': {'architecture':'amd64', 'operatingSystem':'linux',
                              'kubeletVersion':'v1.36.5'}, 'conditions':[{'type':'Ready', 'status':str(self.ready)}]}} for _ in range(2)]}
        assert obj in ('deployment', 'daemonset')
        return {'items': [{'metadata': {'generation':1}, 'spec': {'replicas':2}, 'status': {'observedGeneration':1,
                           'desiredNumberScheduled':2, 'availableReplicas':2, 'numberReady':2}}]}


class CredentialEnvironmentTests(unittest.TestCase):
    def test_only_get_credentials_and_its_child_receive_the_private_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            root = home / 'installation'
            root.mkdir(mode=0o700)
            probe = home / 'az'
            probe.write_text(f'#!{sys.executable}\nimport json, os, subprocess, sys\n'
                             'value = os.environ.get("KUBECONFIG")\n'
                             'if sys.argv[1:3] == ["aks", "get-credentials"]:\n'
                             '    args = ["kubelogin", "convert-kubeconfig", "-l", "azurecli"]\n'
                             '    child = subprocess.check_output(args, cwd=os.path.dirname(value))\n'
                             '    value = [value, json.loads(child)]\n'
                             'print(json.dumps(value))\n')
            probe.chmod(0o700)
            for name in ('kubelogin', 'kubectl'):
                (home / name).symlink_to(probe)
            inherited = str(home / 'unrelated')
            with tempfile.TemporaryDirectory(dir=root) as directory, patch.dict(os.environ, {
                    'HOME': str(home), 'PATH': str(home), 'KUBECONFIG': inherited}, clear=True):
                destination = str(Path(directory) / 'user-config')
                def run(*argv):
                    return installation.run_cli(list(argv), time.monotonic() + 10, private_root=root)
                self.assertEqual(run('az', 'aks', 'get-credentials', '--file', destination),
                                 [destination, destination])
                self.assertIsNone(run('az', 'aks', 'show'))
                self.assertIsNone(run('kubectl', '--kubeconfig', destination, 'config', 'view'))
                for invalid in (home / 'outside' / 'user-config', '-', root / 'one:two' / 'user-config'):
                    with self.subTest(invalid=invalid), self.assertRaises(installation.Refused):
                        run('az', 'aks', 'get-credentials', '--file', str(invalid))
                self.assertEqual(os.environ['KUBECONFIG'], inherited)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.path, self.config = test_config(Path(self.work.name))
        self.root = Path(self.config['private_root'])
        self.cloud = InstallationTransport(self.config)
        source = patch.object(installation, 'source_commit', return_value='a' * 40)
        source.start()
        self.addCleanup(source.stop)

    def run_command(self, command, **kwargs):
        return installation.execute(command, self.path, transport=self.cloud, **kwargs)

    def record(self):
        return json.loads((self.root / 'installation.json').read_text())

    def test_local_validation_rejects_scope_and_platform_errors_without_transport_or_output(self):
        self.run_command('plan')
        for field, value in (('location', 'x; exit'), ('kubernetes_version','1.35.2'), ('architecture','arm64'),
                             ('node_count', True), ('operator_ipv4_cidr','0.0.0.0/0'), ('private_root', str(ROOT / 'private')),
                             ('tenant_id', 'wrong'), ('session_seconds', 1210)):
            with self.subTest(field=field):
                self.path.write_text(json.dumps(dict(self.config, **{field:value})))
                with self.assertRaises(ValueError):
                    self.run_command('check')
        changed = copy.deepcopy(self.config)
        changed['network']['service_cidr'] = changed['network']['node_cidr']
        self.path.write_text(json.dumps(changed))
        with self.assertRaises(ValueError):
            self.run_command('plan')
        self.assertFalse(self.cloud.calls)
        self.assertFalse(self.root.exists())

    def test_account_mismatch_precedes_any_mutation(self):
        self.cloud.account['tenantId'] = 'different'
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            self.run_command('preflight')
        self.assertEqual(len(self.cloud.calls), 1)
        self.assertEqual(self.cloud.mutations, [])
        self.assertEqual(self.record()['state'], 'new')

    def test_preflight_quota_accepts_exact_counts_and_ignores_unrelated_rows(self):
        self.cloud.usage = [
            {'name': {'value': 'CoReS'}, 'limit': '0015', 'currentValue': '3'},
            {'name': {'value': 'other'}},
            {'name': {'value': 'TESTFAMILY'}, 'limit': 14, 'currentValue': '2'},
            {'name': {'value': 'other'}, 'limit': 'unknown', 'currentValue': None},
        ]
        self.assertEqual(self.run_command('preflight')['state'], 'preflight')
        self.assertFalse(self.cloud.mutations)

    def test_preflight_quota_requires_two_unambiguous_sufficient_rows(self):
        rows = self.cloud.usage
        for index, row in enumerate(rows):
            duplicate = dict(row, name={'value': row['name']['value'].upper()})
            short = dict(row, limit=str(2**53 + 12), currentValue=str(2**53 + 1))
            for usage, reason in (([rows[1 - index]], 'missing'), ([*rows, duplicate], 'duplicate'),
                                  ([rows[1 - index], short], 'insufficient')):
                with self.subTest(index=index, reason=reason):
                    self.cloud.usage = usage
                    with self.assertRaisesRegex(installation.Refused, reason):
                        self.run_command('preflight')
                    self.assertEqual(self.record()['state'], 'new')
                    self.assertFalse(self.cloud.mutations)

    def test_preflight_quota_refuses_missing_or_inexact_counts(self):
        row = self.cloud.usage[0]
        for field in ('limit', 'currentValue'):
            missing = row.copy()
            del missing[field]
            malformed = (None, True, -1, 12.0, '', '-1', '+12', ' 12', '12.0', '1e2', '1_2', '１２')
            for invalid in [missing, *(dict(row, **{field: value}) for value in malformed)]:
                with self.subTest(field=field, row=invalid):
                    self.cloud.usage[0] = invalid
                    with self.assertRaisesRegex(installation.Refused, 'quota count'):
                        self.run_command('preflight')
                    self.assertEqual(self.record()['state'], 'new')
                    self.assertFalse(self.cloud.mutations)

    def test_preflight_quota_refuses_malformed_response_or_unidentifiable_rows(self):
        rows = self.cloud.usage
        for usage in (None, {}, [*rows, None], [*rows, {}], [*rows, {'name': 'cores'}], [*rows, {'name': {}}]):
            with self.subTest(usage=usage):
                self.cloud.usage = usage
                with self.assertRaisesRegex(installation.Refused, 'invalid VM quota'):
                    self.run_command('preflight')
                self.assertEqual(self.record()['state'], 'new')
                self.assertFalse(self.cloud.mutations)

    def test_name_collision_blocks_even_with_owner_tags_when_no_durable_intent(self):
        self.run_command('preflight')
        record = self.record()
        self.cloud.resources['group'] = {'id': record['resource_ids']['group'], 'location': self.config['location'],
                  'tags': {'reliops-installation': self.config['installation_id'], 'reliops-owner': record['owner_nonce']}}
        with self.assertRaisesRegex(ValueError, 'collision'):
            self.run_command('create')
        self.assertFalse(self.cloud.mutations)

    def test_timeout_keeps_creation_pending_and_reconciles_without_duplicate_dispatch(self):
        self.run_command('preflight')
        self.cloud.fail_after = 'create-identity'
        with self.assertRaises(TimeoutError):
            self.run_command('create')
        interrupted = self.record()
        self.assertEqual(interrupted['pending'], {'identity':'create'})
        self.assertEqual(interrupted['history'][-1]['outcome'], 'failed')
        self.run_command('create')
        self.assertEqual(self.cloud.mutations.count('create-identity'), 1)
        self.assertEqual(self.record()['session_expires_at'], interrupted['session_expires_at'])
        self.assertEqual(self.record()['state'], 'created')

    def test_unobserved_uncertain_create_does_not_allow_false_clean_or_automatic_retry(self):
        self.run_command('preflight')
        self.cloud.fail_after = 'create-group'
        with self.assertRaises(TimeoutError):
            self.run_command('create')
        self.cloud.resources.clear()
        for command in ('create', 'remove'):
            with self.assertRaises(ValueError):
                self.run_command(command)
        self.assertNotEqual(self.record()['state'], 'removed')
        self.assertEqual(self.cloud.mutations, ['create-group'])

    def test_shared_resources_in_either_group_or_subnet_reject_cleanup_before_mutation(self):
        self.run_command('preflight')
        self.run_command('create')
        before = self.cloud.mutations[:]
        for case in ('extra', 'nodes', 'tagged-foreign-managed', 'untagged-managed', 'pool-type', 'peer', 'tag', 'role'):
            initial = copy.deepcopy((self.cloud.resources, self.cloud.managed, self.cloud.assignments))
            if case == 'extra':
                self.cloud.resources['unexpected'] = {'id':'/foreign'}
            elif case == 'nodes':
                self.cloud.managed.append({'id': self.record()['resource_ids']['nodes'] + '/providers/Other/foreign',
                                           'type':'Other/foreign', 'tags':{}})
            elif case == 'tagged-foreign-managed':
                foreign = dict(self.cloud.managed[1])
                foreign['id'] += '-foreign'
                self.cloud.managed.append(foreign)
            elif case == 'untagged-managed':
                self.cloud.managed[4]['tags'] = {}
            elif case == 'pool-type':
                self.cloud.resources['cluster']['agentPoolProfiles'][0]['type'] = 'VirtualMachines'
            elif case == 'peer':
                self.cloud.resources['vnet']['virtualNetworkPeerings'] = [{'id':'foreign'}]
            elif case == 'tag':
                self.cloud.resources['identity']['tags'] = {}
            else:
                self.cloud.assignments[0]['principalId'] = 'foreign'
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.run_command('remove')
            self.assertEqual(self.cloud.mutations, before)
            self.cloud.resources, self.cloud.managed, self.cloud.assignments = initial

    def test_readiness_and_cluster_identity_guard_install_and_cleanup_context(self):
        self.run_command('preflight')
        self.run_command('create')
        called = []
        def app(repo, root, kubeconfig, deadline):
            called.append(deadline)
            self.assertEqual(repo, ROOT)
            self.assertTrue(kubeconfig.is_file())
            return {'transport':'test'}
        self.cloud.ready = False
        with self.assertRaisesRegex(ValueError, 'schedulable'):
            self.run_command('install', application=app)
        self.assertFalse(called)
        self.cloud.ready = True
        self.run_command('install', application=app)
        with installation.verified_installation(self.path, transport=self.cloud) as record:
            self.assertEqual(record['api_binding']['ca_sha256'], installation.sha(self.cloud.ca))
            with self.assertRaises(BlockingIOError):
                self.run_command('stop')
        self.cloud.uid = '90325123-1234-4321-8765-000000000002'
        with self.assertRaisesRegex(ValueError, 'UID'), installation.verified_installation(self.path, transport=self.cloud, cleanup=True):
            self.fail('wrong namespace reached protected mutation')
        self.cloud.ca = self.cloud.ca.replace(b'SYNTHETIC', b'CHANGED')
        with self.assertRaisesRegex(ValueError, 'CA changed'), installation.verified_installation(self.path, transport=self.cloud):
            self.fail('unexpected CA')

    def test_stop_remove_and_timeout_resumable_confirm_absence(self):
        for command in ('preflight', 'create', 'ready', 'stop'):
            self.run_command(command)
        self.assertEqual(self.run_command('status')['power'], 'Stopped')
        self.cloud.fail_after = 'delete-cluster'
        with self.assertRaises(TimeoutError):
            self.run_command('remove')
        self.assertEqual(self.record()['pending']['cluster'], 'delete')
        snapshot = self.root / 'before-removal.json'
        original = snapshot.read_bytes()
        self.assertEqual(self.record()['before_removal_sha256'], installation.sha(original))
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o400)
        self.assertEqual(json.loads(original)['status']['power'], 'Stopped')
        self.assertIn('not assessed', json.loads(original)['scientific_reset'])
        self.run_command('remove')
        self.assertEqual(snapshot.read_bytes(), original)
        self.assertFalse(self.cloud.resources)
        self.assertEqual(self.record()['state'], 'removed')

    def test_graph_rejects_tagged_foreign_ip_during_first_managed_inventory(self):
        self.run_command('preflight')
        self.cloud.fail_after = 'create-cluster'
        with self.assertRaises(TimeoutError):
            self.run_command('create')
        foreign = dict(self.cloud.managed[1])
        foreign['id'] += '-untied'
        self.cloud.managed.append(foreign)
        before = self.cloud.mutations[:]
        for action in ('create', 'remove'):
            with self.assertRaisesRegex(ValueError, 'not identified by AKS'):
                self.run_command(action)
        self.assertEqual(self.cloud.mutations, before)

    def test_binding_checks_vmss_identity_before_trusting_nic_security_groups(self):
        self.run_command('preflight')
        self.cloud.fail_after = 'create-cluster'
        with self.assertRaises(TimeoutError):
            self.run_command('create')
        before = self.cloud.mutations[:]
        view = self.cloud.vmss_view()
        for reply, reason in (({'securityGroups': view['securityGroups']}, 'scale set ID mismatch'),
                              (dict(view, id=view['id'] + '-other', securityGroups=None), 'scale set ID mismatch'),
                              (dict(view, securityGroups=None), 'invalid scale set NIC security groups'),
                              (dict(view, securityGroups=[*view['securityGroups'], view['id']]), 'foreign resource')):
            with self.subTest(reply=reply), patch.object(self.cloud, 'vmss_view', return_value=reply):
                with self.assertRaisesRegex(installation.Refused, reason):
                    self.run_command('create')
                self.assertNotIn('bound_managed_resources', self.record())
                self.assertEqual(self.cloud.mutations, before)

    def test_machine_evidence_must_cover_distinct_instances_in_one_owned_scale_set(self):
        self.run_command('preflight')
        self.cloud.fail_after = 'create-cluster'
        with self.assertRaises(TimeoutError):
            self.run_command('create')
        before = self.cloud.mutations[:]
        original = self.cloud.machine_page
        for case, error in [('bare-set', 'scale-set instance'), ('standalone-vm', 'scale-set instance'),
                            ('outside-group', 'foreign resource'), ('duplicate', 'duplicate'),
                            ('other-host', 'continuation'), ('other-pool', 'continuation'), ('loop', 'unbounded')]:
            def changed(url):
                page = original(url)
                instance = page['value'][0]['properties']
                if case in ('bare-set', 'standalone-vm') and 'nextLink' in page:
                    return page
                if case == 'bare-set':
                    instance['resourceId'] = self.cloud.managed[0]['id']
                elif case == 'standalone-vm':
                    instance['resourceId'] = self.record()['resource_ids']['nodes'] + '/providers/Microsoft.Compute/virtualMachines/example'
                elif case == 'outside-group':
                    instance['resourceId'] = instance['resourceId'].replace('/resourceGroups/', '/resourceGroups/other-')
                elif case == 'duplicate':
                    instance['resourceId'] = self.cloud.managed[0]['id'] + '/virtualMachines/0'
                elif case == 'other-host':
                    page['nextLink'] = url.replace('management.azure.com', 'example.invalid')
                elif case == 'other-pool':
                    page['nextLink'] = url.replace('/system/', '/other/')
                else:
                    page['nextLink'] = url
                return page
            with self.subTest(case=case), patch.object(self.cloud, 'machine_page', side_effect=changed), self.assertRaisesRegex(ValueError, error):
                self.run_command('remove')
            self.assertEqual(self.cloud.mutations, before)
            self.assertNotIn('bound_managed_resources', self.record())
        expected = {row['id'].lower() for row in self.cloud.managed}
        self.run_command('remove')
        self.assertEqual(set(self.record()['bound_managed_resources']), expected)

    def test_snapshot_error_blocks_delete_not_emergency_stop(self):
        for command in ('preflight', 'create'):
            self.run_command(command)
        with patch.object(installation.Installation, 'snapshot', side_effect=OSError('test disk full')):
            with self.assertRaises(OSError):
                self.run_command('remove')
        self.assertFalse(any(item.startswith('delete-') for item in self.cloud.mutations))
        self.cloud.fail_after = 'stop'
        with self.assertRaises(TimeoutError):
            self.run_command('stop')
        self.assertEqual(self.record()['pending'], {'cluster': 'stop'})
        self.run_command('remove')
        self.assertEqual(self.record()['state'], 'removed')
        self.assertFalse((self.root / 'kubeconfig').exists())
        self.run_command('export')
        evidence = (self.root / 'installation-evidence.json').read_text()
        for value in ('owner_nonce', 'kubeconfig', self.config['subscription_id'], self.config['operator_ipv4_cidr']):
            self.assertNotIn(value, evidence)

    def test_expired_admission_cannot_install_but_can_close_out(self):
        for command in ('preflight', 'create'):
            self.run_command(command)
        with patch.object(time, 'time', return_value=self.record()['session_expires_at'] - 5):
            with self.assertRaisesRegex(ValueError, 'reserve'):
                self.run_command('ready')
            self.run_command('remove')
        self.assertEqual(self.record()['state'], 'removed')
