#!/usr/bin/env python3
"""Synthetic P2 fixture through nginx's normal HTTP Service; Python stdlib only.

seed: three users, three follow edges, one protected post per user.
check: log in again, add exactly one Alice verification post, and verify preservation.
No HTTP write is retried. Each readback polls at most 10 times, sleeping 2 seconds between unsuccessful
reads (at most 9 sleeps). Each HTTP request uses timeout=15; this is not a
20-second overall deadline. Request errors propagate; only missing content polls.
"""
import argparse
import base64
import http.cookiejar
import json
import pathlib
import re
import time
import urllib.parse
import urllib.request

BASE = 'http://nginx-thrift:8080'
USERS = ['p2_alice', 'p2_bob', 'p2_carol']
PASSWORD = 'synthetic-p2-only'  # Deliberate public test data, never a real credential.


# Existing HTTP assertions must never be disabled by python -O/PYTHONOPTIMIZE.
if not __debug__:
    raise RuntimeError('Run fixture checks without Python optimization')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_json(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'Duplicate JSON field: ' + key)
            result[key] = value
        return result
    return json.loads(text, object_pairs_hook=unique,
                      parse_constant=lambda value: require(False, 'Nonfinite JSON number'))


def validate_post(post, user, identity, text):
    require(set(post) == {'creator', 'media', 'post_id', 'post_type', 'req_id', 'text',
                          'timestamp', 'urls', 'user_mentions'}, 'Post fields differ')
    for key in ('post_id', 'req_id', 'timestamp'):
        require(isinstance(post[key], str) and re.fullmatch(r'-?\d+', post[key]), 'Invalid ' + key)
    require(post['creator'] == {'username': user, 'user_id': identity}, 'Post creator differs')
    require(post['text'] == text and type(post['post_type']) is int and post['post_type'] == 0,
            'Post content differs')
    require(all(post[key] == {} for key in ('media', 'urls', 'user_mentions')), 'Unexpected attachments')


def validate_baseline(baseline):
    require(set(baseline) == {'users', 'posts', 'relationships'}, 'Baseline fields differ')
    for key in baseline:
        require(isinstance(baseline[key], dict) and set(baseline[key]) == set(USERS),
                'Expected all three protected identities in ' + key)
    ids = baseline['users']
    require(all(isinstance(v, str) and re.fullmatch(r'-?\d+', v) for v in ids.values()), 'Invalid user IDs')
    require(len(set(ids.values())) == 3, 'Duplicate user IDs')
    for index, user in enumerate(USERS):
        validate_post(baseline['posts'][user], user, ids[user], 'ReliOps P2 protected post by ' + user)
        require(baseline['relationships'][user] == {
            'follower': [{'follower_id': ids[USERS[(index + 1) % 3]]}],
            'followee': [{'followee_id': ids[USERS[(index - 1) % 3]]}]}, 'Follow cycle differs')
    require(len({p['post_id'] for p in baseline['posts'].values()}) == 3, 'Duplicate protected post IDs')
    return baseline


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self):
        self.cookies = http.cookiejar.CookieJar()
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.cookies), NoRedirect())

    def request(self, path, data=None):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        started = time.monotonic()
        try:
            response = self.http.open(BASE + path, data=body, timeout=15)
        except urllib.error.HTTPError as exc:
            if exc.code not in (301, 302):
                raise RuntimeError(f'{path}: HTTP {exc.code}: {exc.read(1000)!r}') from None
            response = exc
        with response:
            result = response.read(1000000).decode()
            assert response.status in (200, 301, 302), path
        print(json.dumps({'operation': path.split('?')[0], 'status': response.status,
                          'seconds': round(time.monotonic()-started, 4)}), flush=True)
        return result

    def login(self, username):
        self.request('/api/user/login', {'username': username, 'password': PASSWORD})
        token = next(c.value for c in self.cookies if c.name == 'login_token')
        encoded = token.split('.')[1]
        payload = json.loads(base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)))
        assert payload['username'] == username
        return str(payload['user_id'])

    def timeline(self, kind='user'):
        data = json.loads(self.request(f'/api/{kind}-timeline/read?start=0&stop=20'))
        if data == {}:
            return []  # Upstream Lua encodes an empty table as {}.
        assert isinstance(data, list), data
        return data

    def post(self, text):
        result = self.request('/api/post/compose', {'post_type': '0', 'text': text})
        assert 'Successfully upload post' in result, result


