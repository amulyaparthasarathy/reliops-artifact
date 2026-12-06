#!/usr/bin/env python3
"""Pinned P5 trusted launch. No whole-host environment inheritance or fallback."""
import argparse
import json
import os
import pathlib
import sys
import subprocess
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from trusted_env import ROOT, build


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('readiness', 'campaign'))
    parser.add_argument('plan', type=pathlib.Path)
    parser.add_argument('output', type=pathlib.Path)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    env = build(plan, args.plan, args.output)
    if sys.executable != plan['python']:
        raise ValueError('launcher interpreter differs from pinned plan')
    code="import json,sys; sys.path.insert(0,sys.argv[1]); from supervisor import verify_closure; verify_closure(json.load(open(sys.argv[2])))"
    subprocess.run([plan['python'],'-I','-B','-c',code,str(ROOT/'scripts/p5'),str(args.plan.absolute())],env=env,check=True)
    if args.mode == 'readiness':
        command = ['/bin/bash', str(ROOT/'scripts/p5/readiness.sh')]
    else:
        command = [plan['python'], '-B', str(ROOT/'scripts/p5/supervisor.py'),
                   str(args.plan.absolute()), plan['batch_root'], str(args.output.absolute())]
    os.execve(command[0], command, env)


if __name__ == '__main__': main()
