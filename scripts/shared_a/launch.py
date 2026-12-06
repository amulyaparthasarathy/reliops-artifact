#!/usr/bin/env python3
"""Pinned P5 trusted launch. No whole-host environment inheritance or fallback."""
import argparse
import json
import os
import pathlib
import sys
import subprocess
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'p5'))
from trusted_env import ROOT, build
from plan_shared_a import validate


def retire_provider_failure(plan,reason):
    import importlib.util
    spec=importlib.util.spec_from_file_location('shared_provider_failure',ROOT/'scripts/shared_a/supervisor.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.retire_model(plan,reason)
    batch=module.Ledger(plan['batch_root'],plan['candidate'],plan['owner'],audit=True)
    try:
        if not batch.state['closed']:batch.append('fail',reason=reason)
    finally:batch.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('readiness', 'provider-readiness', 'campaign'))
    parser.add_argument('plan', type=pathlib.Path)
    parser.add_argument('output', type=pathlib.Path)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    from reliops.agent.shared_a_calendar import plan_remaining
    plan_remaining(plan,args.mode,reserve=120 if args.mode=='provider-readiness' else 170 if args.mode=='readiness' else 0)
    validate(plan)
    from task_budget import require_active
    require_active(plan,args.plan)
    env = build(plan, args.plan, args.output)
    if sys.executable != plan['python']:
        raise ValueError('launcher interpreter differs from pinned plan')
    code="import json,sys; sys.path.insert(0,sys.argv[1]); from supervisor import verify_closure; verify_closure(json.load(open(sys.argv[2])))"
    subprocess.run([plan['python'],'-I','-B','-c',code,str(ROOT/'scripts/shared_a'),str(args.plan.absolute())],env=env,check=True)
    if args.mode == 'readiness':
        command = ['/bin/bash', str(ROOT/'scripts/p5/readiness.sh')]
    elif args.mode == 'provider-readiness':
        from reliops.agent.shared_a_session import roundtrip
        c=plan['shared_a']
        from reliops.agent.shared_a_accounting import SharedLedger
        try:
            ledger=SharedLedger(c['task_ledger'])
            try:
                authorization=json.loads(pathlib.Path(c['readiness']).read_bytes())
                prices=json.loads(pathlib.Path(c['price_inventory']).read_bytes())
                if not ledger.events:ledger.bind(authorization,prices)
                elif ledger.policy()['approval']!=authorization:raise ValueError('shared ledger authority changed')
            finally:ledger.close()
            result=roundtrip(c['provider_runtime'],c['readiness'],plan['candidate'],c['price_inventory'],c['task_ledger'])
        except BaseException as exc:
            retire_provider_failure(plan,'provider readiness failed: '+type(exc).__name__)
            raise
        if result.get('provider_ready') is not True:
            retire_provider_failure(plan,'provider readiness rejected; no retry')
        print(json.dumps(result,sort_keys=True))
        return
    else:
        command = [plan['python'], '-B', str(ROOT/'scripts/shared_a/supervisor.py'),
                   str(args.plan.absolute()), plan['batch_root'], str(args.output.absolute())]
    os.execve(command[0], command, env)


if __name__ == '__main__': main()