def wait_for(client, text, kind='user'):
    for attempt in range(10):
        posts = client.timeline(kind)
        matches = [p for p in posts if p['text'] == text]
        if len(matches) == 1:
            return matches[0]
        assert len(matches) == 0, 'Duplicate logical post'
        if attempt < 9:
            time.sleep(2)
    raise AssertionError('Expected content absent: ' + text)


def connections(clients):
    return {u: {kind: json.loads(c.request('/api/user/get_' + kind))
                for kind in ('follower', 'followee')} for u, c in clients.items()}


def session():
    clients = {u: Client() for u in USERS}
    ids = {u: c.login(u) for u, c in clients.items()}
    return clients, ids


def seed(path):
    assert not path.exists(), 'Refuse to overwrite baseline; reinitialize the owned fixture first'
    for u in USERS:
        Client().request('/api/user/register', {'first_name': u, 'last_name': 'Synthetic',
                                               'username': u, 'password': PASSWORD})
    clients, ids = session()
    # Every author has a follower: the pinned runtime rejected a zero-recipient post.
    follows = {USERS[1]: USERS[0], USERS[2]: USERS[1], USERS[0]: USERS[2]}
    for u, followee in follows.items():
        clients[u].request('/api/user/follow', {'user_name': u, 'followee_name': followee})
    protected = {}
    for u, c in clients.items():
        text = 'ReliOps P2 protected post by ' + u
        c.post(text)
        protected[u] = wait_for(c, text)
    wait_for(clients[USERS[1]], protected[USERS[0]]['text'], 'home')
    relationships = connections(clients)
    def linked(user, kind):
        rows = relationships[user][kind]
        return sorted(row[kind + '_id'] for row in rows) if rows else []
    for u, followee in follows.items():
        assert linked(u, 'followee') == [ids[followee]]
        follower = next(who for who, target in follows.items() if target == u)
        assert linked(u, 'follower') == [ids[follower]]
    baseline = {'users': ids, 'posts': protected, 'relationships': relationships}
    validate_baseline(baseline)
    path.write_text(json.dumps(baseline, sort_keys=True, indent=2)+'\n')
    print(json.dumps({'result': 'seed-passed', 'protected_users': 3, 'protected_posts': 3,
                      'relationships_created': 3}), flush=True)


def check(path, token):
    baseline = validate_baseline(load_json(path.read_text()))
    require(re.fullmatch(r'[A-Za-z0-9-]{1,80}', token), 'Invalid verification token')
    # One attempt per initialization, reserved before any HTTP operation. A failed
    # or ambiguous write requires evidence capture and clean initialization.
    with path.with_suffix('.check-attempt.json').open('x') as attempt:
        attempt.write(json.dumps({'token': token}) + '\n')
    clients, ids = session()
    assert ids == baseline['users'], 'User identity changed'
    assert connections(clients) == baseline['relationships'], 'Relationships changed before probe'
    text = 'ReliOps P2 verification ' + token
    assert not any(p['text'] == text for p in clients[USERS[0]].timeline()), 'Probe token already used'
    previous = clients[USERS[0]].timeline()
    require(previous == [baseline['posts'][USERS[0]]], 'Expected a clean one-check initialization')
    previous_ids = {p['post_id'] for p in previous}
    clients[USERS[0]].post(text)
    created = wait_for(clients[USERS[0]], text)
    home = wait_for(clients[USERS[1]], text, 'home')
    validate_post(created, USERS[0], ids[USERS[0]], text)
    require(created['post_id'] not in previous_ids, 'Readback is not a new post')
    assert created == home, 'User/home timeline content differs'
    for u, c in clients.items():
        old = baseline['posts'][u]
        posts = c.timeline()
        assert [p for p in posts if p['post_id'] == old['post_id']] == [old], 'Protected post changed'
    assert connections(clients) == baseline['relationships'], 'Relationships changed after probe'
    # A fresh login also tests protected user credentials after verification writes.
    _, after_ids = session()
    assert after_ids == baseline['users']
    print(json.dumps({'result': 'check-passed', 'created_post': created,
                      'protected_users': 3, 'protected_posts': 3,
                      'unrelated_carol_timeline': 'passed', 'relationships': 'unchanged'}), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['seed', 'check', 'validate-baseline'])
    p.add_argument('baseline', type=pathlib.Path)
    p.add_argument('--token', default='write-1')
    a = p.parse_args()
    if a.mode == 'validate-baseline':
        validate_baseline(load_json(a.baseline.read_text()))
        print('Validated complete three-user follow-cycle baseline.')
    elif a.mode == 'seed':
        seed(a.baseline)
    else:
        check(a.baseline, a.token)
