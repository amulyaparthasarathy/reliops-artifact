"""Independent terminal store membership for the pinned three-user fixture.

This reader does not attest retirement. Callers must separately verify native
writer retirement and store-fence receipts through store destruction.
"""
from reliops.evaluation.p4_recovery import require, api_post, number, USERS

MONGO = ('media-mongodb','post-storage-mongodb','social-graph-mongodb',
         'url-shorten-mongodb','user-mongodb','user-timeline-mongodb')
REDIS = ('home-timeline-redis','social-graph-redis','user-timeline-redis')
VERSION = 'm12-terminal-store-v1'


def expected_timelines(snapshot):
    posts = [api_post(p) for p in snapshot['posts']]
    ids = {u['username']:number(u['user_id']) for u in snapshot['users']}
    user = {ids[u]:{p['post_id']:p['timestamp'] for p in posts if p['creator']['username'] == u} for u in USERS}
    home = {ids[u]:user[ids[USERS[(i-1)%3]]] for i,u in enumerate(USERS)}
    return ids, user, home


def redis_membership(raw, expected):
    require(raw['count_before'] == raw['count_after'] == len(expected) and
            len(raw['keys']) == len(set(raw['keys'])) and set(raw['keys']) == set(expected) and
            set(raw['values']) == set(expected), 'terminal Redis key membership differs')
    for key, members in expected.items():
        value = raw['values'][key]
        require(value['type'] == 'zset' and type(value['cardinality']) is int and
                value['cardinality'] == len(members) <= 6 and
                len(value['members']) == 2 * value['cardinality'], 'terminal Redis truncation/type')
        pairs = list(zip(value['members'][::2],value['members'][1::2]))
        require(len({k for k,_ in pairs}) == len(pairs) and dict(pairs) == members,
                'terminal Redis fanout/content differs')


def verify(value, snapshot):
    require(value['version'] == VERSION and value['namespace'] == snapshot['namespace'] and
            value['episode_id'] == snapshot['episode_id'] and
            value['initialization_id'] == snapshot['initialization_id'], 'terminal store identity')
    ids, user, home = expected_timelines(snapshot)
    require(set(value['redis']) == set(REDIS), 'terminal Redis store set')
    redis_membership(value['redis']['user-timeline-redis'], user)
    redis_membership(value['redis']['home-timeline-redis'], home)
    # Social graph scores are historical follow timestamps; compare the complete
    # native records to the preincident baseline, then independently check IDs.
    graph = value['social_graph']
    require(graph == value['protected_social_graph'], 'protected social graph changed')
    require(len(graph) == 3 and len({row['_id']['$oid'] for row in graph}) == 3 and
            {number(row['user_id']) for row in graph} == set(ids.values()), 'terminal graph membership')
    relation_members = {}
    for i,u in enumerate(USERS):
        row, = [r for r in graph if number(r['user_id']) == ids[u]]
        require(set(row) == {'_id','user_id','followers','followees'}, 'terminal graph fields')
        for field,other in (('followers',USERS[(i+1)%3]),('followees',USERS[(i-1)%3])):
            edge, = row[field]
            require(set(edge) == {'user_id','timestamp'} and number(edge['user_id']) == ids[other],
                    'terminal graph edge differs')
            relation_members[ids[u]+':'+field] = {ids[other]:number(edge['timestamp'])}
    redis_membership(value['redis']['social-graph-redis'], relation_members)
    rows = value['user_timeline']
    require(len(rows) == 3 and len({r['_id']['$oid'] for r in rows}) == 3 and
            {number(r['user_id']) for r in rows} == set(ids.values()), 'terminal user timeline membership')
    for row in rows:
        require(set(row) == {'_id','user_id','posts'}, 'terminal user timeline fields')
        posts = row['posts']; expected = user[number(row['user_id'])]
        require(len(posts) == len(expected) and
                all(set(p) == {'post_id','timestamp'} for p in posts) and
                len({number(p['post_id']) for p in posts}) == len(posts) and
                {number(p['post_id']):number(p['timestamp']) for p in posts} == expected,
                'terminal user timeline content differs')
    return {'version':VERSION,'complete_membership':True}
