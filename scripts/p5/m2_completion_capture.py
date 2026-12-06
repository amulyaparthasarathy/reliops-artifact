"""Typed supplemental Policy evidence for completion-stage collections.

A complete previous observation identifies concrete obligations before the
parent's first call. A newly visible obligation can be carried to a later
eligible parent. It never permits an unreserved query in the current one.
"""
import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs

from m12_plan import bound, need, digest
from m12_audit import COMPLETION_POLICY as RULE
from m2_recovery_effects import delayed_policies, policy_evidence
from production_preactivation import ref, save
from reliops.environment.p5_campaign import elapsed
from reliops.experiments.m12_stage import Stage


@contextmanager
def ledger(plan):
    stage = Stage(plan['m12']['stage_ledger'])
    try:
        yield stage
    finally:
        stage.close()


def read(path):
    return json.loads(Path(path).read_bytes())


def retained_proofs(plan, intent, at):
    with ledger(plan) as stage:
        first = stage.policy(historical=True)
        old = [json.loads(line) for line in bound(first['predecessor']['anchors']['stage_ledger']).read_bytes().splitlines()]
        refs = [e['evidence'] for e in old + stage.events
                if e['event'] == 'm2_recovery_policy_proof' and e['intent'] == intent and e['completed'] <= at]
    # Rehash and replay every selected exact proof. Separate observations can
    # contain the same Policy event; duplicate publications carry no extra vote.
    unique = {}
    for item in refs:
        for row in policy_evidence(plan, item):
            unique[digest(row)] = row
    return list(unique.values())


def obligations(plan, records, at):
    from m2_recovery_policy_capture import selected
    from m2_recovery_access import operations
    from reliops.experiments.m2_completion_policy import authority
    owner = authority(plan['task_budget']['authority'])
    accepted = read(bound(owner['acceptances']['seven']))['event_hashes']
    for key, sha in accepted.items():
        need(key in records and digest(records[key]) == sha, 'accepted envelope changed or absent')
    result = []
    for event in operations(plan):
        intent = event['intent']
        path = bound(intent).parent / 'NATIVE.json'
        if not path.exists():
            continue
        native = read(path)
        correlations = {row['correlationId'] for row in records.values()
                        if (row.get('httpRequest') or {}).get('clientRequestId') == native['client_request_id']}
        need(len(correlations) <= 1, 'ambiguous repair native correlation')
        relevant = selected({key: row for key, row in records.items()
                             if key not in accepted and row.get('correlationId') in correlations})
        if relevant:
            try:
                delayed_policies(plan, relevant, retained_proofs(plan, intent, at))
            except ValueError as exc:
                # Changed scope, wrong actor, or an incomplete publication may
                # never become grounds for a Policy query.
                if str(exc) != 'delayed Policy lacks exact independent terminal evaluation':
                    raise
                result.append(intent)
    need(len(result) <= 8, 'supplemental parent query ceiling')
    return result


def stream_records(plan, roots):
    import prospective
    streams = {name: read(bound(item)) for name, item in roots.items()}
    need(set(streams) == {'activity','node-activity'}, 'complete activity sources required')
    at = max(v['finished'] for v in streams.values())
    return prospective.events(plan, streams.__getitem__, at), at


def prior_streams(plan):
    with ledger(plan) as stage:
        first = stage.policy(historical=True)
        completed = [e for e in stage.events if e['event'] == 'm2_completion_policy_observation']
        if completed:
            return read(bound(completed[-1]['evidence']))['streams']
        entries = [e for e in stage.events if e['event'] == 'm2_completion_read_parent_closed' and
                   Path(e['evidence']['path']).name == 'COLLECTION.json']
        if entries:
            path = bound(entries[-1]['evidence'])
            files = read(path)['files']
            return {key: {'path': str(path.parent / (key + '.json')), 'sha256': files[key + '.json']}
                    for key in ('activity','node-activity')}
        present = read(bound(first['predecessor']['anchors']['present']))
        path = bound(present['collection'])
        files = read(path)['files']
        return {key: {'path': str(path.parent / (key + '.json')), 'sha256': files[key + '.json']}
                for key in ('activity','node-activity')}


def prepare(plan, root, phase, deadline, *, ordinal=None, primary=0, window=None, previous=None):
    from reliops.experiments.m2_completion_reads import open_parent
    from supervisor import clock_module
    root = Path(root)
    source = prior_streams(plan)
    if previous is not None:
        need(all(bound(value).parent == Path(previous) for value in source.values()),
             'supplemental source differs from latest sealed complete observation')
    records, _ = stream_records(plan, source)
    clock = clock_module.sample()
    intents = obligations(plan, records, clock['wall'])
    seconds = deadline - clock['wall']
    need(seconds > RULE['policy_child_seconds'] * len(intents), 'parent lacks full child time reserve')
    if phase == 'audit':
        schedule = (RULE['reads_per_round'] * RULE['primary_planning_seconds'] +
                    RULE['assessment_reserve_seconds'] + RULE['policy_child_seconds'] * len(intents))
        need(schedule <= seconds, 'complete audit schedule exceeds original parent clock')
    with ledger(plan) as stage:
        if ordinal is None:
            from m2_recovery_contract import candidate_ordinal
            ordinal = candidate_ordinal(plan, stage)
        event = open_parent(stage, ordinal=ordinal, phase=phase, root=str(root), deadline=deadline,
                            primary=primary, intents=intents, window=window)
    save(root / 'completion-policy-reservation.json', {'event': event, 'source': source,
         'clock': clock, 'deadline': deadline, 'intents': intents, 'queries_reserved': 2 * len(intents)})
    return event


