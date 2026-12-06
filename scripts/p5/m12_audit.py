"""Prospective finite audit amendment; legacy campaigns retain their policy."""
import json
import math
from pathlib import Path
import readiness_policy as p

VERSION = 'm1-m2-audit-finalization-v2'
POLICY = {'version': VERSION, 'slots_seconds': [300, 1200], 'deadline_seconds': 1500,
          'maximum_cli_invocations': 20, 'reads_per_round': 10,
          'shared_activity_pages': 8, 'pages_per_stream': 7,
          'state_reads_reserved': 2, 'command_seconds': 30, 'collection_seconds': 170}


COMPLETION = 'm2-doc-completion-audit-v1'
COMPLETION_TASK = 'm2-doc-completion-task-budget-v1'
COMPLETION_POLICY = dict(POLICY, version=COMPLETION, shared_activity_pages=16,
                         pages_per_stream=15, reads_per_round=18, maximum_cli_invocations=36,
                         growth_pages_per_stream=2, primary_planning_seconds=5,
                         assessment_reserve_seconds=10, policy_child_seconds=65,
                         maximum_policy_queries_per_round=16,
                         timing_growth_basis_sha256='a2539357fcefd5bc14f48bea705384b26aca86819d5a104dc3424794909a44e9')


def completion(plan):
    return plan.get('task_budget', {}).get('version') == COMPLETION_TASK


def enabled(plan):
    return plan.get('prospective', {}).get('audit', {}).get('version') in (VERSION, COMPLETION)


def contract(plan):
    if completion(plan):
        p.need(plan['prospective']['audit'] == COMPLETION_POLICY and
               plan['m12']['policy']['version'] == 'm2-doc-completion-stage-v1',
               'new completion audit policy differs')
        from m12_plan import task_contract
        task_contract(plan)
        return COMPLETION_POLICY
    p.need(enabled(plan) and plan['prospective']['audit'] == POLICY and
           plan.get('m12', {}).get('policy', {}).get('version') in ('m1-m2-budget-v2','m2-successor-stage-v1','m2-doc-stage-v1','m2-doc-recovery-stage-v1'),
           'amended audit requires exact new M1/M2 authority')
    from m12_plan import task_contract
    task_contract(plan)
    return POLICY


def capacity(plan, counts):
    rule = contract(plan)
    p.need(set(counts) == {'activity', 'node-activity'} and
           all(type(n) is int and 1 <= n <= rule['pages_per_stream'] for n in counts.values()) and
           sum(counts.values()) <= rule['shared_activity_pages'] and
           sum(counts.values()) + rule['state_reads_reserved'] <= rule['reads_per_round'], 'amended audit activity-page capacity')
    return {'entry_pages': counts, 'minimum_cli_reads': sum(counts.values()) + rule['state_reads_reserved'],
            'remaining_shared_pages': rule['shared_activity_pages'] - sum(counts.values()),
            'remaining_stream_pages': {k: rule['pages_per_stream'] - v for k, v in counts.items()},
            'future_history_fit_guaranteed': False, 'audit_policy': rule['version']}


