"""Exercise reset ownership/failed-read guards with local command stubs only."""
import json
import os
import pathlib
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).parent


class ResetBoundary(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        stub = self.root/'client'
        stub.write_text('''#!/usr/bin/env python3
import json, os, pathlib, sys
root = pathlib.Path(os.environ['STUB_ROOT']); args = sys.argv[1:]
with (root/'calls').open('a') as out: out.write(json.dumps(args) + '\\n')
mode = os.environ.get('STUB_MODE', '')
if 'list' in args:
    if '--all' in args: raise SystemExit('Helm 4 rejects --all')
    if mode == 'read-failure': sys.exit(1)
    print(json.dumps([{'name': 'reliops-dev', 'namespace': 'reliops-socialnetwork-dev'}]) if mode in ('release', 'wrong-release-owner') else '[]'); sys.exit()
if 'uninstall' in args or 'delete' in args: sys.exit()
if 'manifest' in args:
    print(pathlib.Path(os.environ['P2_RENDER']).read_text()); sys.exit()
if 'status' in args: print('{}'); sys.exit()
if any(a.startswith(('deployment/', 'service/', 'configmap/')) and a != 'configmap/p2-fixture' for a in args):
    print(json.dumps({'metadata': {'labels': {'app.kubernetes.io/managed-by': 'Helm'}, 'annotations': {
        'meta.helm.sh/release-name': 'other' if mode == 'wrong-release-owner' else 'reliops-dev',
        'meta.helm.sh/release-namespace': 'reliops-socialnetwork-dev'}}})); sys.exit()
if 'namespace' in args:
    print(json.dumps({'metadata': {'labels': {'reliops-task': 'other' if mode == 'namespace' else 'p2', 'app.kubernetes.io/part-of': 'reliops'}}})); sys.exit()
if 'pod/fixture-probe' in args or 'configmap/p2-fixture' in args:
    if mode == 'unowned': print(json.dumps({'metadata': {'labels': {'reliops-task': 'other'}}}))
    sys.exit()
if 'pods' in args or 'events' in args: print('{"items": []}'); sys.exit()
raise SystemExit('Unexpected stub command')
'''); stub.chmod(0o755)
        (self.root/'kubectl').symlink_to(stub)
        self.env = dict(os.environ, STUB_ROOT=str(self.root), KUBECONFIG='/private/test-only',
                        P2_CONTEXT='withheld-cluster-name.invalid', P2_PYTHON=os.sys.executable,
                        P2_HELM=str(stub), PATH=str(self.root)+os.pathsep+os.environ['PATH'])

    def run_reset(self, mode=''):
        self.env['STUB_MODE'] = mode
        return subprocess.run(['bash', str(HERE/'reset.sh'), str(self.root/'evidence')],
                              env=self.env, capture_output=True, text=True)

    def test_absent_owned_release_and_helpers(self):
        result = self.run_reset()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = (self.root/'calls').read_text()
        self.assertNotIn('uninstall', calls)
        self.assertNotIn('--all', calls)

    def test_pinned_helm_list_flags_parse_without_cluster(self):
        helm = os.environ.get('P2_HELM')
        self.assertTrue(helm, 'Set P2_HELM to the pinned Helm 4.3.1 binary')
        result = subprocess.run([helm, 'list', '--filter', '^reliops-dev$', '-o', 'json',
                                 '--kubeconfig', str(self.root/'missing-kubeconfig')],
                                capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('unknown flag', result.stderr)
        self.assertIn('missing-kubeconfig', result.stderr)

    def test_unowned_helper_refuses_cleanup(self):
        self.assertNotEqual(self.run_reset('unowned').returncode, 0)
        self.assertNotIn('delete', (self.root/'calls').read_text())

    def test_wrong_namespace_refuses_cleanup(self):
        self.assertNotEqual(self.run_reset('namespace').returncode, 0)
        self.assertNotIn('delete', (self.root/'calls').read_text())

    def test_reviewed_owned_release_uninstall(self):
        result = self.run_reset('release')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('uninstall', (self.root/'calls').read_text())

    def test_wrong_release_object_owner_blocks_uninstall(self):
        result = self.run_reset('wrong-release-owner')
        self.assertNotEqual(result.returncode, 0)
        calls = (self.root/'calls').read_text()
        self.assertNotIn('uninstall', calls)
        self.assertNotIn('delete', calls)

    def test_failed_release_read_is_not_absence(self):
        self.assertNotEqual(self.run_reset('read-failure').returncode, 0)
        self.assertNotIn('delete', (self.root/'calls').read_text())


if __name__ == '__main__':
    unittest.main()
