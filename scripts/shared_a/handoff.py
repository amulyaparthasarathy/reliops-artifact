#!/usr/bin/env python3
"""Bounded future read-only handoff; execution requires separate owner authority."""
import argparse,fcntl,json,os,pathlib,sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'p5'))
from plan_shared_a import validate
from trusted_env import build
from handoff_wait import run
from operational_handoff import bound
from reliops.gateway.contract import encode


def main():
    parser=argparse.ArgumentParser()
    for k in ('plan','template','budget','output'):parser.add_argument(k,type=pathlib.Path)
    a=parser.parse_args();plan=json.loads(a.plan.read_bytes());validate(plan,live=False)
    from reliops.agent.shared_a_calendar import plan_remaining
    plan_remaining(plan,'handoff',reserve=1500)
    if plan.get('owner_approved') is not True:raise ValueError('separate read-only Azure authority required')
    authority=plan['managed_lifecycle']['authority'];bound({'authority':authority},'authority')
    env=build(plan,a.plan,a.output)
    os.environ.clear();os.environ.update(env)
    locks=[]
    try:
        for name in ('operation.lock','p4-live.lock'):
            fd=os.open(pathlib.Path.home()/'.local/state/reliops/azure'/name,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
            locks.append(fd);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        manifest,result=run(plan,json.loads(a.template.read_bytes()),a.budget,a.output,authority)
        print(encode({'manifest':manifest,'result':result}).decode())
    finally:
        for fd in locks:os.close(fd)
if __name__=='__main__':main()
