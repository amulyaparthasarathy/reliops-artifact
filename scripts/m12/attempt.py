#!/usr/bin/env python3
"""Read-only prospective M1 disposition; no retrospective recertification."""
import argparse
import importlib.util
import pathlib
from reliops.gateway.contract import decode, digest, encode
from reliops.evaluation.delayed_write_recovery import grade
from reliops.evaluation.p5_support_v2 import score

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('p5_common_attempt', ROOT/'scripts/p4/attempt.py')
common = importlib.util.module_from_spec(spec)
spec.loader.exec_module(common)


def classify(root, exit_code, witness=False):
    try:
        root = pathlib.Path(root)
        paths = [p for p in root.rglob('*') if p.is_file() and p != root/'SHA256.json']
        common.need(not any(p.is_symlink() for p in root.rglob('*')), 'symlink in evidence')
        actual = {str(p.relative_to(root)):digest(p.read_bytes()) for p in paths}
        common.need(actual == decode((root/'SHA256.json').read_bytes()), 'terminal inventory incomplete or changed')
        common.need(not (root/'QUARANTINE.json').exists(), 'quarantined attempt')
        exports=list(root.glob('*-fixture-state-export.result.json'))
        common.need(len(exports)==1 and decode(exports[0].read_bytes()).get('returncode')==0, 'state export missing/failed')
        exported=exports[0].with_name(exports[0].name.replace('.result.json','.stdout'))
        common.need((root/'fixture-state.tar.gz').read_bytes()==exported.read_bytes() and exported.stat().st_size>0, 'state export archive differs')

        if witness:
            result = common.classify(root,exit_code,True)
        else:
            import sys
            sys.path.insert(0,str(ROOT/'scripts/m12'))
            from evidence import verify_native
            report=decode((root/'report.json').read_bytes())
            phases=common.validate_chain([decode(x) for x in (root/'lifecycle.jsonl').read_bytes().splitlines()])
            events=[decode(x) for x in (root/'scored-journal.jsonl').read_bytes().splitlines()]
            archived=[decode(x) for x in (root/'archived-audit/events.jsonl').read_bytes().splitlines()]
            common.need(archived[:len(events)]==events,'common trace changed')
            reset=decode((root/'reset-local.json').read_bytes())
            common.need(all(reset.get(k) is True for k in common.LOCAL) and not (root/'runtime').exists(),'local reset/revocation incomplete')
            verify_native(root,report,phases)
            recovery,support=grade(report,phases,events),score(events)
            common.need(recovery==decode((root/'recovery.json').read_bytes()) and support==decode((root/'support.json').read_bytes()),'independent prospective rescore differs')
            common.need(exit_code==0 and recovery['verified_recovery'] and support['classification']=='supported','independent prospective outcome failed')
            result={'classification':'passed','reason':'prospective outcome verified; actual successor reset required','recovery':recovery,'support':support}
        common.need(result['classification'] == ('witness' if witness else 'passed'), 'P5 failed admission: '+result['reason'])
        if not witness:
            gate = decode((root/'gate-b.json').read_bytes())
            common.need(gate['passed'] is True and gate['diagnostic_history_shared'] is False, 'application gate missing')
            gate_binding = decode((root/'trusted-gate-b/binding.json').read_bytes())
            binding = decode((root/'binding.json').read_bytes())
            common.need(gate_binding['capability_sha256'] != binding['capability_sha256'] and
                        gate_binding['episode_id'] != binding['episode_id'], 'healthy diagnostic context reused')
            events = [decode(x) for x in (root/'scored-journal.jsonl').read_bytes().splitlines()]
            common.need(all(e['experiment_id']=='p5-development-v2' for e in events), 'execution version mismatch')
            common.need(sum(e['event']=='repair_request' for e in events) <= 1, 'playbook repair cap')
            gate_events=[decode(x) for x in (root/'trusted-gate-b/scored-journal.jsonl').read_bytes().splitlines()]
            common.need(gate['binding_sha256']==digest(gate_binding) and gate['journal_sha256']==digest(gate_events), 'gate evidence substituted')
            common.need(not any(r['mutable'] for r in gate_binding['resources'].values()), 'healthy gate has mutation permissions')
            from reliops.evaluation.p4_support import common_prefix
            first, healthy=common_prefix(gate_events)
            common.need(first is None and healthy and any(e['event']=='revoked' for e in gate_events), 'healthy gate history invalid')
            _, diagnostic=common_prefix(events)
            common.need(not {o['id'] for o in healthy}&{o['id'] for o in diagnostic}, 'healthy observations leaked')

        return result | {'version':'m12-delayed-attempt-v1'}
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return {'version':'m12-delayed-attempt-v1','classification':'terminal','reason':str(exc)}


if __name__ == '__main__':
    p=argparse.ArgumentParser(); p.add_argument('root',type=pathlib.Path); p.add_argument('exit_code',type=int)
    p.add_argument('--witness',action='store_true'); a=p.parse_args()
    print(encode(classify(a.root,a.exit_code,a.witness)).decode())
