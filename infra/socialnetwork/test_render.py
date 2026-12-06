"""Negative controls for the reviewed deployment boundary; no cluster access."""
import copy
import importlib.util
import json
import os
import pathlib
import unittest
import yaml

HERE = pathlib.Path(__file__).parent
spec = importlib.util.spec_from_file_location('check_render', HERE/'check-render.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RenderBoundary(unittest.TestCase):
    def setUp(self):
        self.docs = list(yaml.safe_load_all(pathlib.Path(os.environ['P2_RENDER']).read_text()))
        self.lock = json.loads((HERE/'images.lock.json').read_text())
        self.deployment = next(d for d in self.docs if d['kind'] == 'Deployment')
        self.helper = yaml.safe_load((HERE/'probe.yaml').read_text())
        self.pod = self.deployment['spec']['template']['spec']

    def reject(self):
        with self.assertRaises(AssertionError):
            module.check(self.docs, self.lock, self.helper)

    def test_reviewed_render(self):
        self.assertEqual(module.check(self.docs, self.lock, self.helper)['Deployment'], 27)

    def test_helper_pin(self):
        self.helper['spec']['containers'][0]['image'] = 'python:latest'
        self.reject()

    def test_helper_host_mount(self):
        self.helper['spec']['volumes'].append({'name': 'host', 'hostPath': {'path': '/'}})
        self.reject()

    def test_cluster_permission(self):
        self.docs.append({'kind': 'ClusterRole', 'metadata': {'name': 'unexpected'}})
        self.reject()

    def test_public_service(self):
        next(d for d in self.docs if d['kind'] == 'Service')['spec']['type'] = 'LoadBalancer'
        self.reject()

    def test_host_mount(self):
        self.pod['volumes'].append({'name': 'host', 'hostPath': {'path': '/'}})
        self.reject()

    def test_mutable_image(self):
        self.pod['containers'][0]['image'] = 'docker.io/library/mongo:latest'
        self.reject()

    def test_uninventoried_sidecar(self):
        self.pod['containers'].append(copy.deepcopy(self.pod['containers'][0]))
        self.pod['containers'][-1]['name'] = 'unexpected'
        self.reject()

    def test_privileged_container(self):
        self.pod['containers'][0]['securityContext'] = {'privileged': True}
        self.reject()

    def test_token_mount(self):
        self.pod['automountServiceAccountToken'] = True
        self.reject()

    def test_missing_resource_limit(self):
        del self.pod['containers'][0]['resources']['limits']['memory']
        self.reject()

    def test_hook(self):
        self.deployment['metadata']['annotations'] = {'helm.sh/hook': 'post-install'}
        self.reject()


if __name__ == '__main__':
    unittest.main()
