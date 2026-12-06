"""Namespace-local application/DB transport; run the distributed fixture workers unchanged."""

import base64
from collections import defaultdict
from contextlib import redirect_stdout
from hashlib import sha256
from http.cookiejar import Cookie
import importlib.util
import io
import json
from pathlib import Path
import re
import sys
import tarfile
from types import SimpleNamespace
from unittest.mock import patch


def number(value):
    return {'$numberLong': str(value)}


def oid(value):
    return {'$oid': f'{value:024x}'}


def module(path):
    spec = importlib.util.spec_from_file_location('synthetic_' + path.stem, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


class SocialNetwork:
    def __init__(self, state, reachable_service):
        self.state = state
        state.mkdir()
        self.reachable = reachable_service
        self.users, self.posts, self.edges = {}, [], []
        self.timeline = defaultdict(list)
        self.home = defaultdict(list)
        self.fences = set()

    def new_post(self, user, data):
        if not self.reachable() or self.fences:
            raise RuntimeError('compose path unavailable')
        identity = str(1000 + len(self.posts))
        row = {'post_id': identity, 'req_id': identity, 'timestamp': str(2000 + len(self.posts)),
               'creator': {'username': user, 'user_id': self.users[user]['user_id']['$numberLong']},
               'media': {}, 'user_mentions': {}, 'urls': {}, 'post_type': int(data['post_type']), 'text': data['text']}
        self.posts.append(row)
        self.timeline[user].insert(0, row)
        for follower, author, _ in self.edges:
            if author == user:
                self.home[follower].insert(0, row)

    def request(self, client, path, data):
        if path == '/api/user/register':
            name = data['username']
            assert name not in self.users and not self.fences
            identity = 100 + len(self.users)
            self.users[name] = dict(data, _id=oid(identity), user_id=number(identity), salt='synthetic',
                                    password=sha256(data['password'].encode()).hexdigest())
            return 'registered'
        if path == '/api/user/login':
            name = data['username']
            assert self.users[name]['password'] == sha256(data['password'].encode()).hexdigest()
            payload = dict(username=name, user_id=self.users[name]['user_id']['$numberLong'])
            value = 'test.' + base64.urlsafe_b64encode(json.dumps(payload).encode()).decode() + '.test'
            client.cookies.set_cookie(Cookie(0, 'login_token', value, None, False, 'nginx-thrift', False,
                                             False, '/', True, False, None, True, None, None, {}))
            client.test_identity = name
            return 'logged in'
        user = client.test_identity
        if path == '/api/user/follow':
            assert not self.fences and data['user_name'] == user and data['followee_name'] in self.users
            self.edges.append((user, data['followee_name'], str(5000 + len(self.edges))))
            return 'followed'
        if path == '/api/post/compose':
            self.new_post(user, data)
            return 'Successfully upload post'
        if path in ('/api/user/get_follower', '/api/user/get_followee'):
            kind = path.rsplit('_', 1)[1]
            names = [left for left, right, _ in self.edges if right == user] if kind == 'follower' else [
                right for left, right, _ in self.edges if left == user]
            return json.dumps([{kind + '_id': self.users[name]['user_id']['$numberLong']} for name in names])
        if path in ('/api/user-timeline/read?start=0&stop=20', '/api/home-timeline/read?start=0&stop=20'):
            return json.dumps((self.home if '/home-' in path else self.timeline)[user])
        raise AssertionError(path)

    def collection(self, name):
        if name == 'user':
            return list(self.users.values())
        if name == 'post':
            return [dict(post, _id=oid(int(post['post_id'])), **{key: number(post[key]) for key in (
                'post_id', 'req_id', 'timestamp')}, creator=dict(post['creator'], user_id=number(post['creator']['user_id'])),
                urls=[], media=[], user_mentions=[]) for post in self.posts]
        if name == 'social-graph':
            rows = []
            for index, (user, row) in enumerate(self.users.items()):
                def edge(target, stamp):
                    return {'user_id': self.users[target]['user_id'], 'timestamp': number(stamp)}
                rows.append(dict(_id=oid(index + 300), user_id=row['user_id'],
                                 followers=[edge(left, stamp) for left, right, stamp in self.edges if right == user],
                                 followees=[edge(right, stamp) for left, right, stamp in self.edges if left == user]))
            return rows
        if name == 'user-timeline':
            return [dict(_id=oid(index + 400), user_id=row['user_id'], posts=[{
                'post_id': number(post['post_id']), 'timestamp': number(post['timestamp'])} for post in self.timeline[user]])
                for index, (user, row) in enumerate(self.users.items())]
        raise AssertionError(name)

    def mongo(self, store, query):
        if query == 'printjsononeline(db.adminCommand({fsync:1,lock:true}))':
            assert store not in self.fences
            self.fences.add(store)
            return b'{"ok":1,"lockCount":1}'
        if query == 'printjsononeline({fsyncLock:db.currentOp().fsyncLock})':
            return json.dumps({'fsyncLock': store in self.fences}).encode()
        match = re.fullmatch(r'var c=db.getSiblingDB\("([\w-]+)"\).getCollection\("\1"\); '
                             r'print\("P4COUNT:"\+c.count\(\)\); c.find\(\{\}\).sort\(\{_id:1\}\).limit\(6\)'
                             r'.forEach\(printjsononeline\); print\("P4COUNT:"\+c.count\(\)\);', query)
        assert match and store == {'post': 'post-storage', 'user': 'user', 'social-graph': 'social-graph',
                                    'user-timeline': 'user-timeline'}[match[1]] + '-mongodb', (store, query)
        rows = self.collection(match[1])
        count = 'P4COUNT:' + str(len(rows))
        return '\n'.join([count, *(json.dumps(row) for row in rows[:6]), count]).encode()

    def redis(self, store):
        assert store in self.fences
        values = defaultdict(dict)
        if store == 'social-graph-redis':
            for left, right, stamp in self.edges:
                follower = self.users[left]['user_id']['$numberLong']
                author = self.users[right]['user_id']['$numberLong']
                values[author + ':followers'][follower] = stamp
                values[follower + ':followees'][author] = stamp
        else:
            source = {'user-timeline-redis': self.timeline, 'home-timeline-redis': self.home}[store]
            for user, posts in source.items():
                values[self.users[user]['user_id']['$numberLong']] = {post['post_id']: post['timestamp'] for post in posts}
        return RedisSocket(values)

    def worker(self, source, argv, raw, connect):
        from fixture_scope import FIXTURE, ROOT

        name = Path(argv[1]).name
        trusted = {'phase.py': ROOT / 'scripts/p4/phase.py', 'delayed_phase.py': ROOT / 'scripts/m12/phase.py',
                   'terminal_redis.py': ROOT / 'scripts/m12/terminal_redis.py'}[name]
        assert argv[:2] == ['python3', '/fixture/' + name] and source[name] == trusted.read_text()
        worker = module(trusted)
        worker.socket = SimpleNamespace(create_connection=connect)
        if name == 'terminal_redis.py':
            assert len(argv) == 2
            return json.dumps(worker.capture(**json.loads(raw))).encode()
        assert len(argv) == 4 and argv[-1] == '/dev/stdin' and source['fixture.py'] == (FIXTURE / 'fixture.py').read_text()
        worker.fixture = module(FIXTURE / 'fixture.py')
        worker.fixture.Client.request = lambda client, path, data=None: self.request(client, path, data)
        request = self.state.parent / (self.state.name + '-stdin')
        request.write_bytes(raw)
        native = {'/dev/stdin': request, '/state': self.state}
        worker.pathlib = SimpleNamespace(Path=native.__getitem__)
        with patch.object(sys, 'argv', argv[1:]), redirect_stdout(io.StringIO()):
            return json.dumps(worker.main()).encode()

    def archive(self):
        result = io.BytesIO()
        with tarfile.open(fileobj=result, mode='w:gz') as archive:
            archive.add(self.state, arcname='.')
        return result.getvalue()


class RedisSocket:
    def __init__(self, values):
        self.values = values
        self.stream = io.BytesIO()

    def makefile(self, mode):
        assert mode == 'rb'
        return self.stream

    def settimeout(self, remaining):
        assert remaining > 0

    def sendall(self, data):
        lines = data.decode().split('\r\n')
        args = lines[2::2]
        assert lines[0] == '*' + str(len(args)) and lines[-1] == ''
        cmd, *rest = args
        if cmd == 'DBSIZE':
            reply = len(self.values)
        elif args == ['KEYS', '*']:
            reply = list(self.values)
        elif cmd == 'TYPE':
            reply = 'zset' if rest[0] in self.values else 'none'
        elif cmd == 'ZCARD':
            reply = len(self.values[rest[0]])
        else:
            assert cmd == 'ZRANGE' and rest[1:] == ['0', '6', 'WITHSCORES']
            reply = [value for pair in self.values[rest[0]].items() for value in pair]
        self.stream.seek(0)
        self.stream.truncate()
        self.stream.write(self.frame(reply))
        self.stream.seek(0)

    def frame(self, value):
        if isinstance(value, list):
            return f'*{len(value)}\r\n'.encode() + b''.join(self.frame(item) for item in value)
        if isinstance(value, int):
            return f':{value}\r\n'.encode()
        return f'${len(value)}\r\n{value}\r\n'.encode()
