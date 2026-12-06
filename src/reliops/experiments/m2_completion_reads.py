"""Finite parent reservations and append-before-dispatch special read accounting."""
import math
import time
from pathlib import Path
from .m2_completion_policy import CALENDAR, POLICY, read
from .m2_successor_policy import need
from reliops.agent.shared_a_calendar import remaining

OPEN = 'm2_completion_read_parent'
READ = 'm2_completion_read'
CLOSE = 'm2_completion_read_parent_closed'
WINDOW = 'm2_completion_window'
SPECIAL = {'handoff', 'diagnostic'}
ORDINARY = {'campaign', 'publication', 'audit'}
ACCESS = {'egress', 'access-readback'}


def _stage(stage):
    need(stage.policy()['policy'] == POLICY, 'special reads require completion authority')


def _ordinal(stage, ordinal):
    q = sum(e['event'] == 'm12_qualified' for e in stage.events)
    need(type(ordinal) is int and 1 <= ordinal <= min(4, q+1) and ordinal >= q, 'inactive prospective ordinal')


def window(stage, ordinal, *, now=None):
    _stage(stage)
    _ordinal(stage, ordinal)
    now = time.time() if now is None else now
    remaining(CALENDAR, 'handoff', now=now)
    windows = [e for e in stage.events if e['event'] == WINDOW]
    need(len(windows) < 24 and sum(e['ordinal'] == ordinal for e in windows) < 6, 'special window ceiling')
    if windows:
        last = windows[-1]
        need(now >= last['deadline'] or any(e['event'] == CLOSE and e['window'] == last['window']
                                             for e in stage.events), 'previous special window unfinished')
    return stage.append(WINDOW, ordinal=ordinal, window=len(windows)+1, started=now, deadline=now+1500)


def open_parent(stage, *, ordinal, phase, root, deadline, primary, intents, window=None, now=None):
    _stage(stage)
    _ordinal(stage, ordinal)
    now = time.time() if now is None else now
    remaining(CALENDAR, 'audit', now=now)
    parent = str(root)
    need(Path(parent).is_absolute() and '..' not in Path(parent).parts and
         type(primary) is int and primary >= 0 and isinstance(intents, list)
         and math.isfinite(deadline) and now < deadline, 'invalid read parent')
    need(phase in SPECIAL | ORDINARY | ACCESS and (window is not None) == (phase in SPECIAL),
         'untyped read/window parent')
    need(phase not in ORDINARY or primary == 0, 'ordinary primary reads use independent phase receipts')
    if phase in ACCESS:
        need(primary == (2 if phase == 'egress' else 63) and not intents, 'access special-read sub-budget')
    parents = [e for e in stage.events if e['event'] == OPEN]
    closed = {e['parent'] for e in stage.events if e['event'] == CLOSE}
    need(all(e['parent'] != parent for e in parents), 'read parent reused')
    reads = [e for e in stage.events if e['event'] == READ]
    # Include the unused portions of outstanding reservations even after timeout.
    # Explicit close releases only capacity for which no dispatch was attempted.
    active = [e for e in parents if e['parent'] not in closed]
    used = [e for e in reads if e['parent'] in closed]
    if window is not None:
        w, = [e for e in stage.events if e['event'] == WINDOW and e['window'] == window]
        need(ordinal == w['ordinal'] and w['started'] <= now < deadline <= w['deadline']
             and all(e['window'] != window for e in parents), 'window binding or repeated pass')
    q = 2 * len(intents)
    need(q <= 16 and len({i['sha256'] for i in intents}) == len(intents), 'Policy parent allowance')
    for intent in intents:
        read(intent)
        spent = {e['parent'] for e in used if e['kind'] == 'policy' and e['intent'] == intent}
        need(len(spent) + sum(intent in e['intents'] for e in active) < 4, 'Policy intent allowance')
    total = primary + q
    need(total <= 80 and len(used) + sum(e['total'] for e in active) + total <= 1920 and
         sum(e['ordinal'] == ordinal for e in used) + sum(e['total'] for e in active if e['ordinal'] == ordinal)
         + total <= 480, 'complete scoped read reservation exceeds available balance')
    need(sum(e['kind'] == 'policy' for e in used) + sum(e['supplemental'] for e in active) + q <= 64,
         'complete Policy reservation exceeds available balance')
    return stage.append(OPEN, parent=parent, phase=phase, ordinal=ordinal, window=window, opened=now,
                        deadline=deadline, primary=primary, intents=intents, supplemental=q, total=total)


