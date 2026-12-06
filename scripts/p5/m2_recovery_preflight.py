"""Metered prequalification reads. No activation, mutation or provider path.

An egress mismatch is an entry observation, never retirement. Collection failures
and uncertain reads consume their dispatches. Complete state/activity grading is
separate from collection; this module cannot declare a candidate live-qualified.
"""
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import time

from collect_readiness import Collector, collect_common, save
from m12_plan import bound, need, digest
from reliops.experiments.m12_stage import Stage
from reliops.experiments import m2_recovery_policy as policy


class MeteredCollector(Collector):
    def __init__(self, plan, root, stage, window):
        super().__init__(plan, root)
        self.stage = stage; self.window = window; self.calls = 0

    def request(self, label, args, optional=False):
        need(self.calls < 58, 'complete collection command ceiling')
        from scoped_reads import check
        check(self.plan,label,args)
        if getattr(self,'completion_parent',None):
            from reliops.experiments.m2_completion_reads import debit
            debit(self.stage,self.completion_parent,args,kind='primary')
        else:
            policy.reserve_read(self.stage, self.window, args, now=time.time())
        self.calls += 1
        return super().request(label, args, optional)


def collect(authority, stage_path, origin_ref, output, ordinal=1):
    """Caller must hold both existing operation leases for the whole function."""
    plan = json.loads(bound(origin_ref).read_bytes())
    from m12_audit import completion
    new = completion(plan)
    if new:
        from reliops.experiments import m2_completion_policy, m2_completion_reads as meter
        m2_completion_policy.authority(authority)
        need(plan['m12']['stage_ledger']==str(stage_path) and plan['task_budget']['authority']==authority,
             'completion collection stage/authority differs')
    else:
        policy.authority(authority)
    need(plan['billing_query'] is False, 'prequalification forbids billing queries')
    from m2_doc_access import contract, SOURCES
    from m2_recovery_contract import enabled
    if enabled(plan):
        from m2_recovery_access import contract as recovery_contract,current_static,historical_static
        static=current_static(plan,historical_static(plan))
        rule=recovery_contract(plan)|{'new_cidr':static['aks-before']['apiServerAccessProfile']['authorizedIpRanges'][0]}
    else:
        rule = contract(plan)  # Immutable old receipt supplies context and pinned curl.
    root = Path(output); root.mkdir(mode=0o700)
    stage = Stage(stage_path)
    try:
        need(stage.policy()['authority'] == authority, 'prequalification stage/authority differs')
        if new:
            window=meter.window(stage,ordinal)
            stage.close()
            from m2_completion_capture import prepare
            try:
                prepare(plan,root,'handoff',min(window['deadline'],time.time()+170),ordinal=ordinal,
                        primary=62,window=window['window'])
            finally:stage=Stage(stage_path)
        else:
            policy.complete_pass_capacity(stage, ordinal,required=62 if enabled(plan) else 60)
            window = policy.window(stage, ordinal, now=time.time())
        save(root/'window.json', window)
        values = []; responses = []
        from trusted_env import build
        env = build(plan, origin_ref['path'], root)
        for index, source in enumerate(SOURCES,1):
            command = [str(bound(rule['curl'])), '-q', '-4', '--fail', '--silent',
                       '--show-error', '--max-time', '10', source]
            reservation = (meter.debit(stage,str(root),command,kind='primary') if new else
                           policy.reserve_read(stage, window['window'], command, now=time.time()))
            save(root/f'egress-{index}.intent.json', reservation)
            started = time.time()
            try:
                result = subprocess.run(command, env=env, capture_output=True, timeout=12)
                response = {'exit_code':result.returncode,'stdout':result.stdout.decode(),
                            'stderr':result.stderr.decode(),'started':started,'finished':time.time()}
            except subprocess.TimeoutExpired:
                response = {'exit_code':124,'stdout':'','stderr':'bounded timeout',
                            'started':started,'finished':time.time()}
            save(root/f'egress-{index}.json',response); responses.append(response)
            if response['exit_code'] == 0 and len(response['stdout'].encode()) <= 128:
                try:
                    address = ipaddress.ip_address(response['stdout'].strip())
                    if address.version==4 and address.is_global:values.append(str(address)+'/32')
                except ValueError:pass
        egress = {'sources_agree':len(values)==2 and len(set(values))==1,
                  'matches_saved_binding':values==[rule['new_cidr']]*2,
                  'requests':2,'mutation_authorized_by_observation':False}
        save(root/'egress-result.json',egress)
        # Collect full current state even when egress is temporarily unstable.
        # This does not grant entry or dispatch an API update.
        os.environ['P5_PLAN'] = origin_ref['path']
        collector = MeteredCollector(plan,root,stage,window['window'])
        if new:
            collector.completion_parent=str(root)
            budget=json.loads((root/'completion-policy-reservation.json').read_bytes())
            collector.deadline=min(collector.deadline,time.monotonic()+budget['deadline']-time.time())
        collect_common(collector, plan['activity_anchor_epoch'])
        # Close this ledger descriptor before the proof collector reserves its
        # own supplemental reads. The complete collection remains on one clock.
        if enabled(plan):
            stage.close()
            from m2_recovery_policy_capture import collect as collect_policy
            from prospective_io import read
            try:
                if new:
                    from m2_completion_capture import finish,verify
                    finish(plan,root,lambda n:read(root,n))
                    verify(plan,root)
                else:
                    collect_policy(plan,None,root,lambda n:read(root,n),window['deadline'])
            finally:stage=Stage(stage_path)
        from prospective_io import seal
        result = {'version':'m2-doc-recovery-preflight-v1','authority':authority,
                  'origin':origin_ref,'egress':egress,'collection_complete':True,
                  'scoped_reads':2+collector.calls,'qualified_candidate':False,
                  'entry_admitted':False,'finished':time.time()}
        seal(root,'COLLECTION.json',result)
        if not new:stage.append('m2_recovery_window_closed',window=window['window'],
                     evidence={'path':str(root/'COLLECTION.json'),'sha256':digest((root/'COLLECTION.json').read_bytes())})
        return result
    except BaseException as exc:
        save(root/'FAILURE.json',{'type':type(exc).__name__,'message':str(exc),'observed_at':time.time(),
                               'qualified_candidate':False,'mutation_dispatches':0})
        if new:
            events=[e for e in stage.events if e.get('parent')==str(root)]
            if any(e['event']==meter.OPEN for e in events) and not any(e['event']==meter.CLOSE for e in events):
                meter.close_parent(stage,str(root),{'path':str(root/'FAILURE.json'),'sha256':digest((root/'FAILURE.json').read_bytes())})
        elif 'window' in locals():stage.append('m2_recovery_window_closed',window=window['window'],
                                            failed=True,evidence={'path':str(root/'FAILURE.json'),'sha256':digest((root/'FAILURE.json').read_bytes())})
        raise
    finally:stage.close()
