"""Offline fixture and actual shell-boundary regressions; no cluster clients run."""
import contextlib
import copy
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import fixture
import protected_records as records

HERE = pathlib.Path(__file__).parent


def baseline():
    users = {u: str(i + 1) for i, u in enumerate(fixture.USERS)}
    return {'users': users, 'posts': {
        u: {'post_id': str(100 + i), 'timestamp': '1000', 'req_id': '2000',
            'creator': {'user_id': users[u], 'username': u}, 'post_type': 0,
            'text': 'ReliOps P2 protected post by ' + u, 'urls': {}, 'user_mentions': {}, 'media': {}}
        for i, u in enumerate(fixture.USERS)}, 'relationships': {
        u: {'follower': [{'follower_id': users[fixture.USERS[(i + 1) % 3]]}],
            'followee': [{'followee_id': users[fixture.USERS[(i - 1) % 3]]}]}
        for i, u in enumerate(fixture.USERS)}}


def mongo_post(post, index):
    row = copy.deepcopy(post)
    row['_id'] = {'$oid': f'{index:024x}'}
    for key in ('post_id', 'timestamp', 'req_id'):
        row[key] = {'$numberLong': post[key]}
    row['creator']['user_id'] = {'$numberLong': post['creator']['user_id']}
    for key in ('urls', 'user_mentions', 'media'):
        row[key] = []
    return row


def capture(b, token=None):
    users = [{'_id': {'$oid': f'{i + 10:024x}'}, 'user_id': {'$numberLong': b['users'][u]},
              'username': u, 'first_name': u, 'last_name': 'Synthetic',
              'salt': 'synthetic-salt', 'password': 'synthetic-hash'} for i, u in enumerate(fixture.USERS)]
    posts = [mongo_post(p, i + 20) for i, p in enumerate(b['posts'].values())]
    if token:
        p = copy.deepcopy(b['posts'][fixture.USERS[0]])
        p.update(post_id='999', text='ReliOps P2 verification ' + token)
        posts.append(mongo_post(p, 30))
    return {'binding': records.binding(b), 'users': users, 'posts': posts, 'verification_token': token}


def shell_lines(rows):
    # Exercise the wrappers emitted by the pinned legacy mongo shell, not just JSON.
    import re
    text = '\n'.join(json.dumps(r) for r in rows) + '\n'
    text = re.sub(r'\{"\$numberLong": "(-?\d+)"\}', r'NumberLong("\1")', text)
    return re.sub(r'\{"\$oid": "([0-9a-f]{24})"\}', r'ObjectId("\1")', text)


