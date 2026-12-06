"""Offline diagnosis of a quarantined M1 cycle. Never confers admission."""
import argparse
import importlib.util
import pathlib
import sys
from reliops.gateway.contract import decode, digest, encode
from reliops.environment.p4_ledger import validate_chain
from reliops.evaluation.p5_support_v2 import score
from reliops.evaluation.p4_recovery import records as validate_records

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'infra/socialnetwork'))
spec = importlib.util.spec_from_file_location('m1_protected_records', ROOT/'infra/socialnetwork/protected_records.py')
records = importlib.util.module_from_spec(spec); spec.loader.exec_module(records)
sys.path.pop(0)


def need(value, reason):
    if not value: raise ValueError(reason)


def capture(raw):
    """Read an already saved native capture, including the old six-row boundary.

    This diagnoses the rejected capture; it does not enlarge the live collector.
    Equal before/after counts are required, and no omitted row is reconstructed.
    """
    lines=raw.decode().strip().splitlines()
    need(len(lines)>=2 and lines[0].startswith('P4COUNT:') and lines[-1]==lines[0],
         'native count/capture incomplete')
    count=int(lines[0].split(':',1)[1])
    rows=records.parse_records('\n'.join(lines[1:-1])) if lines[1:-1] else []
    need(0<=count<=6 and len(rows)==count and len({digest(r) for r in rows})==count,
         'native rows incomplete or duplicated')
    return rows


def compare(before, final, operations):
    need(before['users']==final['users'] and all(p in final['posts'] for p in before['posts']),
         'protected records changed or absent')
    added=[p for p in final['posts'] if p not in before['posts']]
    expected={op['payload']['text']:phase for phase,op in operations.items()}
    need(len(expected)==len(operations) and len(added)==len(expected) and
         {p['text'] for p in added}==set(expected), 'unattributed/absent extra write')
    return {'protected_users_unchanged':True,'protected_posts_unchanged':True,
            'new_post_count':len(added),'new_posts_attributable_to':sorted(expected.values()),
            'activation_write_later_present':any(expected[p['text']]=='fault_activation' for p in added)}


def diagnose(root, plan_path):
    root=pathlib.Path(root);plan_path=pathlib.Path(plan_path)
    plan=decode(plan_path.read_bytes())
    need(root.parent.as_posix() in plan['campaign_paths'],'campaign not bound to plan')
    files={str(p.relative_to(root)):digest(p.read_bytes()) for p in root.rglob('*') if p.is_file() and p!=root/'SHA256.json'}
    need(not any(p.is_symlink() for p in root.rglob('*')) and
         files==decode((root/'SHA256.json').read_bytes()),'failed cycle inventory changed')
    need((root/'QUARANTINE.json').exists(),'diagnosis requires quarantined cycle')
    read=lambda n:decode((root/n).read_bytes())
    identity=read('identity.json')
    need(identity['candidate']==plan['candidate'] and identity['namespace'] in plan['namespaces'],
         'failed cycle candidate/namespace binding')
    phases=validate_chain([decode(x) for x in (root/'lifecycle.jsonl').read_bytes().splitlines()])
    intents=[e['data']['operation'] for e in phases if e['event']=='app_intent']
    need(all(sum(op['phase']==phase for op in intents)==1 for phase in ('fault_activation','final_grade')),
         'missing/duplicate phase intent')
    operations={op['phase']:op for op in intents}
    selected={k:operations[k] for k in ('fault_activation','final_grade')}
    report=read('failure-report.json');before=report['protected_snapshot']
    captures={}
    refs={}
    for kind in ('users','posts'):
        paths=list(root.glob('*-final_grade-after-'+kind+'.stdout'))
        need(len(paths)==1,'ambiguous final native capture')
        f=paths[0];need(read(f.name.replace('.stdout','.result.json'))['returncode']==0,'failed native capture')
        captures[kind]=capture(f.read_bytes());refs[f.name]=digest(f.read_bytes())
    validate_records(before,identity['episode_id'],identity['initialization_id'])
    validate_records(before|captures|{'counts':{k:len(v) for k,v in captures.items()}},
                     identity['episode_id'],identity['initialization_id'])
    result=compare(before,captures,selected)
    observations=[read('fault_activation-after.json')]+[read('activation-reconcile-'+str(i)+'.json') for i in range(2)]
    need(all(x['users']==before['users'] and x['posts']==before['posts'] for x in observations),
         'original absence observations differ')
    response=read('fault_activation-response.json')
    need(response['http_success'] is False and response['write_attempted'] is True,
         'activation dispatch/failure not established')
    journal=[decode(x) for x in (root/'scored-journal.jsonl').read_bytes().splitlines()]
    support=score(journal)
    repairs=[e for e in journal if e['event']=='repair_request']
    need(len(repairs)==1,'single deterministic repair not established')
    result.update(version='m1-failed-cycle-diagnosis-v1',candidate=plan['candidate'],
                  plan_sha256=digest(plan_path.read_bytes()),cycle_inventory_sha256=digest((root/'SHA256.json').read_bytes()),
                  lifecycle_sha256=digest((root/'lifecycle.jsonl').read_bytes()),
                  journal_sha256=digest((root/'scored-journal.jsonl').read_bytes()),
                  native_capture_sha256=refs,initial_absence_captures=3,
                  original_snapshot_guard_passed=len(captures['posts'])<6,
                  independent_first_repair_support=support['classification'],repair_requests=len(repairs),
                  final_recovery_admitted=False,successor_reset_admitted=False,cycle_admitted=False,
                  delayed_write_commit_time_known=False,
                  limitation='Presence is bounded by saved observations; HTTP failure is not cancellation. Protected record comparison does not certify complete reset or recovery.')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=pathlib.Path);parser.add_argument('plan',type=pathlib.Path)
    parser.add_argument('output',type=pathlib.Path)
    args=parser.parse_args()
    with args.output.open('xb') as stream:stream.write(encode(diagnose(args.root,args.plan)))


if __name__=='__main__':main()