def query_url(plan, intent, observed):
    from recovery_stop import target
    def utc(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat().replace('+00:00', 'Z')
    query = {'api-version':'2024-10-01', '$from':utc(read(bound(intent))['reserved_at'] - 5),
             '$to':utc(observed), '$top':'1000'}
    return ('https://management.azure.com' + target(plan) +
            '/providers/Microsoft.PolicyInsights/policyEvents/default/queryResults?' + urlencode(query))


def query_scope(url, first):
    current, expected = urlsplit(url), urlsplit(first)
    q = parse_qs(current.query, strict_parsing=True)
    base = parse_qs(expected.query, strict_parsing=True)
    need(current.scheme == 'https' and current.netloc == expected.netloc == 'management.azure.com' and
         current.path == expected.path and not current.fragment and
         {k:v for k,v in q.items() if k != '$skiptoken'} == base and
         ('$skiptoken' not in q or len(q['$skiptoken']) == 1), 'Policy scope or fixed query interval changed')


def capture_child(plan, parent, output, intent):
    from collect_readiness import Collector
    from supervisor import clock_module
    from reliops.experiments.m2_completion_reads import debit
    output.mkdir(mode=0o700)
    clock = clock_module.sample()
    deadline = min(parent['deadline'], clock['wall'] + RULE['policy_child_seconds'])
    need(parent['deadline'] - clock['wall'] >= RULE['policy_child_seconds'],
         'full Policy child reserve unavailable on original clock')
    first = query_url(plan, intent, clock['wall'])
    collector = Collector(plan, output)
    collector.native_audit_proof = True
    collector.deadline = time.monotonic() + min(deadline - time.time(), RULE['policy_child_seconds']) - 0.1
    pages = []
    intents = []
    seen = set()
    url = first
    for i in range(2):
        query_scope(url, first)
        need(url not in seen, 'Policy pagination loop')
        seen.add(url)
        command = ['az','rest','--method','post','--url',url]
        with ledger(plan) as stage:
            intents.append(debit(stage, parent['event']['parent'], command, kind='policy', intent=intent))
        body, _ = collector.request('policy-events-' + str(i), command)
        pages.append(body)
        url = body.get('@odata.nextLink') or body.get('nextLink')
        if not url:
            break
    need(not url, 'Policy two-page collection incomplete')
    save(output / 'RESULT.json', {'pages':pages, 'complete':True, 'requests':len(pages),
         'intent':intent, 'parent':parent['event']['parent'], 'clock': clock, 'debits':intents,
         'files':{str(f.relative_to(output)):ref(f) for f in output.rglob('*') if f.is_file()}})
    return ref(output / 'RESULT.json')


def verify_child(plan, parent, item, events, previous):
    from m12_audit import COMPLETION_POLICY
    path = bound(item)
    value = read(path)
    root = path.parent
    intent = value['intent']
    need(intent in parent['intents'] and value['parent'] == parent['event']['parent'] and
         root.parent == Path(value['parent']), 'Policy parent/intent substitution')
    policy_evidence(plan, item)
    child = value['clock']
    elapsed(previous, child)
    first = query_url(plan, intent, child['wall'])
    count = len(value['pages'])
    labels = {'policy-events-' + str(i) for i in range(count)}
    files = root/'readiness-commands'
    for suffix in ('.command.json','.dispatch.json','.finish.json','.exit.json','.stdout','.start.json','.stderr'):
        need({f.name.removesuffix(suffix) for f in files.glob('*' + suffix)} == labels, 'Policy receipt set differs')
    need(len(value['debits']) == count, 'Policy ledger debit count differs')
    previous = child
    for i, body in enumerate(value['pages']):
        prefix = files / ('policy-events-' + str(i))
        def get(suffix):
            return read(prefix.with_suffix(suffix))
        dispatch, finish = get('.dispatch.json'), get('.finish.json')
        argv = get('.command.json')
        url = argv[-1]
        query_scope(url, first)
        need(i or url == first, 'first Policy query interval differs')
        debit = value['debits'][i]
        need(debit in events and debit['parent'] == value['parent'] and debit['intent'] == intent and
             debit['kind'] == 'policy' and debit['command'] == argv and debit['reserved_at'] <= dispatch['clock']['wall'], 'Policy debit substitution')
        need(dispatch['ordinal'] == i+1 and dispatch['argv'] == argv and get('.stdout') == body and
             dispatch['clock']['wall'] == get('.start.json') and finish['exit_code'] == get('.exit.json') == 0,
             'Policy dispatch or response differs')
        start, end = dispatch['clock'], finish['clock']
        elapsed(previous, start)
        timeout = dispatch['timeout_seconds']
        remaining = min(COMPLETION_POLICY['command_seconds'],
                        RULE['policy_child_seconds'] - elapsed(child, start),
                        parent['deadline'] - parent['clock']['wall'] - elapsed(parent['clock'], start))
        need(0 < timeout <= remaining and elapsed(start, end) <= timeout and
             elapsed(child, end) <= RULE['policy_child_seconds'] and
             elapsed(parent['clock'], end) <= parent['deadline'] - parent['clock']['wall'],
             'Policy child exceeded original clocks')
        previous = end
    return previous


def finish(plan, root, reader):
    from supervisor import clock_module
    from reliops.experiments.m2_completion_reads import close_parent
    root = Path(root)
    parent = read(root / 'completion-policy-reservation.json')
    streams = {n:ref(root / (n + '.json')) for n in ('activity','node-activity')}
    need(all(reader(label) == read(bound(item)) for label,item in streams.items()),
         'Policy source projection differs from parent')
    records, _ = stream_records(plan, streams)
    started = clock_module.sample()
    required = obligations(plan, records, started['wall'])
    proofs = []
    for index, intent in enumerate(required):
        if intent not in parent['intents']:
            continue
        item = capture_child(plan, parent, root / ('completion-policy-%02d' % index), intent)
        with ledger(plan) as stage:
            verified_end = verify_child(plan, parent, item, stage.events, started)
            stage.append('m2_recovery_policy_proof', intent=intent, evidence=item, completed=verified_end['wall'])
        started = verified_end
        proofs.append(item)
    complete = clock_module.sample()
    need(elapsed(parent['clock'], complete) <= parent['deadline'] - parent['clock']['wall'],
         'Policy parent collection deadline')
    save(root / 'completion-policy-result.json', {'parent':parent['event']['parent'],
         'reservation':ref(root/'completion-policy-reservation.json'), 'streams':streams,
         'required':required, 'proofs':proofs, 'completed':complete, 'started_review':started['wall']})
    evidence = ref(root/'completion-policy-result.json')
    with ledger(plan) as stage:
        stage.append('m2_completion_policy_observation', evidence=evidence)
        close_parent(stage, parent['event']['parent'], evidence)
    return sum(read(bound(p))['requests'] for p in proofs)


def verify(plan, root, *, after=None):
    root = Path(root)
    result_path = root / 'completion-policy-result.json'
    result = read(result_path)
    parent = read(bound(result['reservation']))
    need(bound(result['reservation']).parent == root and result['parent'] == parent['event']['parent'] == str(root),
         'Policy parent output differs')
    with ledger(plan) as stage:
        events = list(stage.events)
    need(parent['event'] in events and parent['event']['intents'] == parent['intents'] and
         parent['event']['supplemental'] == parent['queries_reserved'] and
         parent['event']['deadline'] == parent['deadline'] and
         any(e['event'] == 'm2_completion_read_parent_closed' and e['evidence'] == ref(result_path) and
             e['parent'] == str(root) for e in events) and any(e['event'] == 'm2_completion_policy_observation' and
         e['evidence'] == ref(result_path) for e in events), 'Policy parent ledger binding')
    prior, _ = stream_records(plan, parent['source'])
    expected = obligations(plan, prior, parent['clock']['wall'])
    need(parent['intents'] == expected and parent['queries_reserved'] == 2 * len(expected) <= 16,
         'Policy parent reservation differs from prior obligation')
    new, _ = stream_records(plan, result['streams'])
    need(all(bound(item).parent == root for item in result['streams'].values()), 'Policy stream escaped parent')
    expected_required = obligations(plan, new, parent['clock']['wall'])
    need(result['required'] == expected_required, 'Policy required set differs')
    need([read(bound(p))['intent'] for p in result['proofs']] == [i for i in expected_required if i in expected],
         'Policy proof omission or substitution')
    last = after if after is not None else parent['clock']
    for item in result['proofs']:
        last = verify_child(plan, parent, item, events, last)
    actual_debits = [e for e in events if e['event'] == 'm2_completion_read' and e['parent'] == str(root)
                     and e['kind'] == 'policy']
    expected_debits = [e for proof in result['proofs'] for e in read(bound(proof))['debits']]
    need(actual_debits == expected_debits and {d.name for d in root.glob('completion-policy-*') if d.is_dir()} ==
         {bound(x).parent.name for x in result['proofs']}, 'extra or missing Policy child')
    elapsed(last, result['completed'])
    need(elapsed(parent['clock'], result['completed']) <= parent['deadline'] - parent['clock']['wall'],
         'Policy parent replay deadline')
    return sum(read(bound(p))['requests'] for p in result['proofs'])
