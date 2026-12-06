"""P5 v6 state proof separate from audit publication. No implicit live authority."""
import fcntl
import json
import os
import pathlib
import tempfile
import time
import readiness_policy as p
import prospective as v
from collect_readiness import Collector,save
from prospective_io import checked,collect_phase,intent,read,seal
from stop_v2 import budget_deadline,clock,durable_text
from trusted_env import check_running


def verify_power_only(root):
    """Independently verify power even when later audit collection failed.

    This does not establish audit eligibility or experimental admission.
    """
    power=checked(root/'power-proof','power.json')
    b=read(root,'stop-budget-v3');anchor=read(root,'clock-anchor')
    p.need(power['clock_anchor_sha256']==p.sha((root/'clock-anchor.json').read_bytes()) and
           b['deadline_clock']==min(anchor['wall']+7200,b['started_clock']+600) and
           b['started_clock']<=power['completed_clock']<b['deadline_clock'],'power deadline')
    if 'shared_calendar' in power:
        from reliops.agent.shared_a_calendar import remaining
        remaining(power['shared_calendar'],'normal',now=power['completed_local'])
    aks=read(root/'power-proof','independent-aks');vmss=read(root/'power-proof','independent-vmss')
    p.need(aks['id'].lower()==power['cluster_id'] and aks['powerState']['code']=='Stopped' and aks['provisioningState']=='Succeeded' and
           len(vmss)==1 and vmss[0]['id'].lower()==power['vmss_id'] and vmss[0]['sku']['capacity']==0,'independent power state')
    p.need((root/'STOPPED').read_text()==p.iso(power['completed_local'])+'\n','STOPPED differs from state proof')
    return power


def verify_power(root):
    power=verify_power_only(root);r=checked(root,'shutdown-prospective.json')
    p.need(r['version']=='p5-shutdown-prospective-v1' and r['power_sha256']==p.digest(power),'power receipt binding')
    files=r['files']|{'shutdown-prospective.json':p.sha((root/'shutdown-prospective.json').read_bytes())}
    return {str((root/n).absolute()):h for n,h in files.items()}