def debit(stage, parent_id, command, *, kind, intent=None, now=None):
    _stage(stage)
    now = time.time() if now is None else now
    remaining(CALENDAR, 'audit', now=now)
    p, = [e for e in stage.events if e['event'] == OPEN and e['parent'] == parent_id]
    need(now < p['deadline'] and not any(e['event'] == CLOSE and e['parent'] == parent_id for e in stage.events),
         'special read parent expired/closed')
    need(isinstance(command, list) and command and all(isinstance(x,str) and x for x in command), 'read argv')
    reads = [e for e in stage.events if e['event'] == READ]
    local = [e for e in reads if e['parent'] == parent_id]
    if kind == 'policy':
        need(intent in p['intents'] and sum(e['intent'] == intent for e in local) < 2, 'unreserved Policy query')
    else:
        need(kind == 'primary' and intent is None and sum(e['kind'] == kind for e in local) < p['primary'],
             'unreserved special primary read')
    return stage.append(READ, parent=parent_id, phase=p['phase'], ordinal=p['ordinal'], window=p['window'],
                        kind=kind, intent=intent, read=len(reads)+1, parent_read=len(local)+1,
                        command=command, reserved_at=now, uncertain=True)


def close_parent(stage, parent_id, evidence, *, now=None):
    from reliops.memory.verified import checked_bytes
    checked_bytes(evidence)
    p, = [e for e in stage.events if e['event'] == OPEN and e['parent'] == parent_id]
    need(not any(e['event'] == CLOSE and e['parent'] == parent_id for e in stage.events), 'repeated read parent close')
    return stage.append(CLOSE, parent=parent_id, window=p['window'], evidence=evidence, finished=time.time() if now is None else now)


def verify(events):
    """Reconstruct all reservations in sequence, including unfinished parents.

    Use the same arithmetic as allocation with an in-memory view of the verified
    prefix. Replay invokes no ledger append and no native command.
    """
    class Prefix:
        def __init__(self):
            self.events = []
        def policy(self):
            return {'policy': POLICY}
        def append(self, event, **data):
            return {'event':event, **data}

    prefix = Prefix()
    for original in events:
        e = {k:v for k,v in original.items() if k not in {'sequence','previous','sha256'}}
        action = e['event']
        if action == WINDOW:
            rebuilt = window(prefix,e['ordinal'],now=e['started'])
        elif action == OPEN:
            rebuilt = open_parent(prefix,**{k:e[k] for k in ('ordinal','phase','deadline','primary','intents','window')},
                                  root=e['parent'], now=e['opened'])
        elif action == READ:
            rebuilt = debit(prefix,e['parent'],e['command'],kind=e['kind'],intent=e['intent'],now=e['reserved_at'])
        elif action == CLOSE:
            rebuilt = close_parent(prefix,e['parent'],e['evidence'],now=e['finished'])
        else:
            prefix.events.append(original)
            continue
        need(rebuilt == e, 'completion read accounting replay differs')
        prefix.events.append(original)
    closed = {e['parent'] for e in events if e['event'] == CLOSE}
    reserved = sum(e['total'] for e in events if e['event'] == OPEN and e['parent'] not in closed)
    dispatched = [e for e in events if e['event'] == READ]
    reserved += sum(e['parent'] in closed for e in dispatched)
    return {'windows':sum(e['event'] == WINDOW for e in events),'dispatched_cli_reads':len(dispatched),
            'reserved_cli_reads':reserved,'qualified_candidates':sum(e['event']=='m12_qualified' for e in events)}
