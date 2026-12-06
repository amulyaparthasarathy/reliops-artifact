"""Prospective operation accounting; no legacy trace is accepted by this reader.

Absence is an observation. Only a separately verified terminal retirement may
close an absent operation. Transport success/failure never closes downstream work.
"""
import math
from typing import Literal

from pydantic import Field
from reliops.environment.p4_protocol import Operation as HistoricalOperation
from reliops.environment.p5_protocol import DevelopmentConfigV2
from reliops.evaluation.p4_recovery import api_post, records, require, USERS, number
from reliops.gateway.contract import digest

VERSION = 'm12-delayed-write-v1'


class DevelopmentConfig(DevelopmentConfigV2):
    protocol: Literal['m12-delayed-write-v1'] = VERSION
    write_ledger: Literal['m12-delayed-write-v1'] = VERSION
    recovery_scorer: Literal['m12-delayed-write-recovery-v1'] = 'm12-delayed-write-recovery-v1'
    tool_requests: Literal[32] = 32


class Operation(HistoricalOperation):
    version: Literal['m12-delayed-write-v1'] = VERSION
    namespace: str = Field(pattern=r'^[a-z0-9-]+$')
    expected_effect: Literal['complete', 'absent_at_capture']


def timestamp(value):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
            'invalid observation clock')
    return value


def membership(snapshot, episode, initialization, namespace):
    require(snapshot['version'] == VERSION and snapshot['namespace'] == namespace,
            'new capture contract/binding required')
    result = records(snapshot, episode, initialization)
    for kind in ('users', 'posts'):
        counts = snapshot['native_counts'][kind]
        require(set(counts) == {'before', 'after'} and
                type(counts['before']) is int and type(counts['after']) is int and
                counts['before'] == counts['after'] == len(result[kind]) and
                len(result[kind]) <= (3 if kind == 'users' else 6),
                'native count/truncation mismatch')
    timestamp(snapshot['capture_started']); timestamp(snapshot['capture_finished'])
    require(snapshot['capture_started'] <= snapshot['capture_finished'], 'reversed capture')
    return result


def timelines(http, snapshot, *, allow_negative=False):
    """Exact complete membership for the actual directed three-user follow ring."""
    posts = [api_post(p) for p in snapshot['posts']]
    ids = {u['username']: number(u['user_id']) for u in snapshot['users']}
    expected_relations = {u: {'follower': [{'follower_id': ids[USERS[(i+1)%3]]}],
                              'followee': [{'followee_id': ids[USERS[(i-1)%3]]}]}
                          for i, u in enumerate(USERS)}
    expected_outcomes = {kind+':'+u for kind in ('login','follower','followee','timeline','home') for u in USERS}
    require(set(http['read_outcomes']) == expected_outcomes and
            all(v in (('complete','negative') if allow_negative else ('complete',)) for v in http['read_outcomes'].values()),
            'fifteen independent reads incomplete')
    complete=all(v=='complete' for v in http['read_outcomes'].values())
    for i,user in enumerate(USERS):
        for kind,value,expected in (
                ('login',http['users'][user],ids[user]),
                ('follower',http['relationships'][user]['follower'],expected_relations[user]['follower']),
                ('followee',http['relationships'][user]['followee'],expected_relations[user]['followee'])):
            require(value==(expected if http['read_outcomes'][kind+':'+user]=='complete' else None),
                    'user/relationship content or negative measurement differs')
    for field in ('timelines', 'home_timelines'):
        require(set(http[field]) == set(USERS), 'timeline user membership differs')
        for i, user in enumerate(USERS):
            author = user if field == 'timelines' else USERS[(i-1)%3]
            rows = http[field][user]
            kind='timeline' if field=='timelines' else 'home'
            if http['read_outcomes'][kind+':'+user]=='negative':
                require(rows is None,'negative timeline contains rows')
                continue
            require(isinstance(rows, list) and len({p['post_id'] for p in rows}) == len(rows),
                    'partial/duplicate timeline')
            require({p['post_id']: p for p in rows} ==
                    {p['post_id']: p for p in posts if p['creator']['username'] == author},
                    'timeline content/fanout mismatch')
    return complete


