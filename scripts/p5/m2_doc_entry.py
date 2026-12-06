"""Finite preliminary read collection under M2-DOC authority.

Reuses the accepted resource bindings and native read collector. Historical
policy classifies the new capture against the last admitted audit. This is an
entry preparation, never production qualification, activation or live admission.
Every dispatched read consumes the new stage's handoff pool, even on failure.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_readiness import Collector, collect_common
from m12_plan import bound, need
from production_preactivation import ref, save
from prospective_io import checked, read, seal
from reliops.experiments.m2_doc_policy import authority, RECEIVED
from reliops.gateway.contract import digest
from scoped_reads import check
from trusted_env import build

VERSION = 'm2-doc-preliminary-entry-v1'


def collect(authority_ref, old_plan_ref, inventory_ref, output, engineering=None):
    authority(authority_ref)
    old = json.loads(bound(old_plan_ref).read_bytes())
    inventory = json.loads(bound(inventory_ref).read_bytes())
    if engineering is None:
        need(inventory['stage_retired'] is True and inventory['admitted_cells'] == 12,
             'M2-DOC requires sealed completed predecessor')
        activation=1
    else:
        from m2_doc_successor import verify_record
        verified=verify_record(engineering);record=json.loads(bound(engineering).read_bytes())
        need(record['plan']==old_plan_ref and record['inventory']==inventory_ref, 'M2-DOC engineering entry differs')
        activation=old['task_activation']+1
    for name, item in inventory['files'].items():
        path = Path(name)
        need(not path.is_symlink() and path.stat().st_size == item['bytes']
             and digest(path.read_bytes()) == item['sha256'], 'sealed M2 evidence changed')
    need(inventory['files'][old_plan_ref['path']]['sha256'] == old_plan_ref['sha256'],
         'accepted predecessor plan not sealed')
    if engineering and record['version']=='m2-doc-pause-successor-v1':
        audit={'activity':verified['current_activity']}
    else:
        state = json.loads(sorted(Path(old['batch_root']).glob('event-*.json'))[-1].read_bytes())['state']
        last = state['campaigns'][-1]
        audit_path, = [Path(p) for p in last['audit_evidence'] if p.endswith('/audit.json')]
        need(digest(audit_path.read_bytes()) == last['audit_evidence'][str(audit_path)], 'last audit changed')
        audit = checked(audit_path.parent, 'audit.json')
    output = Path(output)
    output.mkdir(mode=0o700)
    budget = output.parent / 'handoff-budget'
    budget.mkdir(mode=0o700, exist_ok=True)
    lease = os.open(budget / 'lease', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    locks = [lease]
    try:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        contract = {'version': VERSION, 'authority': authority_ref, 'windows': 8,
                    'total_reads': 320, 'seconds_per_window': 1500,
                    'per_pass_seconds': 170, 'per_command_seconds': 30,
                    'full_pass_reserve': 58}
        contract_path = budget / 'contract.json'
        if not contract_path.exists(): save(contract_path, contract)
        need(json.loads(contract_path.read_bytes()) == contract, 'M2-DOC entry budget changed')
        windows = sorted(budget.glob('window-*.json'))
        calls = sorted(budget.glob('call-*.json'))
        need(len(windows) < 8 and 320 - len(calls) >= 58, 'M2-DOC handoff pool exhausted')
        for name in ('operation.lock', 'p4-live.lock'):
            fd = os.open(Path(old['azure_context']['home']) / '.local/state/reliops/azure' / name,
                         os.O_RDWR | os.O_NOFOLLOW)
            locks.append(fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        started = time.time()
        from reliops.agent.shared_a_calendar import epoch
        need(started >= epoch(RECEIVED), 'entry predates M2-DOC authority')
        save(budget / ('window-%03d.json' % (len(windows) + 1)), {
            'version': VERSION, 'started': started, 'root': str(output),
            'authority': authority_ref, 'resource_binding_plan': old_plan_ref,
            'historical_inventory': inventory_ref, 'activation': activation})

        class Bounded(Collector):
            def request(self, label, args, optional=False):
                need(not optional and time.time() - started < 1500, 'M2-DOC entry bound')
                check(self.plan, label, args)
                count = len(list(budget.glob('call-*.json')))
                need(count < 320, 'M2-DOC read pool exhausted')
                save(budget / ('call-%03d.json' % (count + 1)), {
                    'sequence': count + 1, 'root': str(output), 'label': label,
                    'command': args, 'reserved_at': time.time(), 'authority': authority_ref})
                return super().request(label, args, optional)

        # Only the existing trusted environment is selected; no credentials read.
        incoming = {'HOME': old['azure_context']['home'], 'AZURE_CONFIG_DIR': old['azure_context']['path']}
        env = build(old, old_plan_ref['path'], output, incoming)
        previous = dict(os.environ)
        try:
            os.environ.clear(); os.environ.update(env)
            collector = Bounded(old, output)
            collect_common(collector, old['activity_anchor_epoch'])
        finally:
            os.environ.clear(); os.environ.update(previous)
        evaluated = time.time()
        seal(output, 'capture.json', {'version': 'p5-operational-capture-v2',
             'evaluated': evaluated, 'full': True, 'cached_state_source': None,
             'experimental_gate': False, 'window_age': evaluated - started})
        import prospective
        reader = lambda name: read(output, name)
        current = prospective.current_state(old, reader, 'Stopped')
        activity = prospective.activity(old, reader, evaluated, prior=audit['activity']['event_hashes'])
        result = {'version': VERSION, 'state': current, 'activity': activity,
                  'historical_policy_compatible': activity['audit_complete'],
                  'production_qualified': False, 'execution_admitted': False,
                  'collection': ref(output / 'capture.json'), 'authority': authority_ref,
                  'cooldown_reference': max(reader('collection')['finished'],
                                            reader('activity')['finished'], reader('node-activity')['finished']),
                  'new_startups': 0, 'new_provider_requests': 0}
        result['earliest_successor_entry'] = result['cooldown_reference'] + 1800
        save(output / 'ENTRY_PREPARATION.json', result)
        return result
    except BaseException as exc:
        save(output / 'ENTRY_FAILURE.json', {'version': VERSION, 'type': type(exc).__name__,
             'error': str(exc), 'new_startups': 0, 'new_provider_requests': 0,
             'authority': authority_ref, 'recorded_at': time.time()})
        raise
    finally:
        for fd in locks: os.close(fd)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('authority', type=Path)
    parser.add_argument('old_plan', type=Path)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = collect(ref(args.authority), ref(args.old_plan), ref(args.inventory), args.output)
    print(json.dumps({k: result[k] for k in ('historical_policy_compatible', 'execution_admitted',
                                           'earliest_successor_entry')}))


def verify_budget(plan):
    """Check every preliminary native dispatch against its prospective reservation."""
    from scoped_reads import check
    from reliops.agent.shared_a_calendar import epoch
    from m2_doc_contract import task_contract
    task_contract(plan)
    root = Path(plan['handoff_budget']);a = plan['task_budget']['authority']
    need(root.is_absolute() and not root.is_symlink() and root.stat().st_uid==os.getuid()
         and not root.stat().st_mode & 0o077, 'M2-DOC handoff ownership')
    expected={'version':VERSION,'authority':a,'windows':8,'total_reads':320,
              'seconds_per_window':1500,'per_pass_seconds':170,'per_command_seconds':30,'full_pass_reserve':58}
    need(json.loads((root/'contract.json').read_bytes())==expected,'M2-DOC handoff contract')
    paths=sorted(root.glob('window-*.json'));calls=sorted(root.glob('call-*.json'))
    need([p.name for p in paths]==['window-%03d.json'%i for i in range(1,len(paths)+1)]
         and [p.name for p in calls]==['call-%03d.json'%i for i in range(1,len(calls)+1)]
         and 1<=len(paths)<=8 and len(calls)<=320,'M2-DOC finite handoff ordinals')
    windows=[json.loads(p.read_bytes()) for p in paths];by_root={w['root']:w for w in windows}
    need(len(windows)==len(by_root) and all(w['version']==VERSION and w['authority']==a
         and 1<=w['activation']<=plan['task_activation'] and w['started']>=epoch(RECEIVED)
         for w in windows),'M2-DOC handoff identity')
    keys=set()
    for i,p in enumerate(calls,1):
        c=json.loads(p.read_bytes());w=by_root[c['root']];key=(c['root'],c['label'])
        need(c['sequence']==i and c['authority']==a and key not in keys
             and 0<=c['reserved_at']-w['started']<1500,'M2-DOC read reservation')
        check(plan,c['label'],c['command']);keys.add(key)
        command=Path(c['root'])/'readiness-commands'/(c['label']+'.command.json')
        if command.exists():need(json.loads(command.read_bytes())==c['command'],'M2-DOC read changed')
    actual={(str(Path(w['root'])),p.name.removesuffix('.command.json')) for w in windows
            for p in Path(w['root']).glob('readiness-commands/*.command.json')}
    need(actual<=keys,'M2-DOC unreserved read')
    return {'windows':len(windows),'reserved_cli_reads':len(calls),'dispatched_cli_reads':len(actual)}
