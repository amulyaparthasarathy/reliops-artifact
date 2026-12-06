#!/usr/bin/env python3
"""Compare logical P2 fixtures across full reinitialization, not within an episode."""

# Mandatory assertions must never disappear under -O or PYTHONOPTIMIZE.
if not __debug__:
    raise RuntimeError('Run P2 validators without Python optimization')

import hashlib
import json
import pathlib
import sys
from fixture import load_json, validate_baseline


def logical(baseline):
    validate_baseline(baseline)
    users = baseline['users']
    names = {str(value): name for name, value in users.items()}
    posts = []
    for user, post in baseline['posts'].items():
        assert post['creator']['username'] == user
        assert str(post['creator']['user_id']) == users[user]
        assert not post['user_mentions'] and not post['media'] and not post['urls']
        posts.append({'username': user, 'text': post['text'], 'post_type': post['post_type']})
    edges = []
    for user, directions in baseline['relationships'].items():
        for kind, rows in directions.items():
            for row in rows or []:
                edges.append((user, kind, names[row[kind + '_id']]))
    return {'users': sorted(users), 'posts': sorted(posts, key=lambda p: p['username']),
            'relationships': sorted(edges)}


if __name__ == '__main__':
    a, b = [load_json(pathlib.Path(p).read_text()) for p in sys.argv[1:]]
    left, right = logical(a), logical(b)
    assert left == right, 'Logical fixtures differ'
    print(json.dumps({'equivalent': True,
        'logical_sha256': hashlib.sha256(json.dumps(left, sort_keys=True).encode()).hexdigest(),
        'user_ids_changed': a['users'] != b['users'],
        'post_ids_changed': any(a['posts'][u]['post_id'] != b['posts'][u]['post_id'] for u in a['posts'])}))
