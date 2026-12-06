import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/portable'))
from application import check_admitted_images


class AdmittedImages(unittest.TestCase):
    def test_admission_must_preserve_the_intended_container_inventory(self):
        intended = {'kind': 'Deployment', 'spec': {'template': {'spec': {'containers': [
            {'name': 'service', 'image': 'example.invalid/fixture@sha256:' + 'f' * 64, 'imagePullPolicy': 'Always'}]}}}}
        live = copy.deepcopy(intended)
        spec = live['spec']['template']['spec']
        spec['dnsPolicy'] = 'ClusterFirst'
        check_admitted_images(intended, live)
        for group in ('initContainers', 'ephemeralContainers'):
            spec[group] = [dict(spec['containers'][0], name='injected')]
            with self.assertRaisesRegex(ValueError, 'inventory differs'):
                check_admitted_images(intended, live)
            del spec[group]
        spec['containers'][0]['image'] = 'example.invalid/fixture:latest'
        with self.assertRaisesRegex(ValueError, 'inventory differs'):
            check_admitted_images(intended, live)
