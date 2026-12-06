#!/usr/bin/env python3
"""P5 v4/v5 owned shutdown adapter. Live main requires separate authorization.

Uses the original campaign clock, lease inheritance and stop lock. Records one
uncertain stop intent durably. A failed request never licenses redispatch.
"""
import fcntl
import importlib.util
import json
import os
import pathlib
import time
import readiness_policy as policy
from collect_readiness import Collector, save
from trusted_env import check_running


def clock(root):
    spec=importlib.util.spec_from_file_location('p5_stop_clock',policy.ROOT/'scripts/p4/elapsed.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    anchor=json.loads((root/'clock-anchor.json').read_text())
    return anchor['wall']+m.elapsed(anchor,m.sample())


def durable_text(path,text):
    with path.open('x') as stream:
        stream.write(text);stream.flush();os.fsync(stream.fileno())
    fd=os.open(path.parent,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


# V5 assigns the existing 600-second shutdown allowance, never new grace.
OWNERSHIP_SECONDS=170
READBACK_SECONDS=90  # three independent commands at the Collector's 30s cap
TERMINAL_SECONDS=170
STOP_SECONDS=30

def budget_deadline(root,hard_deadline):
    path=root/'stop-budget-v3.json'
    h=policy.sha((root/'clock-anchor.json').read_bytes())
    if not path.exists():
        now=clock(root)
        save(path,{'version':'p5-stop-budget-v3','started_clock':now,
                   'deadline_clock':min(hard_deadline,now+600),'clock_anchor_sha256':h})
    b=json.loads(path.read_text())
    policy.need(b['version']=='p5-stop-budget-v3' and b['clock_anchor_sha256']==h and
                b['deadline_clock']==min(hard_deadline,b['started_clock']+600) and
                b['started_clock']<=clock(root)<b['deadline_clock'],'shutdown budget expired/changed')
    return b['deadline_clock']


def run(plan,root):
    check_running(plan)
    policy.need(plan.get('version') in ('p5-execution-plan-v4','p5-execution-plan-v5') and plan.get('owner_approved') is True,'P5 stop authority missing')
    anchor=json.loads((root/'clock-anchor.json').read_text());deadline=anchor['wall']+7200
    v3=plan['version']=='p5-execution-plan-v5'
    fd=os.open(root/'stop.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        policy.need(clock(root)<deadline,'original shutdown deadline')
        policy.need(not (root/'CONCURRENCY_BLOCKED').exists(),'competing owner blocks shutdown')
        if (root/'STOPPED').exists():
            from supervisor import shutdown_evidence
            shutdown_evidence(root,require_v2=True,require_v3=v3);return
        if v3:deadline=budget_deadline(root,deadline)
        if not (root/'CLOSING').exists():durable_text(root/'CLOSING',policy.iso(time.time())+'\n')
        import tempfile
        attempt=pathlib.Path(tempfile.mkdtemp(prefix='stop-',dir=root))
        c=Collector(plan,attempt)
        c.deadline=time.monotonic()+min(OWNERSHIP_SECONDS,deadline-clock(root))
        sub=plan['subscription_id'];main,node=policy.GROUPS
        account=c.read('account',['az','account','show']);user=c.read('user',['az','ad','signed-in-user','show'])
        policy.need(account['id']==sub and account['tenantId']==plan['tenant_id'] and policy.sha(user['id'].encode())==plan['user_object_id_sha256'],'shutdown account/owner mismatch')
        for group,label in zip(policy.GROUPS,('resources','node-resources')):
            rows=c.read(label,['az','resource','list','--subscription',sub,'-g',group])
            policy.need(policy.resource_projection(rows)==plan['resource_inventory'][label],'shutdown resource inventory changed')
        for group,label in zip(policy.GROUPS,('locks','node-locks')):
            policy.need(c.read(label,['az','lock','list','--subscription',sub,'-g',group])==[],'shutdown ownership lock')
        c.activity('activity',main,anchor['wall']);c.activity('node-activity',node,anchor['wall'])
        before=c.read('aks-before',['az','aks','show','--subscription',sub,'-g',main,'-n',policy.CLUSTER])
        policy.need(before['id'].lower()==policy.activity_module().target(plan) and before['nodeResourceGroup']==node and
                    before['powerState']['code'] in ('Running','Stopped') and before['provisioningState']=='Succeeded','shutdown target/state ambiguous')
        read=lambda name:json.loads((attempt/(name+'.json')).read_text())
        now=time.time();save(attempt/'evaluation-time.json',{'epoch':now,'version':'p5-evaluation-time-v1'})
        result=policy.activity_module().require_activity(plan,read,now,anchor['wall'],policy,phase='shutdown')
        save(attempt/'ownership.json',result)
        # All remaining subprocesses share the original clock deadline.
        def request(label,args,until=None):
            end=deadline if until is None else min(deadline,until)
            c.deadline=time.monotonic()+max(0,end-clock(root));return c.read(label,args)
        # Reserve one polling read plus all independent evidence before a new
        # stop intent. Uncertain intent remains durable and is never redispatched.
        poll_end=deadline-READBACK_SECONDS-TERMINAL_SECONDS if v3 else deadline
        if v3:policy.need(clock(root)+STOP_SECONDS+30<poll_end,'insufficient shutdown evidence reserve')
        if not (root/'STOP_REQUESTED').exists():
            policy.need(clock(root)<deadline,'deadline before stop intent')
            durable_text(root/'STOP_REQUESTED',policy.iso(time.time())+'\n')
            c.deadline=time.monotonic()+min(STOP_SECONDS if v3 else 90,max(0,poll_end-clock(root)))
            _,code=c.request('stop',['az','aks','stop','--subscription',sub,'-g',main,'-n',policy.CLUSTER,'--no-wait'],optional=True)
            save(attempt/'stop-result.json',{'exit_code':code,'accepted_effect_unknown':True,'redispatch_allowed':False})
        for index in range(80):
            current=request('aks-'+str(index+1),['az','aks','show','--subscription',sub,'-g',main,'-n',policy.CLUSTER],until=poll_end)
            if current.get('powerState',{}).get('code')=='Stopped' and current.get('provisioningState')=='Succeeded':break
            policy.need(clock(root)+15<poll_end,'shutdown polling/evidence deadline');time.sleep(15)
        else:raise ValueError('shutdown polling exhausted')
        readback_end=deadline-TERMINAL_SECONDS if v3 else deadline
        aks=request('independent-aks',['az','aks','show','--subscription',sub,'-g',main,'-n',policy.CLUSTER],until=readback_end)
        vmss=request('independent-vmss',['az','vmss','list','--subscription',sub,'-g',node],until=readback_end)
        expected={r['id'].lower() for r in plan['resource_inventory']['node-resources'] if r['type'].lower()==policy.activity_module().VMSS}
        policy.need(aks['id'].lower()==policy.activity_module().target(plan) and aks['powerState']['code']=='Stopped' and aks['provisioningState']=='Succeeded' and
                    len(vmss)==1 and vmss[0]['id'].lower() in expected and vmss[0]['sku']['capacity']==0,'independent shutdown failed')
        retained=request('retained-resources',['az','resource','list','--subscription',sub,'-g',node],until=readback_end)
        policy.need(policy.resource_projection(retained)==plan['resource_inventory']['node-resources'],'retained resource inventory differs')
        policy.need(clock(root)<deadline,'shutdown completion outside deadline')
        # One bounded post-stop activity collection. Delayed/missing terminal
        # publication blocks a successor campaign, never triggers a retry loop.
        c.deadline=time.monotonic()+min(TERMINAL_SECONDS,max(0,deadline-clock(root)))
        c.activity('terminal-activity',main,anchor['wall'])
        policy.need(clock(root)<deadline,'terminal activity collection exceeded original deadline')
        files={str(p.relative_to(root)):policy.sha(p.read_bytes()) for p in sorted(attempt.rglob('*')) if p.is_file()}
        if v3:files['stop-budget-v3.json']=policy.sha((root/'stop-budget-v3.json').read_bytes())
        save(root/('shutdown-v3.json' if v3 else 'shutdown-v2.json'),{'version':'p5-shutdown-v3' if v3 else 'p5-shutdown-v2','completed_local':time.time(),
             **({'completed_clock':clock(root)} if v3 else {}),
             'cluster_id':aks['id'],'vmss_id':vmss[0]['id'],'files':files,'clock_anchor_sha256':policy.sha((root/'clock-anchor.json').read_bytes())})
        durable_text(root/'STOPPED',policy.iso(time.time())+'\n')
    finally:os.close(fd)


if __name__=='__main__':
    run(json.loads(pathlib.Path(os.environ['P5_PLAN']).read_text()),pathlib.Path(os.environ['P5_CAMPAIGN_ROOT']))