class Preservation(unittest.TestCase):
    def setUp(self):
        self.base = baseline()
        self.before = capture(self.base)
        self.after = capture(self.base, 'write-1')

    def test_complete_records_and_allowed_verification(self):
        records.compare(self.base, self.before, self.after)
        self.assertEqual(records.parse_records(shell_lines(self.before['users'])), self.before['users'])

    def test_empty_and_incomplete_sets(self):
        for field in ('users', 'posts'):
            for size in (0, 1, 2):
                with self.subTest(field=field, size=size):
                    bad = copy.deepcopy(self.before); bad[field] = bad[field][:size]
                    with self.assertRaises(ValueError):
                        records.compare(self.base, bad, bad)

    def test_wrong_and_duplicate_identities(self):
        for field, key, value in [('users', 'username', 'other'), ('users', 'user_id', {'$numberLong': '99'}),
                                  ('posts', 'post_id', {'$numberLong': '99'})]:
            with self.subTest(field=field, key=key):
                bad = copy.deepcopy(self.before); bad[field][0][key] = value
                with self.assertRaises(ValueError):
                    records.validate_snapshot(self.base, bad)
        for field in ('users', 'posts'):
            bad = copy.deepcopy(self.before); bad[field][1] = copy.deepcopy(bad[field][0])
            with self.assertRaises(ValueError):
                records.validate_snapshot(self.base, bad)

    def test_missing_required_fields(self):
        for field, key in [('users', 'salt'), ('posts', 'timestamp')]:
            bad = copy.deepcopy(self.before); del bad[field][0][key]
            with self.assertRaises((KeyError, ValueError)):
                records.validate_snapshot(self.base, bad)

    def test_filter_cannot_hide_changed_seed(self):
        bad = copy.deepcopy(self.after)
        bad['posts'][0]['text'] = 'ReliOps P2 verification write-1'
        with self.assertRaises(ValueError):
            records.validate_snapshot(self.base, bad)
        bad = copy.deepcopy(self.after); bad['users'][0]['username'] = 'renamed'
        with self.assertRaises(ValueError):
            records.validate_snapshot(self.base, bad)

    def test_complete_contents_including_incidental_fields(self):
        for field, key, value in [('users', 'salt', 'changed'), ('users', 'new_field', 'added'),
                                  ('posts', '_id', {'$oid': 'f' * 24})]:
            bad = copy.deepcopy(self.after); bad[field][0][key] = value
            with self.assertRaises(ValueError):
                records.compare(self.base, self.before, bad)

    def test_wrong_initialization_or_target(self):
        for key in ('baseline_sha256', 'context', 'namespace', 'targets'):
            bad = copy.deepcopy(self.after); bad['binding'][key] = 'wrong'
            with self.assertRaises(ValueError):
                records.compare(self.base, self.before, bad)

    def test_malformed_output_and_duplicate_json_fields(self):
        for value in ('', '\n', 'not-json', '{', '{}\nwarning', '{"x":1,"x":2}',
                      '{"x": NaN}', '{"x": NumberLong(bad)}'):
            with self.subTest(value=value), self.assertRaises((ValueError, TypeError)):
                records.parse_records(value)
        text = '{"text":"ObjectId(\\"abcdefabcdefabcdefabcdef\\")"}'
        self.assertEqual(records.parse_records(text)[0]['text'], 'ObjectId("abcdefabcdefabcdefabcdef")')

    def test_baseline_contract_rejects_incomplete_and_wrong_membership(self):
        for key in self.base:
            bad = copy.deepcopy(self.base); bad[key].pop(fixture.USERS[0])
            with self.assertRaises(ValueError):
                fixture.validate_baseline(bad)
        bad = copy.deepcopy(self.base); bad['relationships'][fixture.USERS[0]]['followee'] = []
        with self.assertRaises(ValueError):
            fixture.validate_baseline(bad)