def entry_capacity(plan, read, *, initial_handoff=False):
    pages = {name: read(name)['pages'] for name in ('activity', 'node-activity')}
    p.need(all(chain and not chain[-1]['body'].get('nextLink') for chain in pages.values()),
           'audit capacity requires complete fresh entry chains')
    result = capacity(plan, {name: len(chain) for name, chain in pages.items()})
    if not completion(plan):
        return result
    from reliops.environment.p5_campaign import elapsed
    rule = contract(plan)
    reserve = rule['growth_pages_per_stream']
    p.need(all(left >= reserve for left in result['remaining_stream_pages'].values()) and
           result['remaining_shared_pages'] >= len(pages) * reserve,
           'insufficient audit growth reserve before startup')
    parent = read('reservation' if initial_handoff else 'completion-policy-reservation')
    native_root = Path(parent['parent'] if initial_handoff else parent['event']['parent'])
    measured = []
    for label, chain in pages.items():
        urls = [page['url'] for page in chain]
        p.need(len(set(urls)) == len(urls) and [row['body'].get('nextLink') for row in chain] ==
               urls[1:] + [None], 'incomplete startup capacity page chain')
        for i, page in enumerate(chain):
            prefix = f'readiness-commands/{label}-{i}'
            body = native_root / (prefix + '.stdout')
            p.need(not body.is_symlink() and json.loads(body.read_bytes()) == page['body'],
                   'startup fresh native activity response differs')
            if initial_handoff:
                # The initial scoped collector preserved command/start/exit and
                # complete responses. The next start or stream finish bounds
                # the native duration, including local parsing overhead.
                end = (read(f'readiness-commands/{label}-{i+1}.start') if i + 1 < len(chain)
                       else read(label)['finished'])
                duration = end - read(prefix + '.start')
                p.need(0 <= duration <= rule['command_seconds'] and read(prefix + '.exit') == page['exit_code'] == 0
                       and read(prefix + '.command') == ['az','rest','--method','get','--url',page['url']],
                       'handoff capacity native interval differs')
                measured.append(duration)
                continue
            dispatch, finish = read(prefix + '.dispatch'), read(prefix + '.finish')
            p.need(page['exit_code'] == finish['exit_code'] == read(prefix + '.exit') == 0 and
                   dispatch['argv'] == read(prefix + '.command') ==
                   ['az','rest','--method','get','--url',page['url']],
                   'startup capacity native command differs')
            duration = elapsed(dispatch['clock'], finish['clock'])
            p.need(duration <= dispatch['timeout_seconds'] <= rule['command_seconds'],
                   'startup fresh native duration outside budget')
            measured.append(duration)
    if initial_handoff:
        p.need(parent['phase'] == 'handoff' and parent['ordinal'] == 1 and parent['intents'] == [],
               'initial stopped proof reservation changed')
        q = parent['supplemental']
    else:
        q = parent['queries_reserved']
    p.need(type(q) is int and 0 <= q <= rule['maximum_policy_queries_per_round'] and q % 2 == 0,
           'startup supplemental reservation shape')
    seconds = max(rule['primary_planning_seconds'], math.ceil(2 * max(measured)))
    schedule = rule['reads_per_round'] * seconds + (q // 2) * rule['policy_child_seconds'] + rule['assessment_reserve_seconds']
    p.need(schedule <= rule['collection_seconds'], 'startup audit schedule cannot fit original clock')
    return dict(result, growth_reserve_pages={label: reserve for label in pages},
                primary_planning_seconds=seconds, required_policy_queries=q, schedule_seconds=schedule,
                timing_growth_basis_sha256=rule['timing_growth_basis_sha256'])


def verify_commands(plan, root, audit, power_anchor, round_clock):
    """Join every complete native dispatch to the independently parsed round.

    A partial/failed/uncertain round is never success; its intent still consumes
    capacity and prevents resuming that round. No suffix can be carried forward.
    """
    rule = contract(plan); root = Path(root); commands = root / 'readiness-commands'
    intent = json.loads((root / 'audit-collection-intent.json').read_bytes())
    p.need(intent['policy'] == rule and intent['power_anchor'] == power_anchor,
           'audit collection intent differs')
    from reliops.environment.p5_campaign import elapsed
    age = elapsed(power_anchor, intent['clock'])
    p.need(any(offset <= age < offset + 60 for offset in (300, 1200)) and
           elapsed(round_clock, intent['clock']) < 60, 'audit original slot')
    expected = {}
    counts = {}
    for label in ('activity', 'node-activity'):
        record = json.loads((root / (label + '.json')).read_bytes())
        counts[label] = len(record['pages'])
        for i, page in enumerate(record['pages']):
            expected[label + '-' + str(i)] = (['az', 'rest', '--method', 'get', '--url', page['url']], page['body'])
    capacity(plan, counts)
    for label, argv in (
        ('aks-before', ['az','aks','show','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER]),
        ('vmss', ['az','vmss','list','--subscription',plan['subscription_id'],'-g',p.GROUPS[1]])):
        expected[label] = argv, json.loads((root / (label + '.json')).read_bytes())
    actual = {f.name.removesuffix('.command.json') for f in commands.glob('*.command.json')}
    p.need(actual == set(expected) and len(actual) <= rule['reads_per_round'] and audit['calls'] == len(actual), 'audit native dispatch count')
    for suffix in ('.dispatch.json', '.finish.json', '.exit.json', '.start.json', '.stdout'):
        p.need({f.name.removesuffix(suffix) for f in commands.glob('*' + suffix)} == actual,
               'audit native record set differs')
    rows = []
    for label, (argv, body) in expected.items():
        def read(suffix): return json.loads((commands / (label + suffix)).read_bytes())
        dispatch = read('.dispatch.json'); finish = read('.finish.json')
        p.need(read('.command.json') == argv and dispatch['argv'] == argv and
               read('.exit.json') == finish['exit_code'] == 0 and read('.start.json') == dispatch['clock']['wall'],
               'audit native command/exit mismatch')
        p.need(json.loads((commands / (label + '.stdout')).read_bytes()) == body, 'audit response projection differs')
        duration = elapsed(dispatch['clock'], finish['clock'])
        remaining = min(30, 170 - elapsed(intent['clock'], dispatch['clock']),
                        1500 - elapsed(power_anchor, dispatch['clock']))
        p.need(0 < dispatch['timeout_seconds'] <= remaining and
               duration <= dispatch['timeout_seconds'] and
               elapsed(intent['clock'], finish['clock']) <= 170 and
               elapsed(power_anchor, finish['clock']) < 1500, 'audit command/round/absolute deadline')
        rows.append((dispatch, finish))
    rows.sort(key=lambda x: x[0]['ordinal'])
    p.need([x[0]['ordinal'] for x in rows] == list(range(1, len(rows)+1)), 'audit dispatch ordinal')
    previous = intent['clock']
    if completion(plan):
        parent = json.loads((root / 'completion-policy-reservation.json').read_bytes())
        p.need(parent['event']['phase'] == 'audit' and parent['event']['primary'] == 0 and
               parent['event']['parent'] == str(root), 'audit typed parent differs')
        p.need([d['argv'] for d, _ in rows] == [argv for argv, _ in expected.values()] and
               rows[0][0]['clock']['wall'] >= parent['event']['opened'], 'audit schedule or reservation order')
        elapsed(previous,parent['clock'])
        previous = parent['clock']
    for dispatch, finish in rows:
        elapsed(previous, dispatch['clock'])  # Reject overlapping or reversed dispatches.
        previous = finish['clock']
    if completion(plan):
        from m2_completion_capture import verify
        queries = verify(plan, root, after=previous)
        parent = json.loads((root / 'completion-policy-result.json').read_bytes())
        p.need(queries <= rule['maximum_policy_queries_per_round'] and
               elapsed(round_clock, parent['completed']) <= rule['collection_seconds'] and
               elapsed(power_anchor, parent['completed']) < rule['deadline_seconds'],
               'supplemental audit round/absolute deadline')
    return len(rows)
