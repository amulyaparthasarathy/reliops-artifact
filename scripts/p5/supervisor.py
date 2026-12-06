#!/usr/bin/env python3
"""Finite supervisor, with explicit future authorization and immutable plan inputs.

Importing this file is inert. The live entrypoint requires an approved plan.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import pathlib
import signal
import subprocess
import sys
import time
from reliops.gateway.failure import exception_record
from reliops.gateway.contract import decode, digest, encode
from reliops.environment.p5_campaign import initial, advance, elapsed, SETUP_RESERVATION

ROOT=pathlib.Path(__file__).resolve().parents[2]

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    result=importlib.util.module_from_spec(spec); spec.loader.exec_module(result); return result

clock_module=module('p5_clock',ROOT/'scripts/p4/elapsed.py')
attempt=module('p5_attempt',ROOT/'scripts/p5/attempt.py')
trusted_env=module('p5_trusted_env',ROOT/'scripts/p5/trusted_env.py')
readiness_policy=module('p5_readiness_policy',ROOT/'scripts/p5/readiness_policy.py')
# Trusted script imports, never staged into an evaluated role.
if str(ROOT/'scripts/p5') not in sys.path: sys.path.insert(0,str(ROOT/'scripts/p5'))
from campaign_audit import initial, advance


def save(path,value):
    with pathlib.Path(path).open('xb') as f:
        f.write(encode(value)); f.flush(); os.fsync(f.fileno())
    fd=os.open(pathlib.Path(path).parent,os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


class Ledger:
    initial = staticmethod(initial)
    advance = staticmethod(advance)
    def __init__(self,root,candidate,owner,audit=None):
        self.root=pathlib.Path(root); self.root.mkdir(mode=0o700,exist_ok=True)
        self.fd=os.open(self.root/'lease',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try: fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BaseException: os.close(self.fd); raise
        try:
            stored=sorted(self.root.glob('event-*.json'))
            if audit is None and stored:audit=decode(stored[0].read_bytes())['state'].get('audit_version') in ('p5-audit-finalization-v1','m1-m2-audit-finalization-v2','m2-doc-completion-audit-v1')
            self.state=self.initial(candidate,owner,bool(audit)); self.events=[]; previous='0'*64
            for path in sorted(self.root.glob('event-*.json')):
                event=decode(path.read_bytes()); body={k:v for k,v in event.items() if k!='sha256'}
                if event['sequence']!=len(self.events)+1 or event['previous']!=previous or digest(body)!=event['sha256']:
                    raise ValueError('campaign journal corrupt')
                self.state=self.advance(self.state,event['action'],clock=event['clock'],**event['data'])
                if self.state!=event['state']: raise ValueError('campaign replay differs')
                self.events.append(event); previous=event['sha256']
        except BaseException:
            os.close(self.fd)
            raise
    def append(self,action,*,clock=None,**data):
        current=clock or clock_module.sample()
        state=self.advance(self.state,action,clock=current,**data)
        body={'sequence':len(self.events)+1,'previous':self.events[-1]['sha256'] if self.events else '0'*64,
              'action':action,'clock':current,'data':data,'state':state}
        event=body|{'sha256':digest(body)}
        save(self.root/f'event-{len(self.events)+1:04d}.json',event)
        self.events.append(event); self.state=state
        return event
    def suspend(self): fcntl.flock(self.fd,fcntl.LOCK_UN)
    def resume(self):
        os.close(self.fd)
        self.__init__(self.root,self.state['candidate'],self.state['owner'])
    def close(self): os.close(self.fd)


def verify_inputs(plan):
    if "m1" in plan:
        from m12_plan import validate_m1
        return validate_m1(plan)
    if "shared_a" in plan: raise ValueError("shared A requires its own launcher")
    if 'workload_transport' in plan:
        from reliops.gateway.kube import P5_WORKLOAD_RAW_LIMIT
        if plan['workload_transport'] != {'version':'p5-workload-transport-v2',
                                         'inventory_raw_bytes':P5_WORKLOAD_RAW_LIMIT,
                                         'other_raw_bytes':262144} or plan.get('managed_lifecycle',{}).get('version') not in ('p5-managed-lifecycle-v4','p5-managed-lifecycle-v5'):
            raise ValueError('P5 workload transport binding differs')
    if plan.get('managed_lifecycle',{}).get('version')=='p5-managed-lifecycle-v5':
        from development_reentry import contract
        contract(plan)
    if 'retired_setup_credentials' in plan:
        from retired_access import contract
        contract(plan)
    from startup_inputs import validate
    validate(plan)
    if 'startup_publication' in plan:
        from publication_policy import contract as publication_contract
        publication_contract(plan)
        if (plan.get('managed_lifecycle',{}).get('version'),plan.get('task_budget',{}).get('version')) not in (
                ('p5-managed-lifecycle-v3','p5-task-budget-v2'),('p5-managed-lifecycle-v4','p5-task-budget-v3'),('p5-managed-lifecycle-v5','p5-task-budget-v4')):
            raise ValueError('publication plan lacks task-wide authority bindings')
        from handoff_wait import verify_budget
        verify_budget(plan)
    if plan.get('managed_lifecycle',{}).get('version')in ('p5-managed-lifecycle-v2','p5-managed-lifecycle-v3','p5-managed-lifecycle-v4','p5-managed-lifecycle-v5'):
        from task_budget import contract
        contract(plan)
    if plan.get('version') not in ('p5-execution-plan-v3','p5-execution-plan-v4','p5-execution-plan-v5','p5-execution-plan-v6','p5-execution-plan-v7') or plan.get('owner_approved') is not True:
        raise ValueError('separate exact owner approval required')
    if plan.get('model_dispatches')!=0 or plan.get('azure_incremental_ceiling')!=50:
        raise ValueError('execution envelope differs')
    if not plan.get('subscription_id') or not plan.get('tenant_id') or not plan.get('user_object_id_sha256'):
        raise ValueError('nonsecret target/owner identity unresolved')
    if len(plan['namespaces'])!=4 or len(plan['witness_namespaces'])!=2 or len(set(plan['namespaces']+plan['witness_namespaces']))!=6:
        raise ValueError('six distinct finite resource slots required')
    verify_closure(plan)
    readiness_policy.forecast(plan,now=clock_module.sample()['wall'])


def verify_closure(plan):
    trusted_env.check_running(plan)
    context_path=pathlib.Path(plan['azure_context_file'])
    if decode(context_path.read_bytes())!=plan['azure_context']:
        raise ValueError('frozen Azure context selection differs')
    required=[context_path,pathlib.Path(plan['azure_context']['home'])/'.local/state/reliops/azure/config.sh',ROOT/'scripts/p5/supervisor.py',ROOT/'scripts/p5/controller_v2.py',ROOT/'scripts/p5/watchdog.py',ROOT/'scripts/p5/management.sh',
              pathlib.Path(plan['selector_scenario']),pathlib.Path(plan['numeric_scenario']),
              pathlib.Path(plan['python']),pathlib.Path(plan['helm'])]
    required += [p for directory in ('src/reliops','scripts/p3','scripts/p4','scripts/p5','configs/p3','configs/p4','configs/p5','infra/socialnetwork')
                 for p in (ROOT/directory).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    for key in ('client_runtime','gateway_runtime','chart'):
        required += [p for p in pathlib.Path(plan[key]).rglob('*') if p.is_file() and not p.is_symlink()]
    if not all(str(p.absolute()) in plan['closure'] for p in required):
        raise ValueError('incomplete execution closure')
    for path,record in plan['closure'].items():
        p=pathlib.Path(path)
        if p.is_symlink() and str(p.resolve())!=record.get('symlink_target'):
            raise ValueError('execution symlink changed: '+path)
        if digest(p.read_bytes())!=record['sha256'] or (p.stat().st_mode&0o777)!=record['mode']:
            raise ValueError('execution closure changed: '+path)
    if digest(plan['closure'])!=plan['candidate']: raise ValueError('candidate identity mismatch')


def controller_command(plan,root,index,anchor,previous=None,retired=None,witness=False):
    namespace=(plan['witness_namespaces'] if witness else plan['namespaces'])[index]
    from m12_delayed_plan import controller_path
    args=[plan['python'],'-B',str(controller_path(plan) if 'm1' in plan else ROOT/'scripts/p5/controller_v2.py'),'--output',str(root),
          '--scenario',plan['selector_scenario'] if witness or index<3 else plan['numeric_scenario'],
          '--kubeconfig',plan['kubeconfig'],'--helm',plan['helm'],'--chart',plan['chart'],
          '--client-runtime',plan['client_runtime'],'--gateway-runtime',plan['gateway_runtime'],
          '--namespace',namespace,'--owner',plan['owner'],'--session',plan['session'],
          '--candidate',plan['candidate'],'--admission-deadline',str(anchor['wall']+5400),
          '--campaign-deadline',str(anchor['wall']+7200),'--batch',plan['batch_root']]
    if witness: args+=['--reset-only']
    if previous: args+=['--previous',str(previous)]
    if retired: args+=['--retired',str(retired)]
    return args


def shutdown_evidence(root,require_v2=False,require_v3=False,require_prospective=False):
    if (root/'shutdown-prospective.json').exists():
        from prospective_stop import verify_power
        return verify_power(root)
    if require_prospective:raise ValueError('prospective shutdown receipt required; no legacy fallback')
    roots=[p for p in root.glob('stop-*') if p.is_dir() and (p/'independent-aks.json').is_file() and (p/'independent-vmss.json').is_file()]
    if len(roots)!=1 or not (root/'STOPPED').is_file(): raise ValueError('independent shutdown evidence missing/ambiguous')
    aks=decode((roots[0]/'independent-aks.json').read_bytes());vmss=decode((roots[0]/'independent-vmss.json').read_bytes())
    if aks['name']!='withheld-cluster-name.invalid' or aks['powerState']['code']!='Stopped' or aks['provisioningState']!='Succeeded' or len(vmss)!=1 or vmss[0]['sku']['capacity']!=0:
        raise ValueError('independent shutdown failed')
    paths=[roots[0]/'independent-aks.json',roots[0]/'independent-vmss.json',root/'STOPPED']
    receipt=root/('shutdown-v3.json' if require_v3 or (root/'shutdown-v3.json').exists() else 'shutdown-v2.json')
    if require_v2 or require_v3 or receipt.exists():
        r=decode(receipt.read_bytes())
        if r['version']!=('p5-shutdown-v3' if receipt.name=='shutdown-v3.json' else 'p5-shutdown-v2') or r['cluster_id']!=aks['id'] or r['vmss_id']!=vmss[0]['id'] or r['clock_anchor_sha256']!=digest((root/'clock-anchor.json').read_bytes()):
            raise ValueError('P5 shutdown identity/clock mismatch')
        required={str(p.relative_to(root)) for p in paths[:2]}|{str((roots[0]/n).relative_to(root)) for n in ('ownership.json','retained-resources.json','evaluation-time.json')}
        if receipt.name=='shutdown-v3.json':
            budget=decode((root/'stop-budget-v3.json').read_bytes())
            if budget['version']!='p5-stop-budget-v3' or budget['clock_anchor_sha256']!=r['clock_anchor_sha256'] or not budget['started_clock']<=r['completed_clock']<budget['deadline_clock'] or budget['deadline_clock']!=min(decode((root/'clock-anchor.json').read_bytes())['wall']+7200,budget['started_clock']+600):
                raise ValueError('P5 shutdown budget mismatch')
            required|={'stop-budget-v3.json',str((roots[0]/'terminal-activity.json').relative_to(root))}
        if not required<=set(r['files']):raise ValueError('P5 shutdown inventory incomplete')
        for name,h in r['files'].items():
            path=root/name
            if pathlib.Path(name).is_absolute() or '..' in pathlib.Path(name).parts or path.is_symlink() or digest(path.read_bytes())!=h:
                raise ValueError('P5 shutdown receipt changed')
        paths += [receipt]+[root/n for n in r['files']]+[root/'clock-anchor.json',root/'STOP_REQUESTED']
    return {str(p.absolute()):digest(p.read_bytes()) for p in paths}


class Supervisor:
    def __init__(self,plan,path,root,*,leases=()):
        self.plan=plan; self.path=path; self.root=root; self.child=None
        self.leases=tuple(leases)
    def execute(self,label,args,seconds,env):
        save(self.root/(label+'.command.json'),args)
        with (self.root/(label+'.stdout')).open('xb') as out,(self.root/(label+'.stderr')).open('xb') as err:
            self.child=subprocess.Popen(args,stdout=out,stderr=err,env=env,close_fds=True,
                pass_fds=self.leases if 'attribution_containment' in self.plan and label=='closeout' else (),start_new_session=True)
            try: code=self.child.wait(timeout=seconds)
            except BaseException:
                os.killpg(self.child.pid,signal.SIGTERM)
                anchor=decode((self.root/'clock-anchor.json').read_bytes())
                grace=max(0,min(480,7200-elapsed(anchor,clock_module.sample())))
                try: self.child.wait(timeout=grace)
                except subprocess.TimeoutExpired: os.killpg(self.child.pid,signal.SIGKILL); self.child.wait(timeout=5)
                raise
            finally: self.child=None
        save(self.root/(label+'.exit.json'),code)
        return code
    def run(self,batch):
        plan=self.plan; verify_inputs(plan)
        if plan.get('version') in ('p5-execution-plan-v6','p5-execution-plan-v7') and batch.state.get('audit_version')!=plan['prospective']['audit']['version']:
            raise ValueError('prospective batch version mismatch')
        if batch.state['campaigns'] and batch.state.get('audit_version') and batch.state['campaigns'][-1].get('audit_status')!='finalized':
            raise ValueError('prior audit incomplete; no new gate or startup')
        if batch.state['closed'] or batch.state['pending_reset']:
            raise ValueError('closed batch or active predecessor cannot restart')
        # A second startup is possible only after independently verified shutdown.
        # No active campaign or intent is resumed following interruption.
        if batch.state['campaigns'] and not batch.state['campaigns'][-1]['shutdown_verified']:
            raise ValueError('unfinished campaign quarantined')
        anchor=clock_module.sample(); save(self.root/'clock-anchor.json',anchor)
        env=trusted_env.build(plan,self.path,self.root)
        if 'attribution_containment' in plan:
            from attribution_containment import lease_environment
            env.update(lease_environment(self.leases))
        adapter=['bash',str(ROOT/'scripts/p5/management.sh')]
        try:
            if self.execute('management-gate',adapter+['A'],180,env):
                raise ValueError('management Gate A failed')
        except BaseException as exc:
            batch.append('fail',reason='management Gate A failed: '+type(exc).__name__)
            save(self.root/'QUARANTINE.json',{'reason':type(exc).__name__,'resume_allowed':False,'cause':exception_record(exc)})
            raise
        batch.append('campaign',clock=anchor,gate_a=True,owner=plan['owner'],publication_required='startup_publication' in plan)
        # The independent watchdog retains the same host leases after parent loss.
        watch=subprocess.Popen([plan['python'],'-B',str(ROOT/'scripts/p5/watchdog.py'),str(self.path),str(self.root),str(os.getpid())],
                               env=env,close_fds=True,pass_fds=self.leases,start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            if plan.get('version') in ('p5-execution-plan-v6','p5-execution-plan-v7'):
                from prospective_io import intent
                intent(plan,self.root,'start')
            from publication_policy import seconds
            startup_limit=seconds(plan)
            if self.execute('startup',adapter+['start'],startup_limit-elapsed(anchor,clock_module.sample()),env): raise ValueError('startup or management inventory failed')
            if 'startup_publication' in plan:
                from publication_wait import run as wait_publication
                wait_publication(plan,self.root,lambda left:self.execute('startup-refresh',adapter+['refresh'],left,env))
                ready=self.root/'startup-publication/ready.json'
                batch.append('publication_ready',evidence={str(ready):digest(ready.read_bytes())})
            elif plan.get('version') in ('p5-execution-plan-v6','p5-execution-plan-v7'):
                from prospective_io import collect_phase
                left=1800-elapsed(anchor,clock_module.sample())
                if left<=0: raise ValueError('startup evidence deadline')
                collect_phase(plan,self.root/'prospective-startup',self.root,'startup',min(170,left))
            selected_attempt=module('m12_selected_attempt',ROOT/'scripts/m12/attempt.py') if plan.get('m12',{}).get('write_contract') else attempt
            prior=None
            from m12_delayed_plan import retired_path
            retired=batch.state['witnesses'][-1]['root'] if batch.state['witnesses'] else retired_path(plan) if 'm1' in plan else None
            for index in range(len(batch.state['attempts']),6 if 'm1' in plan else 4):
                age=elapsed(anchor,clock_module.sample())
                if age>=5400 or 7200-age<(4155 if 'm1' in plan else SETUP_RESERVATION): break
                root=self.root/f'incident-{index+1}'
                batch.append('attempt',mechanism='selector' if index<3 else 'numeric',root=str(root))
                batch.suspend()
                try: code=self.execute(f'incident-{index+1}',controller_command(plan,root,index,anchor,prior,retired),7200-age-600,env)
                finally: batch.resume()
                outcome=selected_attempt.classify(root,code); save(self.root/f'incident-{index+1}.disposition.json',outcome)
                if outcome['classification']!='passed':
                    batch.append('result',disposition='terminal'); raise ValueError('failed admission closes batch')
                proof=decode((root/'reset-local.json').read_bytes())
                reset_anchor={'boot_id':proof['clock_boot_id'],'monotonic':proof['reset_started_monotonic'],
                              'boottime':proof['reset_started_boottime'],'wall':clock_module.sample()['wall']}
                batch.append('result',disposition='passed',export_verified=True,audit_verified=True,reset_anchor=reset_anchor)
                prior=root; retired=None
            if prior:
                index=len(batch.state['witnesses']); root=self.root/f'witness-{index+1}'
                batch.append('witness',root=str(root))
                batch.suspend()
                try: code=self.execute('witness',controller_command(plan,root,index,anchor,prior,witness=True),480,env)
                finally: batch.resume()
                outcome=selected_attempt.classify(root,code,True); save(self.root/'witness.disposition.json',outcome)
                if outcome['classification']!='witness': raise ValueError('final witness failed')
                batch.append('witness_clean',verified=True)
        except BaseException as exc:
            if not batch.state['closed']: batch.append('fail',reason=type(exc).__name__)
            save(self.root/'QUARANTINE.json',{'reason':type(exc).__name__,'resume_allowed':False,'cause':exception_record(exc)})
            raise
        finally:
            try:
                save(self.root/'CLOSING',{})
                remaining=7200-elapsed(anchor,clock_module.sample())
                if remaining<=0: raise ValueError('campaign deadline; no new stop dispatch')
                code=self.execute('closeout',adapter+['stop'],remaining,env)
                if code!=0:
                    raise ValueError('independent shutdown unverified; quarantine')
                evidence=shutdown_evidence(self.root,require_v2=plan.get('version') in ('p5-execution-plan-v4','p5-execution-plan-v5','p5-execution-plan-v6','p5-execution-plan-v7'),require_v3=plan.get('version')=='p5-execution-plan-v5',require_prospective=plan.get('version')=='p5-execution-plan-v7')
                from campaign_audit import failed_closeout
                if not batch.state['closed'] or failed_closeout(batch.state):
                    extra={}
                    if plan.get('version') in ('p5-execution-plan-v6','p5-execution-plan-v7'):
                        receipt=decode((self.root/'shutdown-prospective.json').read_bytes())
                        extra={'audit_status':receipt['audit_status'],'power_anchor':receipt['power_anchor']}
                    batch.append('shutdown',independent_verified=True,evidence=evidence,**extra)
                watch.terminate(); watch.wait(timeout=10)
            except BaseException as exc:
                if not batch.state['closed']:
                    batch.append('fail',reason='closeout failed: '+type(exc).__name__)
                if not (self.root/'QUARANTINE.json').exists():
                    save(self.root/'QUARANTINE.json',{'reason':type(exc).__name__,'resume_allowed':False,'cause':exception_record(exc)})
                # Keep the independent watchdog and the original stop lock/intent.
                # A possible stop dispatch must never be blindly repeated.
                raise


def main(ledger_type=Ledger):
    p=argparse.ArgumentParser(); p.add_argument('plan',type=pathlib.Path); p.add_argument('batch',type=pathlib.Path); p.add_argument('campaign',type=pathlib.Path)
    a=p.parse_args(); plan=decode(a.plan.read_bytes()); verify_inputs(plan)
    if pathlib.Path(plan['batch_root']).resolve()!=a.batch.resolve(): raise ValueError('wrong batch ledger')
    a.campaign.mkdir(mode=0o700)
    # Match other accepted supervisors' host-wide exclusive lease names.
    locks=[]
    try:
        for name in ('operation.lock','p4-live.lock'):
            path=pathlib.Path.home()/'.local/state/reliops/azure'/name
            fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600); locks.append(fd)
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ledger=ledger_type(a.batch,plan['candidate'],plan['owner'],audit=plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'))
        def interrupted(*_):
            signal.signal(signal.SIGTERM,signal.SIG_IGN); signal.signal(signal.SIGINT,signal.SIG_IGN)
            raise InterruptedError('owner/watchdog interruption')
        signal.signal(signal.SIGTERM,interrupted); signal.signal(signal.SIGINT,interrupted)
        try:
            try:
                Supervisor(plan,a.plan,a.campaign,leases=locks).run(ledger)
            finally:
                if 'm1' in plan and (a.campaign/'power-proof/power.json').exists():
                    # Preserve the original failed attempt while settling its own
                    # verified power interval and completing the dated audit.
                    from task_budget import settle, state
                    current,_=state(plan)
                    if str(a.campaign) not in current['settlements']:
                        settle(plan,a.plan,a.campaign,a.campaign,'normal')
                    from audit_finalize import run as finalize_audit
                    finalize_audit(plan,a.campaign,ledger)
            if 'm1' not in plan and plan.get('version') in ('p5-execution-plan-v6','p5-execution-plan-v7'):
                from audit_finalize import run as finalize_audit
                finalize_audit(plan,a.campaign,ledger)
        finally: ledger.close()
    finally:
        for fd in locks: os.close(fd)

if __name__=='__main__': main()
