"""Exact-reference metadata refresh with fake crane responses; no network access."""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import yaml

HERE = pathlib.Path(__file__).parent
spec = importlib.util.spec_from_file_location('inspect_images', HERE/'inspect-images.py')
inspector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inspector)


class ImageInspection(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.output = self.root/'metadata.json'
        self.lock = json.loads((HERE/'images.lock.json').read_text())
        self.helper = next(r for r in self.lock['images'] if '/library/python:' in r['original'])
        self.calls = []
        self.timeout = False

    def registry(self, args, **kwargs):
        self.assertEqual(kwargs['timeout'], 60)
        operation, ref = args[1:]
        self.calls.append((operation, ref))
        # A moved mutable tag deliberately points elsewhere. It must never be queried.
        if ref == self.helper['original']:
            return 'sha256:' + 'f' * 64
        record = next(r for r in self.lock['images'] if ref in
                      (r['effective'], r['repository'] + '@' + r['amd64_digest']))
        if self.timeout and ref == self.helper['effective']:
            raise subprocess.TimeoutExpired(args, 60, stderr=b'registry timed out: \xff' + b'x' * 3000)
        if operation == 'digest':
            return record['resolved_digest']
        if operation == 'config':
            return json.dumps({'os': 'linux', 'architecture': 'amd64'})
        if operation == 'manifest':
            if ref == record['effective'] and record['index_digest']:
                return json.dumps({'schemaVersion': 2, 'mediaType': record['media_type'],
                                   'manifests': [{'digest': record['amd64_digest'],
                                                  'platform': {'os': 'linux', 'architecture': 'amd64'}}]})
            return json.dumps({'schemaVersion': 2, 'mediaType': record['amd64_media_type']})
        self.fail('Unexpected crane operation: ' + operation)

    def run_inspector(self, helper=None):
        args = [os.environ['P2_RENDER'], str(self.output), '--crane', 'fake-crane',
                '--helper', str(helper or HERE/'probe.yaml'), '--lock', str(HERE/'images.lock.json')]
        with patch.object(inspector.subprocess, 'check_output', side_effect=self.registry), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                inspector.main(args)
        return result.exception.code

    def test_moved_helper_tag_cannot_change_inspected_image(self):
        self.assertEqual(self.run_inspector(), 0)
        result = json.loads(self.output.read_text())['images']
        self.assertEqual(len(result), 9)
        self.assertTrue(all(r['metadata_status'] == 'passed' for r in result))
        self.assertTrue(all('@sha256:' in ref for _, ref in self.calls))
        self.assertNotIn(('digest', self.helper['original']), self.calls)
        actual = next(r for r in result if r['original'] == self.helper['original'])
        for key in ('original', 'effective', 'resolved_digest', 'index_digest', 'amd64_digest', 'consumers'):
            self.assertEqual(actual[key], self.helper[key])
        self.assertIn(('digest', self.helper['effective']), self.calls)

    def test_helper_manifest_mismatch_fails_before_registry(self):
        helper = yaml.safe_load((HERE/'probe.yaml').read_text())
        helper['spec']['containers'][0]['image'] = self.helper['original']
        path = self.root/'probe.yaml'; path.write_text(yaml.safe_dump(helper))
        with self.assertRaisesRegex(ValueError, 'differ from images.lock.json'):
            self.run_inspector(path)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.output.exists())

    def test_timeout_byte_stderr_preserves_valid_partial_json(self):
        self.timeout = True
        self.assertNotEqual(self.run_inspector(), 0)
        result = json.loads(self.output.read_text())['images']
        failed = next(r for r in result if r['effective'] == self.helper['effective'])
        self.assertEqual(len(result), 9)
        self.assertEqual(sum(r['metadata_status'] == 'passed' for r in result), 8)
        self.assertTrue(all(r['metadata_status'] == 'passed' for r in result[:3]))
        self.assertEqual(failed['metadata_status'], 'blocked')
        self.assertEqual(failed['error_type'], 'timeout')
        self.assertEqual(failed['failed_reference'], self.helper['effective'])
        self.assertEqual(failed['original'], self.helper['original'])
        self.assertIsInstance(failed['error'], str)
        self.assertLessEqual(len(failed['error']), 2000)
        self.assertIn('\ufffd', failed['error'])


if __name__ == '__main__':
    unittest.main()
