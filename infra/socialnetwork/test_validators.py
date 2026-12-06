"""Run real validator CLIs with invalid inputs, including optimized Python."""
import copy
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
import yaml
from test_fixture import baseline

HERE = pathlib.Path(__file__).parent


class ValidatorExecution(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)

    def write(self, name, value):
        path = self.root/name
        path.write_text(json.dumps(value))
        return path

    def reject(self, script, args):
        for mode in ('normal', '-O', 'PYTHONOPTIMIZE'):
            with self.subTest(script=script, mode=mode):
                env = dict(os.environ); env.pop('PYTHONOPTIMIZE', None)
                command = [sys.executable]
                if mode == '-O': command.append('-O')
                if mode == 'PYTHONOPTIMIZE': env['PYTHONOPTIMIZE'] = '1'
                result = subprocess.run(command + [str(HERE/script), *map(str, args)],
                                        env=env, capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertNotIn('Verified', result.stdout)
                self.assertNotIn('"equivalent": true', result.stdout)
                if mode != 'normal':
                    self.assertIn('without Python optimization', result.stderr)
                    self.assertEqual(result.stdout, '')

    def render(self):
        return list(yaml.safe_load_all(pathlib.Path(os.environ['P2_RENDER']).read_text()))

    def reject_render(self, docs):
        path = self.root/'rendered.yaml'; path.write_text(yaml.safe_dump_all(docs))
        self.reject('check-render.py', [path, HERE/'images.lock.json', HERE/'probe.yaml'])

    def test_cluster_role_rejected_in_all_modes(self):
        docs = self.render()
        docs.append({'kind': 'ClusterRole', 'metadata': {'name': 'unexpected'}})
        self.reject_render(docs)

    def test_missing_image_consumer_rejected_in_all_modes(self):
        docs = self.render()
        next(d for d in docs if d['kind'] == 'Deployment')['spec']['template']['spec']['containers'] = []
        self.reject_render(docs)

    def test_modified_source_tree_rejected_in_all_modes(self):
        chart = self.root/'chart'; chart.mkdir()
        (chart/'Chart.lock').write_text('dependencies: []\n')
        original = hashlib.sha256((chart/'Chart.lock').read_bytes()).hexdigest()
        tree = hashlib.sha256((original + '  Chart.lock\n').encode()).hexdigest()
        lock = self.write('source.lock.json', {'chart_tree_sha256': tree,
                          'chart_lock_sha256': original, 'packaged_dependencies': []})
        (chart/'tampered.txt').write_text('unexpected source content\n')
        self.reject('check-source.py', [chart, lock])

    def test_logically_different_baselines_rejected_in_all_modes(self):
        left = baseline(); right = copy.deepcopy(left)
        right['posts']['p2_alice']['text'] = 'Different logical contents'
        self.reject('compare-baselines.py', [self.write('left.json', left), self.write('right.json', right)])

    def test_invalid_worker_inventory_rejected_in_all_modes(self):
        nodes = {'items': [{'metadata': {'labels': {'kubernetes.io/hostname': 'synthetic-' + str(i)}},
                           'status': {'nodeInfo': {'architecture': 'arm64'},
                                      'conditions': [{'type': 'Ready', 'status': 'True'}]}} for i in range(2)]}
        self.reject('pull-checks.py', [HERE/'images.lock.json', self.write('nodes.json', nodes)])

    def test_optimization_rejected_before_reading_inputs(self):
        for script in ('check-source.py', 'check-render.py', 'compare-baselines.py', 'pull-checks.py'):
            with self.subTest(script=script):
                result = subprocess.run([sys.executable, '-O', str(HERE/script)],
                                        capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('without Python optimization', result.stderr)
                self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
