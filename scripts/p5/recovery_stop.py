#!/usr/bin/env python3
"""Explicitly authorized stop-only containment, separate from P5 admission.

Native target/owner checks do not depend on experiment decoding or audit parsing.
A persisted 30-minute clock and stop intent survive parent loss. Never starts,
deletes, retrieves credentials, or certifies an experiment.
"""
import argparse
import fcntl
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
import readiness_policy as p
from trusted_env import build

_spec=importlib.util.spec_from_file_location('recovery_clock',pathlib.Path(__file__).parents[1]/'p4/elapsed.py')
clock=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(clock)


def campaign_paths(plan):
    from m2_recovery_contract import enabled,all_campaigns
    return all_campaigns(plan) if enabled(plan) else plan['campaign_paths']


def save(path,value):
    with path.open('x') as f:
        json.dump(value,f,sort_keys=True,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
    fd=os.open(path.parent,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def load(path):return json.loads(path.read_bytes())


def target(plan):
    return '/subscriptions/'+plan['subscription_id']+'/resourceGroups/'+p.GROUPS[0]+'/providers/Microsoft.ContainerService/managedClusters/'+p.CLUSTER


def check_aks(plan,value):
    p.need(value['id'].lower()==target(plan).lower() and value['name']==p.CLUSTER and
           value['nodeResourceGroup'].lower()==p.GROUPS[1] and value['location']=='withheld-location.invalid', 'recovery wrong AKS target')
    expected=next(x for x in plan['resource_inventory']['resources'] if x['id'].lower()==target(plan).lower())
    p.need(value.get('tags')==expected['tags'],'recovery AKS ownership tags differ')
    return value['powerState']['code'],value['provisioningState']


def check_inventory(plan,label,rows):
    p.need(isinstance(rows,list),'recovery inventory shape')
    actual={r['id'].lower():r for r in rows};expected={r['id'].lower():r for r in plan['resource_inventory'][label]}
    p.need(len(actual)==len(rows) and actual.keys()==expected.keys(),'recovery foreign/missing resource')
    for key,row in actual.items():
        e=expected[key]
        p.need(row['type'].lower()==e['type'].lower() and row['location']==e['location'] and row.get('tags')==e['tags'],'recovery resource ownership differs')


def check_vmss(plan,rows,zero=False):
    expected=[x for x in plan['resource_inventory']['node-resources'] if x['type'].lower()=='microsoft.compute/virtualmachinescalesets']
    p.need(len(rows)==len(expected)==1 and rows[0]['id'].lower()==expected[0]['id'].lower(),'recovery wrong VMSS')
    p.need(rows[0]['sku']['name']==expected[0]['sku']['name'] and rows[0]['sku']['capacity'] in (0,2),'recovery VMSS model/capacity')
    if zero:p.need(rows[0]['sku']['capacity']==0,'recovery VMSS not zero')


def verify_power(plan,root):
    """Read-only target, command, deadline and retained-state recomputation."""
    receipt=load(root/'power-proof.json')
    resumed = receipt['version']=='p5-recovery-power-v2'
    if resumed:
        from attribution_containment import contract,location
        contract(plan)
        authority=load(root/'authority.json');binding=load(root/'binding.json')
        guard=authority.get('shared_stop_guard')
        p.need(guard in campaign_paths(plan) and location(guard)==root
               and authority.get('prospective_policy')==plan['attribution_containment']
               and binding['authority_sha256']==p.sha((root/'authority.json').read_bytes()),
               'versioned recovery proof requires exact prospective shared guard')
        p.need(set(receipt['observations'])=={'independent-aks','independent-vmss','retained-resources'},
               'recovery observation selection differs')
    p.need(receipt['version'] in ('p5-recovery-power-v1','p5-recovery-power-v2') and receipt['target'].lower()==target(plan).lower() and
           receipt['owner']==plan['owner'] and receipt['experimental_admission'] is False,'recovery power binding')
    for name,h in receipt['files'].items():
        path=root/name
        p.need(not pathlib.Path(name).is_absolute() and '..' not in pathlib.Path(name).parts and
               not path.is_symlink() and p.sha(path.read_bytes())==h,'recovery evidence changed')
    p.need(0<=clock.elapsed(load(root/'clock.json'),receipt['completed'])<1800,'recovery power deadline')
    if 'shared_a' in plan or 'm12' in plan:
        from reliops.agent.shared_a_calendar import plan_remaining
        ref=load(root/'shared-campaign.json');campaign=pathlib.Path(ref['campaign'])
        raw=(campaign/'clock-anchor.json').read_bytes()
        p.need(str(campaign) in campaign_paths(plan) and p.sha(raw)==ref['anchor_sha256'] and
               0<=clock.elapsed(json.loads(raw),receipt['completed'])<9000,
               'shared fallback original campaign deadline')
        plan_remaining(plan,'fallback',now=receipt['completed']['wall'])
    def one(label,args):
        paths=sorted(root.glob('*-'+label+'.json'))
        if resumed:
            p.need(paths and receipt['observations'][label]==paths[-1].name,
                   'recovery observation is not latest retained read')
            paths=[paths[-1]]
        p.need(len(paths)==1,'missing/nonunique recovery observation')
        p.need(str(paths[0].relative_to(root)) in receipt['files'],'unbound recovery observation')
        prefix=root/'commands'/paths[0].stem
        for suffix in ('.command.json','.result.json','.stdout'):
            p.need(str(prefix.with_suffix(suffix).relative_to(root)) in receipt['files'],'unbound recovery command/result')
        result=load(prefix.with_suffix('.result.json'))
        p.need(load(prefix.with_suffix('.command.json'))==args and result['exit']==0 and
               0<=clock.elapsed(result['finished'],receipt['completed'])<1800,'recovery observation command/clock')
        value=load(paths[0]);p.need(value==load(prefix.with_suffix('.stdout')),'decoded observation differs from command output')
        return value
    sub=plan['subscription_id']
    p.need(check_aks(plan,one('independent-aks',['az','aks','show','--subscription',sub,'-g',p.GROUPS[0],'-n',p.CLUSTER]))==('Stopped','Succeeded'),'recovery AKS proof')
    check_vmss(plan,one('independent-vmss',['az','vmss','list','--subscription',sub,'-g',p.GROUPS[1]]),True)
    check_inventory(plan,'node-resources',one('retained-resources',['az','resource','list','--subscription',sub,'-g',p.GROUPS[1]]))
    calls=[load(f) for f in (root/'commands').glob('*.command.json')]
    stops=[a for a in calls if a[:3]==['az','aks','stop']]
    p.need(len(stops)<=1 and (not stops or stops[0]==['az','aks','stop','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER,'--no-wait']),'recovery stop dispatch scope/count')
    p.need(not stops or (root/'stop-intent.json').is_file(),'recovery stop intent absent')
    if (root/'stop-intent.json').exists():
        intent=load(root/'stop-intent.json')
        p.need(intent['target'].lower()==target(plan).lower() and intent['owner']==plan['owner'] and
               intent['maximum_dispatches']==1 and intent['authority_sha256']==load(root/'binding.json')['authority_sha256'],
               'recovery stop intent binding')
    return receipt


class Recovery:
    def __init__(self,plan,plan_path,authority_path,root,*,sample=clock.sample,sleep=time.sleep):
        self.plan=plan;self.root=root;self.sample=sample;self.sleep=sleep
        self.env=build(plan,plan_path,root);self.authority=load(authority_path)
        for name in (plan['azure_context_file'],str(pathlib.Path(plan['azure_context']['home'])/'.local/state/reliops/azure/config.sh')):
            f=pathlib.Path(name);record=plan['closure'][name]
            p.need(p.sha(f.read_bytes())==record['sha256'] and f.stat().st_mode&0o777==record['mode'],'recovery operator binding changed')
        p.need(load(pathlib.Path(plan['azure_context_file']))==plan['azure_context'],'recovery context file differs')
        a=self.authority
        p.need(a.get('version')=='p5-stop-only-authority-v1' and a.get('owner_approved') is True and
               a['plan_sha256']==p.sha(plan_path.read_bytes()) and a['owner']==plan['owner'] and
               a['root']==str(root.absolute()) and a['seconds']==1800 and a['maximum_stop_dispatches']==1 and
               a['local_exclusivity_verified'] is True,'separate stop-only authority required')
        self.campaign_anchor=None
        if 'shared_a' in plan or 'm12' in plan:
            from task_budget import state
            campaign=pathlib.Path(a['campaign'])
            p.need(str(campaign) in campaign_paths(plan) and
                   any(x['campaign']==str(campaign) and x['plan_sha256']==a['plan_sha256']
                       for x in state(plan)[0]['starts']), 'shared fallback requires actual original campaign')
            raw=(campaign/'clock-anchor.json').read_bytes()
            p.need(p.sha(raw)==a['campaign_anchor_sha256'],'shared fallback original anchor binding')
            self.campaign_anchor=json.loads(raw)
        root.mkdir(mode=0o700,exist_ok=True)
        binding={'authority_sha256':p.sha(authority_path.read_bytes()),'plan_sha256':a['plan_sha256'],'target':target(plan)}
        if (root/'binding.json').exists():p.need(load(root/'binding.json')==binding,'recovery binding changed')
        else:save(root/'binding.json',binding)
        if self.campaign_anchor is not None:
            ref={'campaign':a['campaign'],'anchor_sha256':a['campaign_anchor_sha256']}
            if (root/'shared-campaign.json').exists():p.need(load(root/'shared-campaign.json')==ref,'shared fallback campaign changed')
            else:save(root/'shared-campaign.json',ref)
        self.calls=root/'commands';self.calls.mkdir(mode=0o700,exist_ok=True)
        self.anchor=load(root/'clock.json') if (root/'clock.json').exists() else None
        self.count=len(list(self.calls.glob('*.command.json')))
    def remaining(self):
        now=self.sample();left=1800-clock.elapsed(self.anchor,now)
        if 'shared_a' in self.plan or 'm12' in self.plan:
            from reliops.agent.shared_a_calendar import plan_remaining
            left=min(left,9000-clock.elapsed(self.campaign_anchor,now),
                     plan_remaining(self.plan,'fallback',now=now['wall']))
        return left
    def request(self,label,args,optional=False):
        if self.anchor is None:
            self.anchor=self.sample();save(self.root/'clock.json',self.anchor)
        p.need(self.remaining()>1 and self.count<100,'recovery deadline/call ceiling')
        self.count+=1;prefix=self.calls/f'{self.count:03d}-{label}'
        save(prefix.with_suffix('.command.json'),args);save(prefix.with_suffix('.start.json'),self.sample())
        code=124
        with prefix.with_suffix('.stdout').open('xb') as out,prefix.with_suffix('.stderr').open('xb') as err:
            try:code=subprocess.run(args,env=self.env,stdout=out,stderr=err,timeout=min(30,self.remaining())).returncode
            except subprocess.TimeoutExpired:pass
        save(prefix.with_suffix('.result.json'),{'exit':code,'finished':self.sample()})
        if code:
            if optional:return None
            raise ValueError('recovery read failed: '+label)
        raw=prefix.with_suffix('.stdout').read_bytes();p.need(len(raw)<16*1024*1024,'recovery oversized response')
        value=json.loads(raw) if raw.strip() else None
        save(self.root/f'{self.count:03d}-{label}.json',value)
        return value
    def run(self):
        plan=self.plan;sub=plan['subscription_id'];aks_args=['az','aks','show','--subscription',sub,'-g',p.GROUPS[0],'-n',p.CLUSTER]
        account=self.request('account',['az','account','show']);user=self.request('user',['az','ad','signed-in-user','show'])
        p.need(account['id']==sub and account['tenantId']==plan['tenant_id'] and p.sha(user['id'].encode())==plan['user_object_id_sha256'],'recovery foreign account/operator')
        for group,label in zip(p.GROUPS,('rg','node-rg')):
            row=self.request(label,['az','group','show','--subscription',sub,'-n',group]);expected=plan['group_inventory'][label]
            p.need(row['id'].lower()==expected['id'].lower() and row['location']==expected['location'] and row.get('tags')==expected['tags'],'recovery foreign group')
            p.need(self.request(label+'-locks',['az','lock','list','--subscription',sub,'-g',group])==[],'recovery resource lock')
        for group,label in zip(p.GROUPS,('resources','node-resources')):
            check_inventory(plan,label,self.request(label,['az','resource','list','--subscription',sub,'-g',group]))
        before=self.request('aks-before',aks_args);power,state=check_aks(plan,before)
        check_vmss(plan,self.request('vmss-before',['az','vmss','list','--subscription',sub,'-g',p.GROUPS[1]]))
        if plan.get('task_budget',{}).get('version') in ('m2-doc-task-budget-v1','m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
            from startup_stop_wait import wait_starting
            from m2_access_route import closeout_states
            before=wait_starting(before,lambda:self.request('startup-poll',aks_args),
                lambda value:check_aks(plan,value),self.remaining,self.sleep,reserve=600,
                pending_states=closeout_states(plan))
            power,state=check_aks(plan,before)
        uncertain=(self.root/'stop-intent.json').exists()
        predecessor=pathlib.Path(self.authority['predecessor'])
        if any((predecessor/n).exists() for n in ('STOP_REQUESTED','stop-intent.json')):uncertain=True
        if state=='Stopping':uncertain=True
        if power=='Running' and state=='Succeeded' and not uncertain:
            p.need(self.remaining()>120,'recovery insufficient proof reserve')
            if 'shared_stop_guard' in self.authority:
                # The selecting caller holds campaign stop.lock and both host
                # leases. Publish the common marker BEFORE the fallback intent:
                # interruption anywhere thereafter consumes the only stop.
                from attribution_containment import inherited_leases,contract,stop_lock
                inherited_leases(plan);contract(plan)
                guard=pathlib.Path(self.authority['shared_stop_guard'])
                p.need(guard==predecessor and str(guard) in campaign_paths(plan), 'recovery shared stop scope')
                stop_lock(guard,self.shared_stop_lock_fd)
                from stop_v2 import durable_text
                durable_text(guard/'STOP_REQUESTED',p.iso(self.sample()['wall'])+'\n')
            save(self.root/'stop-intent.json',{'target':target(plan),'owner':plan['owner'],'authority_sha256':load(self.root/'binding.json')['authority_sha256'],'clock':self.sample(),'maximum_dispatches':1})
            self.request('stop',['az','aks','stop','--subscription',sub,'-g',p.GROUPS[0],'-n',p.CLUSTER,'--no-wait'],optional=True)
        else:p.need((power=='Stopped' and state=='Succeeded') or uncertain,'recovery unknown transition; no mutation')
        for i in range(80):
            value=self.request('poll',aks_args);power,state=check_aks(plan,value)
            if power=='Stopped' and state=='Succeeded':break
            p.need(state in ('Stopping','Succeeded') and power in ('Running','Stopped'),'recovery conflicting transition')
            p.need(self.remaining()>105,'recovery polling/proof reserve exhausted');self.sleep(min(15,self.remaining()-90))
        else:raise ValueError('recovery polling exhausted')
        aks=self.request('independent-aks',aks_args);p.need(check_aks(plan,aks)==('Stopped','Succeeded'),'recovery independent AKS not stopped')
        vmss=self.request('independent-vmss',['az','vmss','list','--subscription',sub,'-g',p.GROUPS[1]]);check_vmss(plan,vmss,True)
        retained=self.request('retained-resources',['az','resource','list','--subscription',sub,'-g',p.GROUPS[1]]);check_inventory(plan,'node-resources',retained)
        p.need(self.remaining()>0,'recovery proof deadline')
        receipt={'version':'p5-recovery-power-v1','target':target(plan),'owner':plan['owner'],'completed':self.sample(),'power':'Stopped','provisioning':'Succeeded','vmss_capacity':0,'experimental_admission':False,'audit_complete':False,
                 'files':{str(f.relative_to(self.root)):p.sha(f.read_bytes()) for f in self.root.rglob('*') if f.is_file()}}
        if 'shared_stop_guard' in self.authority:
            receipt['version']='p5-recovery-power-v2'
            receipt['observations']={label:sorted(self.root.glob('*-'+label+'.json'))[-1].name
                                    for label in ('independent-aks','independent-vmss','retained-resources')}
        save(self.root/'power-proof.json',receipt);return receipt


def main():
    parser=argparse.ArgumentParser();parser.add_argument('plan',type=pathlib.Path);parser.add_argument('authority',type=pathlib.Path);parser.add_argument('output',type=pathlib.Path);args=parser.parse_args()
    plan=load(args.plan);locks=[]
    try:
        build(plan,args.plan,args.output)
        for name in ('operation.lock','p4-live.lock'):
            fd=os.open(pathlib.Path(plan['azure_context']['home'])/'.local/state/reliops/azure'/name,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600);locks.append(fd);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        recovery=Recovery(plan,args.plan,args.authority,args.output)
        fd=os.open(args.output/'lease',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600);locks.append(fd);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (args.output/'power-proof.json').exists():raise ValueError('completed recovery cannot resume')
        try:recovery.run()
        except BaseException as exc:
            save(args.output/f'failure-{len(list(args.output.glob("failure-*.json")))+1}.json',{'type':type(exc).__name__,'reason':str(exc),'clock':clock.sample(),'experimental_admission':False});raise
    finally:
        for fd in reversed(locks):os.close(fd)

if __name__=='__main__':main()