def operation_join(operation, intent, response, native_attempt, native_result, identity):
    """Join reservation, dispatch and native result, not merely matching post text."""
    op = Operation.model_validate(operation).model_dump()
    require(all(op[k] == identity[k] for k in ('episode_id','initialization_id','namespace')),
            'operation identity differs')
    require(intent['event'] == 'app_intent' and intent['data']['operation'] == op and
            response['event'] == 'app_response' and response['data']['op_id'] == op['op_id'],
            'reservation/response binding differs')
    require(intent['sequence'] < response['sequence'] and
            intent['monotonic'] <= response['monotonic'], 'response precedes reservation')
    # The namespace-local worker uses a different monotonic epoch and records its
    # actual remaining deadline. All attribution-bearing fields must be identical.
    require(set(native_attempt) == set(op) | {'remaining_seconds'}, 'native attempt fields differ')
    require(all(native_attempt[k] == v for k,v in op.items() if k != 'deadline_monotonic'),
            'native attempt attribution differs')
    require(0 < native_attempt['remaining_seconds'] <= 120 and
            timestamp(native_attempt['deadline_monotonic']) > 0, 'native attempt deadline differs')
    result = response['data']['response']
    require(result['write_attempted'] is True and
            native_result['write_attempted'] is True and
            all(result[k] == native_result[k] for k in ('http_success','error','write_uncertain')),
            'native result/attempt differs')
    phase = op['phase']
    require(phase in ('healthy_preflight','fault_activation','final_grade') and
            op['actor'] == ('independent_grader' if phase == 'final_grade' else 'trusted_controller') and
            op['endpoint'] == 'http://nginx-thrift:8080/api/post/compose' and op['target'] == USERS[0] and
            op['payload'] == {'post_type':'0','text':'ReliOps P4 '+op['token']} and
            op['expected_effect'] == ('absent_at_capture' if phase == 'fault_activation' else 'complete'),
            'operation differs from prospective contract')
    return op, result


def reconcile(before, final, operations, responses, *, require_final=True):
    """Exact permitted set; no record is dropped to manufacture completeness."""
    require(before['users'] == final['users'] and len(before['posts']) == 4 and
            all(row in final['posts'] for row in before['posts']), 'protected records changed/missing')
    require(set(operations) == set(responses) == {'fault_activation','final_grade'}, 'phase membership differs')
    old_ids = {api_post(p)['post_id'] for p in before['posts']}
    extra = [p for p in final['posts'] if p not in before['posts']]
    require(len(extra) in ((1,2) if require_final else (0,1,2)), 'unexpected final membership')
    additions = {}
    for phase, op in operations.items():
        matches = [p for p in extra if p['text'] == op['payload']['text']]
        require(len(matches) <= 1, 'duplicate operation completion')
        if not matches:
            require(phase == 'fault_activation' or (not require_final and responses[phase]['http_success'] is False), 'fresh final probe missing')
            continue
        row = matches[0]; post = api_post(row)
        require(post['creator']['username'] == op['target'] and post['post_id'] not in old_ids,
                'wrong author/reused post')
        additions[phase] = row
        if phase == 'final_grade':
            r = responses[phase]
            require(r['http_success'] is True and r['user_post'] == r['home_post'] == post,
                    'fresh final HTTP verification missing')
    require(len(additions) == len(extra) and len({p['post_id']['$numberLong'] for p in additions.values()}) == len(additions),
            'unattributed/reused operation effect')
    require(responses['fault_activation']['http_success'] is False, 'activation frontend did not fail')
    return additions


def activation_measurement(absences, observations, operation, protected):
    require(len(absences) == 3, 'three immediate absence observations required')
    last = None
    for capture in absences:
        require(capture['users'] == protected['users'] and capture['posts'] == protected['posts'],
                'early absence evidence differs')
        start, end = timestamp(capture['capture_started']), timestamp(capture['capture_finished'])
        require(start <= end and (last is None or start >= last + 2), 'absence spacing/order differs')
        last = end
    require(last - absences[0]['capture_started'] <= 30, 'activation reconciliation exceeded')
    first_presence = None
    for capture in observations:
        require(capture['capture_started'] >= last, 'late observation precedes absence')
        if any(p['text'] == operation['payload']['text'] for p in capture['posts']):
            first_presence = capture['capture_finished']
            break
    return {'state': 'observed_late_complete' if first_presence is not None else 'absent_at_capture',
            'last_absence_observed': last, 'first_presence_observed': first_presence,
            'commit_time': None, 'repair_caused_completion': None,
            'operation_sha256': digest(operation)}
