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
from reliops.environment.shared_a_campaign import initial, advance, elapsed, SETUP_RESERVATION

ROOT=pathlib.Path(__file__).resolve().parents[2]

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    result=importlib.util.module_from_spec(spec); spec.loader.exec_module(result); return result

clock_module=module('p5_clock',ROOT/'scripts/p4/elapsed.py')
attempt=module('shared_a_attempt',ROOT/'scripts/shared_a/attempt.py')
trusted_env=module('p5_trusted_env',ROOT/'scripts/p5/trusted_env.py')
readiness_policy=module('p5_readiness_policy',ROOT/'scripts/p5/readiness_policy.py')
# Trusted script imports, never staged into an evaluated role.
if str(ROOT/'scripts/p5') not in sys.path: sys.path.insert(0,str(ROOT/'scripts/p5'))
shared_audit=module('shared_a_audit',ROOT/'scripts/shared_a/campaign_audit.py')
initial,advance=shared_audit.initial,shared_audit.advance


def save(path,value):
    with pathlib.Path(path).open('xb') as f:
        f.write(encode(value)); f.flush(); os.fsync(f.fileno())
    fd=os.open(pathlib.Path(path).parent,os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


class Ledger:
    initial=staticmethod(initial)
    advance=staticmethod(advance)
    def __init__(self,root,candidate,owner,audit=None):
        self.root=pathlib.Path(root); self.root.mkdir(mode=0o700,exist_ok=True)
        self.fd=os.open(self.root/'lease',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try: fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BaseException: os.close(self.fd); raise
        try:
            stored=sorted(self.root.glob('event-*.json'))
            if audit is None and stored:audit=decode(stored[0].read_bytes())['state'].get('audit_version')in ('p5-audit-finalization-v1','m1-m2-audit-finalization-v2','m2-doc-completion-audit-v1')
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


def model_ledger(plan):
    if "m2" in plan:
        from reliops.agent.m2_accounting import M2Ledger
        return M2Ledger
    if 'p7' in plan:
        from reliops.agent.p7_accounting import P7Ledger
        return P7Ledger
    from reliops.agent.shared_a_accounting import SharedLedger
    return SharedLedger


def lifecycle_context(plan, campaign=None):
    from m2_recovery_contract import enabled,lifecycle
    if not enabled(plan):return False
    campaign=campaign or os.environ.get('P5_CAMPAIGN_ROOT')
    if not campaign:raise ValueError('typed recovery campaign required')
    return lifecycle(plan,campaign)


def verify_inputs(plan, campaign=None):
    from plan_shared_a import validate
    validate(plan)
    from reliops.gateway.kube import P5_WORKLOAD_RAW_LIMIT
    if plan.get('workload_transport')!={'version':'p5-workload-transport-v2','inventory_raw_bytes':P5_WORKLOAD_RAW_LIMIT,'other_raw_bytes':262144}:
        raise ValueError('shared common workload transport changed')
    if not all(plan.get(k) for k in ('subscription_id','tenant_id','user_object_id_sha256')):
        raise ValueError('nonsecret target/owner identity unresolved')
    from handoff_wait import verify_budget
    verify_budget(plan)
    from task_budget import contract
    contract(plan)
    from startup_inputs import validate as startup_validate
    startup_validate(plan)
    from publication_policy import contract as publication_contract
    publication_contract(plan)
    verify_closure(plan)
    if not lifecycle_context(plan,campaign):verify_model_ready(plan)
    readiness_policy.forecast(plan,now=clock_module.sample()['wall'])


def verify_model_ready(plan):
    from reliops.agent.shared_a_accounting import SharedLedger
    path=pathlib.Path(plan['shared_a']['task_ledger'])
    if not path.is_file():raise ValueError('native provider readiness required before startup')
    ledger=model_ledger(plan)(path)
    try:
        policy=ledger.policy()
        if (policy['approval']['candidate']!=plan['candidate'] or
            policy['approval']['price_sha256']!=plan['shared_a']['price_sha256'] or ledger.pending() or
            not any(e['event']=='direct_readiness' and e['candidate']==plan['candidate'] and e.get('passed') is True and
                    (not ('p7' in plan or 'm2' in plan) or e['campaign']==ledger.active_campaign()) for e in ledger.events)):
            raise ValueError('native provider readiness required before startup')
        ledger.unfinished()
    finally:ledger.close()


def verify_runtime_symlinks(plan):
    """Bind directory aliases too: file manifests alone do not pin import roots."""
    if plan['shared_a']['policy']['version'] not in ('shared-a-budget-v2','p7-budget-v1','m2-budget-v1'):return
    ref=plan['shared_a']['runtime_symlinks'];path=pathlib.Path(ref['path'])
    raw=path.read_bytes()
    if digest(raw)!=ref['sha256'] or plan['closure'].get(str(path),{}).get('sha256')!=ref['sha256']:
        raise ValueError('runtime symlink inventory binding')
    records=decode(raw)
    roots=[pathlib.Path(plan['python']).parent.parent]
    roots += [pathlib.Path(plan[k]) for k in ('client_runtime','gateway_runtime')]
    roots += [pathlib.Path(plan['shared_a'][k]) for k in ('actor_runtime','provider_runtime')]
    actual={str(p.absolute()):{'target':os.readlink(p),'mode':p.lstat().st_mode&0o777}
            for root in roots for p in root.rglob('*') if p.is_symlink()}
    if actual!=records:raise ValueError('runtime symlinks changed')


def verify_closure(plan):
    trusted_env.check_running(plan)
    verify_runtime_symlinks(plan)
    context_path=pathlib.Path(plan['azure_context_file'])
    if decode(context_path.read_bytes())!=plan['azure_context']:
        raise ValueError('frozen Azure context selection differs')
    required=[context_path,pathlib.Path(plan['azure_context']['home'])/'.local/state/reliops/azure/config.sh',ROOT/'scripts/p5/supervisor.py',ROOT/'scripts/p5/controller_v2.py',ROOT/'scripts/p5/watchdog.py',ROOT/'scripts/p5/management.sh',
              pathlib.Path(plan['selector_scenario']),pathlib.Path(plan['numeric_scenario']),
              pathlib.Path(plan['python']),pathlib.Path(plan['helm'])]
    required += [p for directory in ('src/reliops','scripts/p3','scripts/p4','scripts/p5','scripts/p6','scripts/shared_a',*(['scripts/p7'] if 'p7' in plan else ['scripts/m2','scripts/m12'] if 'm2' in plan else []),'configs/p3','configs/p4','configs/p5','infra/socialnetwork')
                 for p in (ROOT/directory).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    for key in ('client_runtime','gateway_runtime','chart'):
        required += [p for p in pathlib.Path(plan[key]).rglob('*') if p.is_file() and not p.is_symlink()]
    for key in ('actor_runtime','provider_runtime'):
        required += [p for p in pathlib.Path(plan['shared_a'][key]).rglob('*') if p.is_file() and not p.is_symlink()]
    required += [pathlib.Path(plan['shared_a']['price_inventory'])]
    # Trusted controller/relay imports this separate installed closure under -I.
    site=pathlib.Path(plan['python']).parent.parent/'lib/python3.12/site-packages'
    required += [p for p in site.rglob('*') if p.is_file() and not p.is_symlink()]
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
    p7='p7' in plan; m2='m2' in plan
    if m2:
        from reliops.agent.m2_protocol import ORDER
    elif p7:
        from reliops.agent.p7_policy import ORDER
    args=[plan['python'],'-B',str(ROOT/('scripts/m2/controller.py' if m2 else 'scripts/p7/controller.py' if p7 else 'scripts/shared_a/controller.py')),'--output',str(root),
          '--scenario',plan['selector_scenario'] if witness or (ORDER[index][0]=='selector' if p7 or m2 else index==0) else plan['numeric_scenario'],
          '--kubeconfig',plan['kubeconfig'],'--helm',plan['helm'],'--chart',plan['chart'],
          '--client-runtime',plan['client_runtime'],'--gateway-runtime',plan['gateway_runtime'],
          '--namespace',namespace,'--owner',plan['owner'],'--session',plan['session'],
          '--candidate',plan['candidate'],'--admission-deadline',str(anchor['wall']+5400),
          '--campaign-deadline',str(anchor['wall']+7200),'--batch',plan['batch_root']]
    c=plan['shared_a']
    for key in ('actor_runtime','provider_runtime','credential','task_ledger','readiness','price_inventory'):
        args+=['--'+key.replace('_','-'),c[key]]
    args+=['--attempt',str(index+1),'--price-hash',c['price_sha256']]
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


def retire_model(plan, reason):
    """Idempotent failure retirement; preserve pending dispatches and holds."""
    from reliops.agent.shared_a_accounting import SharedLedger
    if lifecycle_context(plan):return
    path=pathlib.Path(plan['shared_a']['task_ledger'])
    if not path.is_file():return
    ledger=model_ledger(plan)(path)
    try:
        if not any(e['event'] in ('shared_stop','shared_complete') for e in ledger.events):
            ledger.append('shared_stop',reason=reason)
    finally:ledger.close()


class Supervisor:
    def __init__(self,plan,path,root,*,leases=()):
        self.plan=plan; self.path=path; self.root=root; self.child=None
        self.leases=tuple(leases)
    def retire_model(self, reason):
        """Engineering/safety failure ends this task, without refunding calls."""
        if not lifecycle_context(self.plan,self.root):retire_model(self.plan,reason)

    def execute(self,label,args,seconds,env):
        save(self.root/(label+'.command.json'),args)
        with (self.root/(label+'.stdout')).open('xb') as out,(self.root/(label+'.stderr')).open('xb') as err:
            self.child=subprocess.Popen(args,stdout=out,stderr=err,env=env,close_fds=True,
                pass_fds=self.leases if 'attribution_containment' in self.plan and (label=='closeout' or ('m2_recovery' in self.plan and label=='startup')) else (),start_new_session=True)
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
        plan=self.plan; verify_inputs(plan,self.root)
        from reliops.agent.shared_a_calendar import plan_remaining
        plan_remaining(plan,'campaign')
        if plan.get('version') in ('p5-execution-plan-v6','p5-execution-plan-v7'):
            from m12_audit import completion, COMPLETION
            allowed = (COMPLETION,) if completion(plan) else ('p5-audit-finalization-v1','m1-m2-audit-finalization-v2')
            if batch.state.get('audit_version') not in allowed:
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
            self.retire_model('management Gate A failure')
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
            prior=None
            retired=batch.state['witnesses'][-1]['root'] if batch.state['witnesses'] else plan['shared_a']['retired_witness']
            for index in range(len(batch.state['attempts']),0 if lifecycle_context(plan,self.root) else 12 if 'm2' in plan else 4 if 'p7' in plan else 2):
                age=elapsed(anchor,clock_module.sample())
                if age>=5400 or 7200-age<SETUP_RESERVATION: break
                root=self.root/f'incident-{index+1}'
                if 'p7' in plan or 'm2' in plan:
                    if 'm2' in plan: from reliops.agent.m2_protocol import ORDER
                    else: from reliops.agent.p7_policy import ORDER
                    batch.append('attempt',mechanism=ORDER[index][0],condition=ORDER[index][1],root=str(root))
                else:batch.append('attempt',mechanism='selector' if index==0 else 'numeric',root=str(root))
                from reliops.agent.shared_a_accounting import SharedLedger
                cost=model_ledger(plan)(plan['shared_a']['task_ledger'])
                try:cost.admit_attempt(index+1,plan['candidate'],plan['namespaces'][index],**({'root':root} if 'm2' in plan else {}))
                finally:cost.close()
                batch.suspend()
                try: code=self.execute(f'incident-{index+1}',controller_command(plan,root,index,anchor,prior,retired),7200-age-600,env)
                finally: batch.resume()
                classifier=module('m2_attempt',ROOT/'scripts/m2/attempt.py') if 'm2' in plan else module('p7_attempt',ROOT/'scripts/p7/attempt.py') if 'p7' in plan else attempt
                outcome=(classifier.classify_for_plan(plan,root,code) if 'm2' in plan else classifier.classify(root,code)); save(self.root/f'incident-{index+1}.disposition.json',outcome)
                if outcome['classification']!='valid':
                    batch.append('result',disposition='terminal'); raise ValueError('failed admission closes batch')
                proof=decode((root/'reset-local.json').read_bytes())
                reset_anchor={'boot_id':proof['clock_boot_id'],'monotonic':proof['reset_started_monotonic'],
                              'boottime':proof['reset_started_boottime'],'wall':clock_module.sample()['wall']}
                batch.append('result',disposition='valid',outcome=outcome,export_verified=True,audit_verified=True,reset_anchor=reset_anchor)
                cost=model_ledger(plan)(plan['shared_a']['task_ledger'])
                try:cost.append('shared_local_cleanup',attempt=index+1,evidence=digest((root/'reset-local.json').read_bytes()))
                finally:cost.close()
                prior=root; retired=None
            if prior:
                index=len(batch.state['witnesses']); root=self.root/f'witness-{index+1}'
                batch.append('witness',root=str(root))
                if 'p7' in plan:
                    from p7_operations import witness_intent
                    witness_intent(plan,self.root,root)
                batch.suspend()
                try: code=self.execute('witness',controller_command(plan,root,index,anchor,prior,witness=True),480,env)
                finally: batch.resume()
                classifier=module('m2_witness',ROOT/'scripts/m2/attempt.py') if 'm2' in plan else module('p7_witness',ROOT/'scripts/p7/attempt.py') if 'p7' in plan else attempt
                outcome=(classifier.classify_for_plan(plan,root,code,True) if 'm2' in plan else classifier.classify(root,code,True)); save(self.root/'witness.disposition.json',outcome)
                if outcome['classification']!='witness': raise ValueError('final witness failed')
                batch.append('witness_clean',verified=True)

        except BaseException as exc:
            self.retire_model('campaign failure: '+type(exc).__name__)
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
                self.retire_model('closeout failure: '+type(exc).__name__)
                if not batch.state['closed']:
                    batch.append('fail',reason='closeout failed: '+type(exc).__name__)
                if not (self.root/'QUARANTINE.json').exists():
                    save(self.root/'QUARANTINE.json',{'reason':type(exc).__name__,'resume_allowed':False,'cause':exception_record(exc)})
                # Keep the independent watchdog and the original stop lock/intent.
                # A possible stop dispatch must never be blindly repeated.
                raise


def main():
    p=argparse.ArgumentParser(); p.add_argument('plan',type=pathlib.Path); p.add_argument('batch',type=pathlib.Path); p.add_argument('campaign',type=pathlib.Path)
    a=p.parse_args(); plan=decode(a.plan.read_bytes()); verify_inputs(plan,a.campaign)
    from m2_recovery_contract import enabled,route
    expected_batch=route(plan,a.campaign)[1] if enabled(plan) else plan['batch_root']
    if pathlib.Path(expected_batch).resolve()!=a.batch.resolve(): raise ValueError('wrong batch ledger')
    a.campaign.mkdir(mode=0o700)
    # Match other accepted supervisors' host-wide exclusive lease names.
    locks=[]
    try:
        for name in ('operation.lock','p4-live.lock'):
            path=pathlib.Path.home()/'.local/state/reliops/azure'/name
            fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600); locks.append(fd)
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ledger_type=module('m2_ledger',ROOT/'scripts/m2/supervisor.py').Ledger if 'm2' in plan else module('p7_ledger',ROOT/'scripts/p7/supervisor.py').Ledger if 'p7' in plan else Ledger
        ledger=ledger_type(a.batch,plan['candidate'],plan['owner'],audit=plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'))
        def interrupted(*_):
            signal.signal(signal.SIGTERM,signal.SIG_IGN); signal.signal(signal.SIGINT,signal.SIG_IGN)
            raise InterruptedError('owner/watchdog interruption')
        signal.signal(signal.SIGTERM,interrupted); signal.signal(signal.SIGINT,interrupted)
        try:
            if 'm2' in plan:
                try:
                    Supervisor(plan,a.plan,a.campaign,leases=locks).run(ledger)
                finally:
                    if (a.campaign/'power-proof/power.json').exists():
                        from task_budget import settle
                        from audit_finalize import run as finalize_audit
                        settle(plan,a.plan,a.campaign,a.campaign,'normal')
                        finalize_audit(plan,a.campaign,ledger)
                    elif 'attribution_containment' in plan:
                        from attribution_containment import settle_containment
                        settle_containment(plan,a.plan,a.campaign)
                if ledger.state['closed']: raise ValueError('failed M2 research batch remains closed')
                from m2_operations import close_campaign
                close_campaign(plan,a.plan,a.campaign)
                return
            Supervisor(plan,a.plan,a.campaign,leases=locks).run(ledger)
            if plan.get('version') in ('p5-execution-plan-v6','p5-execution-plan-v7'):
                if 'p7' in plan:
                    from task_budget import settle
                    settle(plan,a.plan,a.campaign,a.campaign,'normal')
                from audit_finalize import run as finalize_audit
                finalize_audit(plan,a.campaign,ledger)
                if ledger.state['closed']:retire_model(plan,'terminal audit failure')
                elif 'p7' in plan:
                    from p7_operations import close_campaign
                    close_campaign(plan,a.plan,a.campaign)
        except BaseException:
            retire_model(plan,'terminal supervisor failure')
            raise
        finally: ledger.close()
    finally:
        for fd in locks: os.close(fd)

if __name__=='__main__': main()