def run(plan,root):
    check_running(plan);v.contract(plan)
    p.need(plan.get('owner_approved') is True,'separate exact owner approval required')
    fd=os.open(root/'stop.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        p.need(not (root/'CONCURRENCY_BLOCKED').exists(),'competing owner blocks stop')
        if 'attribution_containment' in plan:
            from attribution_containment import observed,location,run_locked
            if observed(plan,root):raise ValueError('stop-only containment verified; normal audit remains failed')
            if (location(root)/'transition.json').exists():
                from m2_doc_update import ActivityAttributionError
                run_locked(plan,root,ActivityAttributionError('resume recorded attribution containment'),stop_lock_fd=fd)
                raise ValueError('stop-only containment verified; normal audit remains failed')
        if (root/'STOPPED').exists():return verify_power(root)
        end=budget_deadline(root,read(root,'clock-anchor')['wall']+7200)
        if 'shared_a' in plan or 'm12' in plan:
            from reliops.agent.shared_a_calendar import plan_remaining,epoch
            plan_remaining(plan,'normal')
            end=min(end,epoch(plan.get('m12',plan.get('shared_a',{}))['calendar']['normal_before']))
        if not (root/'CLOSING').exists():durable_text(root/'CLOSING',p.iso(time.time())+'\n')
        if plan.get('task_budget',{}).get('version') in ('m2-doc-task-budget-v1','m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
            # Interruption may arrive after the accepted start but before its
            # terminal state. Wait only within the original stop clock, keeping
            # the ownership, dispatch and independent proof reserves intact.
            from startup_stop_wait import wait_starting
            from m2_access_route import closeout_states
            from recovery_stop import check_aks
            waiting=pathlib.Path(tempfile.mkdtemp(prefix='startup-stop-wait-',dir=root))
            reader=Collector(plan,waiting);index=0
            def observe():
                nonlocal index
                p.need(end-clock(root)>490,'shutdown ownership/proof reserve')
                reader.deadline=time.monotonic()+min(30,end-clock(root)-490)
                value=reader.read('state-'+str(index),['az','aks','show','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER])
                index+=1
                return value
            wait_starting(observe(),observe,lambda value:check_aks(plan,value),
                          lambda:end-clock(root),time.sleep,reserve=490,
                          pending_states=closeout_states(plan))
        ownership=pathlib.Path(tempfile.mkdtemp(prefix='ownership-',dir=root));ownership.rmdir()
        try:
            collect_phase(plan,ownership,root,'ownership',min(170,end-clock(root)))
        except ValueError as exc:
            from m2_doc_update import ActivityAttributionError
            if 'attribution_containment' not in plan or not isinstance(exc,ActivityAttributionError):raise
            from attribution_containment import run_locked
            run_locked(plan,root,exc,stop_lock_fd=fd)
            raise ValueError('stop-only containment verified; normal audit remains failed') from exc
        prior=checked(ownership,'phase.json')
        stop_seen=(root/'STOP_REQUESTED').exists() or (root/'stop-intent.json').exists()
        if not stop_seen:
            p.need(prior['state']['power']=='Running','unexpected stopped state without own intent')
            p.need(clock(root)+60<end-260,'insufficient shutdown evidence reserve')
            intent(plan,root,'stop');durable_text(root/'STOP_REQUESTED',p.iso(time.time())+'\n')
        dispatch=pathlib.Path(tempfile.mkdtemp(prefix='stop-dispatch-',dir=root));c=Collector(plan,dispatch)
        c.deadline=time.monotonic()+max(0,min(30,end-260-clock(root)))
        if not stop_seen:
            _,code=c.request('stop',['az','aks','stop','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER,'--no-wait'],optional=True)
            save(dispatch/'stop-result.json',{'exit_code':code,'effect_uncertain':True,'redispatch_allowed':False})
        for index in range(80):
            c.deadline=time.monotonic()+max(0,end-260-clock(root))
            state=c.read('poll-'+str(index),['az','aks','show','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER])
            if state['powerState']['code']=='Stopped' and state['provisioningState']=='Succeeded':break
            p.need(clock(root)+15<end-260,'stop polling deadline');time.sleep(15)
        else:raise ValueError('stop polling exhausted')
        power=root/'power-proof';power.mkdir(mode=0o700);c=Collector(plan,power)
        c.deadline=time.monotonic()+max(0,min(90,end-170-clock(root)))
        aks=c.read('independent-aks',['az','aks','show','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER])
        vmss=c.read('independent-vmss',['az','vmss','list','--subscription',plan['subscription_id'],'-g',p.GROUPS[1]])
        retained=c.read('retained-resources',['az','resource','list','--subscription',plan['subscription_id'],'-g',p.GROUPS[1]])
        vm,=[x['id'].lower() for x in plan['resource_inventory']['node-resources'] if x['type'].lower()==p.activity_module().VMSS]
        p.need(aks['id'].lower()==p.activity_module().target(plan) and aks['powerState']['code']=='Stopped' and aks['provisioningState']=='Succeeded' and
               len(vmss)==1 and vmss[0]['id'].lower()==vm and vmss[0]['sku']['capacity']==0 and
               p.resource_projection(retained,plan)==p.resource_projection(plan['resource_inventory']['node-resources'],plan),'independent shutdown failed')
        from supervisor import clock_module
        power_anchor=clock_module.sample();completed=clock(root)
        p.need(completed<end,'independent shutdown deadline')
        seal(power,'power.json',{'candidate':plan['candidate'],'cluster_id':aks['id'].lower(),'vmss_id':vm,
             'clock_anchor_sha256':p.sha((root/'clock-anchor.json').read_bytes()),'completed_clock':completed,
             'completed_local':power_anchor['wall'],'power_anchor':power_anchor,
             **({'shared_calendar':plan.get('m12',plan.get('shared_a',{}))['calendar']} if ('shared_a' in plan or 'm12' in plan) else {})})
        durable_text(root/'STOPPED',p.iso(power_anchor['wall'])+'\n')
        verify_power_only(root)
        # State proof is durable even if subsequent audit/state collection fails.
        result=collect_phase(plan,root/'prospective-terminal',root,'terminal',min(170,end-clock(root)))
        p.need(clock(root)<end,'terminal collection beyond operational deadline')
        seal(root,'shutdown-prospective.json',{'version':'p5-shutdown-prospective-v1','candidate':plan['candidate'],
             'power_sha256':p.digest(read(power,'power')),'power_anchor':power_anchor,
             'audit_status':'finalized' if result['audit_complete'] else 'pending'})
        return verify_power(root)
    finally:os.close(fd)


if __name__=='__main__':run(json.loads(pathlib.Path(os.environ['P5_PLAN']).read_text()),pathlib.Path(os.environ['P5_CAMPAIGN_ROOT']))