class ShellBoundary(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.base = baseline(); (self.root/'baseline.json').write_text(json.dumps(self.base))
        self.good = capture(self.base)
        for field in ('users', 'posts'):
            (self.root/(field + '.txt')).write_text(shell_lines(self.good[field]))
        stub = self.root/'kubectl'
        stub.write_text('''#!/usr/bin/env python3
import os, pathlib, sys
root = pathlib.Path(os.environ['STUB_ROOT'])
a = sys.argv[1:]
assert a[:8] == ['--kubeconfig', '/private/test-only', '--context', 'withheld-cluster-name.invalid', '--request-timeout=20s', '-n', 'reliops-socialnetwork-dev', 'exec']
kind = 'users' if a[8] == 'deployment/user-mongodb' else 'posts'
assert a[8] == ('deployment/user-mongodb' if kind == 'users' else 'deployment/post-storage-mongodb')
assert a[9:14] == ['--', 'mongo', '--quiet', '--eval', a[-1]]
expected = 'db.getSiblingDB("user").user' if kind == 'users' else 'db.getSiblingDB("post").post'
assert a[-1] == expected + '.find({}).sort({_id:1}).limit(6).forEach(printjsononeline)'
print((root/(kind + '.txt')).read_text(), end='')
sys.exit(int(os.environ.get('STUB_EXIT', '0')))
'''); stub.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ['PATH'],
                        STUB_ROOT=str(self.root), P2_PYTHON=sys.executable,
                        KUBECONFIG='/private/test-only', P2_CONTEXT=records.CONTEXT)

    def run_capture(self):
        return subprocess.run(['bash', str(HERE/'protected-records.sh'), str(self.root/'baseline.json'),
                               str(self.root/'published')], env=self.env, capture_output=True, text=True)

    def test_real_shell_publishes_only_valid_capture(self):
        result = self.run_capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        records.validate_snapshot(self.base, json.loads((self.root/'published/snapshot.json').read_text()))

    def test_command_failure_does_not_publish_even_with_valid_stdout(self):
        self.env['STUB_EXIT'] = '1'
        result = self.run_capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root/'published').exists())
        self.assertEqual(len(list(self.root.glob('published.pending.*/users.txt'))), 1)

    def test_timeout_propagates(self):
        timeout = self.root/'timeout'; timeout.write_text('#!/bin/sh\nexit 124\n'); timeout.chmod(0o755)
        self.assertEqual(self.run_capture().returncode, 124)
        self.assertFalse((self.root/'published').exists())

    def test_parser_failure_propagates_through_shell(self):
        for bad in ('', 'garbage', '{}\n{}\n{}\n', shell_lines(self.good['users'][:2])):
            with self.subTest(bad=bad):
                (self.root/'users.txt').write_text(bad)
                self.assertNotEqual(self.run_capture().returncode, 0)
                self.assertFalse((self.root/'published').exists())

    def test_no_stale_output_reuse(self):
        self.assertEqual(self.run_capture().returncode, 0)
        old = (self.root/'published/snapshot.json').read_bytes()
        self.env['STUB_EXIT'] = '1'
        result = self.run_capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Refusing to reuse evidence', result.stderr)
        self.assertEqual((self.root/'published/snapshot.json').read_bytes(), old)

    def test_wrong_context_rejected_before_commands(self):
        self.env['P2_CONTEXT'] = 'wrong'
        self.assertNotEqual(self.run_capture().returncode, 0)
        self.assertFalse((self.root/'published').exists())


class WriteCheck(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = pathlib.Path(self.temp.name)/'baseline.json'
        self.base = baseline(); self.path.write_text(json.dumps(self.base))
        self.posts = {u: [copy.deepcopy(p)] for u, p in self.base['posts'].items()}
        self.writes = []
        owner = self
        class Client:
            def __init__(self, user): self.user = user
            def timeline(self, kind='user'):
                return owner.posts[fixture.USERS[0] if kind == 'home' else self.user]
            def post(self, text):
                owner.writes.append(text)
                p = copy.deepcopy(owner.base['posts'][fixture.USERS[0]])
                p.update(post_id='999', text=text)
                owner.posts[self.user].insert(0, p)
        self.clients = {u: Client(u) for u in fixture.USERS}

    def run_check(self):
        with patch.object(fixture, 'session', return_value=(self.clients, self.base['users'])), \
             patch.object(fixture, 'connections', return_value=self.base['relationships']), \
             contextlib.redirect_stdout(io.StringIO()):
            fixture.check(self.path, 'write-1')

    def test_new_write_reads_user_home_and_preserves_baseline(self):
        self.run_check(); self.assertEqual(len(self.writes), 1)
        with self.assertRaises(FileExistsError): self.run_check()
        self.assertEqual(len(self.writes), 1)

    def test_preexisting_matching_token_cannot_pass(self):
        p = copy.deepcopy(self.posts[fixture.USERS[0]][0])
        p.update(post_id='999', text='ReliOps P2 verification write-1')
        self.posts[fixture.USERS[0]].append(p)
        with self.assertRaises(AssertionError): self.run_check()
        self.assertEqual(self.writes, [])

    def test_ambiguous_failed_write_is_never_retried(self):
        with patch.object(self.clients[fixture.USERS[0]], 'post', side_effect=RuntimeError('HTTP 500 after partial write')) as write:
            with self.assertRaises(RuntimeError): self.run_check()
            with self.assertRaises(FileExistsError): self.run_check()
            self.assertEqual(write.call_count, 1)

    def test_changed_unrelated_timeline_rejected(self):
        self.posts[fixture.USERS[2]][0]['text'] = 'changed'
        with self.assertRaises(AssertionError): self.run_check()


if __name__ == '__main__':
    unittest.main()
