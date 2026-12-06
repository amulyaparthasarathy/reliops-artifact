#!/usr/bin/env python3
"""Strict private Mongo snapshots. No database writes; no eval of shell output."""
import argparse
import hashlib
import json
import pathlib
import re
from fixture import USERS, load_json, require, validate_baseline, validate_post

CONTEXT = 'withheld-cluster-name.invalid'
NAMESPACE = 'reliops-socialnetwork-dev'
TARGETS = {'users': ['deployment/user-mongodb', 'user', 'user'],
           'posts': ['deployment/post-storage-mongodb', 'post', 'post']}
# Match JSON strings first: wrapper-like text INSIDE a string stays unchanged.
TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|ObjectId\("([0-9a-f]{24})"\)|NumberLong\((?:"(-?\d+)"|(-?\d+))\)')


def parse_records(text):
    require(bool(text.strip()), 'Empty Mongo output')
    def replace(match):
        if match[1] is not None:
            return json.dumps({'$oid': match[1]})
        if match[2] is not None or match[3] is not None:
            return json.dumps({'$numberLong': match[2] or match[3]})
        return match[0]
    rows = [load_json(TOKEN.sub(replace, line)) for line in text.splitlines()]
    require(all(isinstance(r, dict) for r in rows), 'Expected complete document lines')
    return rows


def number(value):
    require(isinstance(value, dict) and set(value) == {'$numberLong'}, 'Expected BSON int64')
    require(isinstance(value['$numberLong'], str) and
            re.fullmatch(r'-?\d+', value['$numberLong']) is not None, 'Invalid BSON int64')
    return value['$numberLong']


def oid(row):
    value = row['_id']
    require(isinstance(value, dict) and set(value) == {'$oid'} and
            re.fullmatch(r'[0-9a-f]{24}', value['$oid']) is not None, 'Invalid ObjectId')
    return value['$oid']


def api_post(row):
    require(set(row) == {'_id', 'post_id', 'timestamp', 'text', 'req_id', 'post_type',
                         'creator', 'urls', 'user_mentions', 'media'}, 'Post fields differ')
    result = dict(row)
    del result['_id']
    for key in ('post_id', 'timestamp', 'req_id'):
        result[key] = number(row[key])
    require(set(row['creator']) == {'user_id', 'username'}, 'Creator fields differ')
    result['creator'] = dict(row['creator'], user_id=number(row['creator']['user_id']))
    for key in ('urls', 'user_mentions', 'media'):
        require(row[key] == [], 'Unexpected protected post attachments')
        result[key] = {}  # The pinned HTTP Lua path encodes empty arrays as {}.
    return result


def validate_records(baseline, users, posts, token=None):
    validate_baseline(baseline)
    require(len(users) == 3 and len(posts) == (4 if token else 3), 'Incomplete/unexpected membership')
    require(len({oid(r) for r in users}) == 3, 'Duplicate user ObjectId')
    require(len({oid(r) for r in posts}) == len(posts), 'Duplicate post ObjectId')
    by_user = {}
    for row in users:
        require({'_id', 'user_id', 'username', 'first_name', 'last_name', 'salt', 'password'} <= set(row),
                'Missing user fields')
        name = row['username']
        require(name in USERS and name not in by_user, 'Wrong/duplicate username')
        require(number(row['user_id']) == baseline['users'][name], 'User identity changed')
        require(row['first_name'] == name and row['last_name'] == 'Synthetic', 'User content changed')
        require(all(isinstance(row[k], str) and row[k] for k in ('salt', 'password')), 'Missing account fields')
        by_user[name] = row
    require(set(by_user) == set(USERS), 'Missing protected user')
    expected = {p['post_id']: p for p in baseline['posts'].values()}
    protected, verification, seen = {}, [], set()
    for row in posts:
        post = api_post(row)
        identity = post['post_id']
        require(identity not in seen, 'Duplicate post identity')
        seen.add(identity)
        if identity in expected:
            require(post == expected[identity], 'Protected post content changed')
            protected[identity] = row
        else:
            require(bool(token), 'Unexpected post')
            validate_post(post, USERS[0], baseline['users'][USERS[0]], 'ReliOps P2 verification ' + token)
            verification.append(row)
    require(set(protected) == set(expected), 'Missing protected seed post')
    require(len(verification) == (1 if token else 0), 'Verification post membership differs')
    return by_user, protected


def binding(baseline):
    return {'context': CONTEXT, 'namespace': NAMESPACE, 'targets': TARGETS,
            'baseline_sha256': hashlib.sha256(json.dumps(baseline, sort_keys=True).encode()).hexdigest()}


def validate_snapshot(baseline, snapshot):
    require(set(snapshot) == {'binding', 'users', 'posts', 'verification_token'}, 'Invalid snapshot envelope')
    require(snapshot['binding'] == binding(baseline), 'Wrong initialization or target binding')
    token = snapshot['verification_token']
    require(token is None or (isinstance(token, str) and re.fullmatch(r'[A-Za-z0-9-]{1,80}', token)),
            'Invalid verification token')
    return validate_records(baseline, snapshot['users'], snapshot['posts'], token)


def compare(baseline, before, after):
    left = validate_snapshot(baseline, before)
    right = validate_snapshot(baseline, after)
    require(before['verification_token'] is None and bool(after['verification_token']), 'Expected before/after snapshots')
    require(left == right, 'Complete protected records changed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['capture', 'compare'])
    parser.add_argument('baseline', type=pathlib.Path)
    parser.add_argument('first', type=pathlib.Path)
    parser.add_argument('second', type=pathlib.Path)
    parser.add_argument('--token')
    args = parser.parse_args()
    baseline = load_json(args.baseline.read_text())
    validate_baseline(baseline)
    if args.mode == 'capture':
        snapshot = {'binding': binding(baseline), 'verification_token': args.token,
                    'users': parse_records((args.first/'users.txt').read_text()),
                    'posts': parse_records((args.first/'posts.txt').read_text())}
        validate_snapshot(baseline, snapshot)
        with args.second.open('x') as output:
            output.write(json.dumps(snapshot, sort_keys=True, indent=2) + '\n')
        print('Validated three protected users and three protected seed posts.')
    else:
        compare(baseline, load_json(args.first.read_text()), load_json(args.second.read_text()))
        print('Complete protected records preserved; initialization binding verified.')


if __name__ == '__main__':
    main()
