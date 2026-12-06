#!/usr/bin/env python3
"""Pinned M2 launch with one paid readiness cycle per eligible campaign."""
import argparse,json,os,pathlib,subprocess,sys,time,fcntl,contextlib
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/p5'))
from m2_plan import validate
from trusted_env import build
from reliops.agent.m2_accounting import M2Ledger
from reliops.experiments.m12_stage import Stage
from reliops.agent.shared_a_calendar import plan_remaining
from reliops.agent.shared_a_session import roundtrip
from reliops.gateway.contract import digest

@contextlib.contextmanager
def leases(plan):
    locks=[]
    try:
        for name in ('operation.lock','p4-live.lock'):
            path=pathlib.Path(plan['azure_context']['home'])/'.local/state/reliops/azure'/name
            fd=os.open(path,os.O_RDWR|os.O_NOFOLLOW);locks.append(fd)
            info=os.fstat(fd)
            if info.st_uid!=os.getuid() or info.st_mode&0o022:raise ValueError('M2 lease ownership')
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:
        for fd in locks:os.close(fd)


def entry_reference(plan):
    """Reuse one byte-checked handoff only within this bounded entry command."""
    from m12_audit import completion
    if completion(plan):
        from collect_readiness import completion_history
        cooldown, reference, _ = completion_history(plan)
        return max(cooldown, reference['finished'])
    from collect_readiness import anchor,stop_reference
    proof=None
    try:
        if plan.get('handoff_replay_policy'):
            from handoff_replay_scope import Scope
            proof=Scope(plan)
        kwargs={'verified_handoff':proof} if proof is not None else {}
        reference=stop_reference(plan,**kwargs)
        return max(anchor(plan,**kwargs),reference['finished'])
    finally:
        if proof is not None:proof.close()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=('provider-readiness','campaign','lifecycle'))
    parser.add_argument('plan',type=pathlib.Path);parser.add_argument('campaign',type=pathlib.Path)
    a=parser.parse_args();plan=json.loads(a.plan.read_bytes());validate(plan)
    plan_remaining(plan,'campaign' if a.mode=='lifecycle' else a.mode,reserve=120 if a.mode=='provider-readiness' else 0)
    from task_budget import require_active,exposure
    require_active(plan,a.plan);exposure(plan)
    from m2_recovery_contract import route,enabled
    kind,batch=route(plan,a.campaign)
    if (kind=='lifecycle')!=(a.mode=='lifecycle'):raise ValueError('M2 typed launcher route mismatch')
    ordinal=plan['campaign_paths'].index(str(a.campaign))+1 if kind=='research' else None
    env=build(plan,a.plan,a.campaign)
    if sys.executable!=plan['python']:raise ValueError('M2 pinned interpreter')
    code="import json,sys;sys.path.insert(0,sys.argv[1]);from supervisor import verify_closure;verify_closure(json.load(open(sys.argv[2])))"
    subprocess.run([plan['python'],'-I','-B','-c',code,str(ROOT/'scripts/m2'),str(a.plan)],env=env,check=True)
    c=plan['shared_a']
    if a.mode=='lifecycle':
        with leases(plan):
            if time.time()<entry_reference(plan)+1800:raise ValueError('M2 observed-stop cooldown')
            # Prepare the validated local parents before consuming a campaign.
            # The supervisor still exclusively creates its own campaign/batch.
            for parent in {a.campaign.parent,pathlib.Path(batch).parent}:
                parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                info=parent.lstat()
                if parent.is_symlink() or not parent.is_dir() or info.st_uid!=os.getuid() or info.st_mode&0o022:
                    raise ValueError('M2 lifecycle parent ownership')
            stage=Stage(plan['m12']['stage_ledger'])
            try:stage.campaign(plan['candidate'],str(a.campaign),kind='lifecycle')
            finally:stage.close()
    if a.mode=='provider-readiness':
        with leases(plan):
            if enabled(plan):
                from m2_recovery_entry import require_research_entry
                require_research_entry(plan)
            if time.time()<entry_reference(plan)+1800:raise ValueError('M2 observed-stop cooldown')
            stage=Stage(plan['m12']['stage_ledger'])
            try:stage.campaign(plan['candidate'],str(a.campaign))
            finally:stage.close()
            ledger=M2Ledger(c['task_ledger'])
            try:
                authorization=json.loads(pathlib.Path(c['readiness']).read_bytes());prices=json.loads(pathlib.Path(c['price_inventory']).read_bytes())
                if not ledger.events:ledger.bind(authorization,prices)
                elif ledger.policy()['approval']!=authorization:raise ValueError('M2 authorization changed')
                ledger.begin_readiness(ordinal)
            finally:ledger.close()
            try:
                result=roundtrip(c['provider_runtime'],c['readiness'],plan['candidate'],c['price_inventory'],c['task_ledger'],m2=True,campaign=ordinal)
                if result['provider_ready'] is not True:raise ValueError('M2 readiness failed; no retry')
            except BaseException:
                ledger=M2Ledger(c['task_ledger'])
                try:
                    if not any(e['event']=='shared_stop' for e in ledger.events):ledger.append('shared_stop',reason='M2 readiness failure; no retry')
                finally:ledger.close()
                raise
            print(json.dumps(result,sort_keys=True));return
    command=[plan['python'],'-B',str(ROOT/'scripts/m2/supervisor.py'),str(a.plan),batch,str(a.campaign)]
    os.execve(command[0],command,env)

if __name__=='__main__':main()
