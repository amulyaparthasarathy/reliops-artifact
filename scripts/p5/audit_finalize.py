"""Finite read-only P5 audit after independently verified shutdown.

Two fixed slots, versioned finite reads, <=170 seconds each, <=1500 seconds since
power proof. No lifecycle command, billing, retry, late resume or clock restart.
Only a new v6 batch with completed reset/cleanup may enter. No standalone main.
"""
import pathlib
import time
import prospective as v
import readiness_policy as p
from collect_readiness import Collector,save
from prospective_io import checked,read,seal,transition,credential_evidence
from prospective_stop import verify_power
from reliops.environment.p5_campaign import elapsed


def collect(plan,campaign,out):
    verify_power(campaign);v.contract(plan)
    terminal=checked(campaign/'prospective-terminal','phase.json')
    startup=campaign/'prospective-startup'
    base=checked(startup,'phase.json') if (startup/'phase.json').exists() else checked(campaign,'prospective-baseline.json')
    from m12_audit import enabled, contract as amended_contract
    amended=enabled(plan)
    rule=amended_contract(plan) if amended else None
    out.mkdir(mode=0o700);c=Collector(plan,out);c.activity_page_cap=rule['pages_per_stream'] if amended else 2
    c.native_audit_proof=amended
    from supervisor import clock_module
    power_anchor=read(campaign,'shutdown-prospective')['power_anchor']
    if amended:
        save(out/'audit-collection-intent.json', {'policy': rule, 'clock': clock_module.sample(), 'power_anchor': power_anchor})
    from m12_audit import completion
    if completion(plan):
        from m2_completion_capture import prepare
        remaining=min(c.deadline-time.monotonic(),v.AUDIT_DEADLINE-elapsed(power_anchor,clock_module.sample()))
        prepare(plan,out,'audit',time.time()+max(0,remaining))
    calls=0;activity_calls=0;request=c.request
    def bounded(label,args,optional=False):
        nonlocal calls,activity_calls
        p.need(calls<(rule['reads_per_round'] if amended else 6) and args[:2] in (['az','rest'],['az','aks'],['az','vmss']),'audit command limit/type')
        p.need((args[:2]==['az','rest'] and args[2:4]==['--method','get']) or
               args[:3] in (['az','aks','show'],['az','vmss','list']),'audit read-only dispatch')
        remaining=v.AUDIT_DEADLINE-elapsed(power_anchor,clock_module.sample())
        p.need(remaining>1,'audit absolute deadline before dispatch')
        c.deadline=min(c.deadline,time.monotonic()+remaining)
        if amended and args[:2]==['az','rest']:
            p.need(activity_calls<rule['shared_activity_pages'],'shared audit activity-page ceiling')
            activity_calls+=1
        calls+=1
        return request(label,args,optional)
    c.request=bounded
    for label,group in zip(('activity','node-activity'),p.GROUPS):
        if amended:c.activity_page_cap=min(rule['pages_per_stream'],rule['shared_activity_pages']-activity_calls-(1 if label=='activity' else 0))
        c.activity(label,group,plan['activity_anchor_epoch'])
    aks=c.read('aks-before',['az','aks','show','--subscription',plan['subscription_id'],'-g',p.GROUPS[0],'-n',p.CLUSTER])
    vmss=c.read('vmss',['az','vmss','list','--subscription',plan['subscription_id'],'-g',p.GROUPS[1]])
    expected=read(campaign/'power-proof','independent-vmss')[0]['id']
    p.need(aks['id'].lower()==p.activity_module().target(plan) and aks['powerState']['code']=='Stopped' and aks['provisioningState']=='Succeeded' and
           len(vmss)==1 and vmss[0]['id']==expected and vmss[0]['sku']['capacity']==0,'audit current power contradiction')
    reader=lambda n:read(out if n in ('activity','node-activity','aks-before','vmss') else campaign/'prospective-terminal',n)
    if completion(plan):
        from m2_completion_capture import finish
        finish(plan,out,reader)
    elif plan.get('task_budget',{}).get('version')=='m2-doc-recovery-task-budget-v1':
        from m2_recovery_policy_capture import collect as collect_policy
        remaining=min(c.deadline-time.monotonic(),v.AUDIT_DEADLINE-elapsed(power_anchor,clock_module.sample()))
        collect_policy(plan,campaign,out,reader,time.time()+max(0,remaining))
    now=time.time();save(out/'evaluation-time.json',{'epoch':now,'version':'p5-evaluation-time-v1'})
    t=[transition(plan,campaign,'stop')]
    if not (startup/'phase.json').exists():t.insert(0,transition(plan,campaign,'start'))
    result=v.activity(plan,reader,now,transitions=t,prior=base['activity']['event_hashes'],allow_pending=True,page_cap=rule['pages_per_stream'] if amended else 2,credential=credential_evidence(plan,campaign))
    # Every prior terminal-collection byte remains present, including incomplete
    # groups. Do not mark their Started rows complete by moving them into prior.
    present=result['event_hashes']
    p.need(all(present.get(k)==h for k,h in terminal['activity']['event_hashes'].items()),'audit lost/changed terminal evidence')
    seal(out,'audit.json',{'version':rule['version'] if amended else v.AUDIT,'candidate':plan['candidate'],'activity':result,'calls':calls,'evaluated':now,
                         'power_receipt_sha256':p.sha((campaign/'shutdown-prospective.json').read_bytes())})
    return result


def run(plan,campaign,ledger,*,sample=None,sleep=time.sleep):
    from supervisor import clock_module
    sample=sample or clock_module.sample
    v.contract(plan);p.need(plan.get('owner_approved') is True,'separate live approval required')
    verify_power(campaign)
    from campaign_audit import failed_closeout
    s=ledger.state
    safety_only=failed_closeout(s)
    p.need(s.get('audit_version')==plan['prospective']['audit']['version'] and
           (safety_only or (not s['closed'] and not s['pending_reset'])),'audit batch eligibility')
    c=s['campaigns'][-1]
    if c['audit_status']=='finalized':return
    p.need(c['audit_status']=='pending' and not c['audit_rounds'],'audit is not resumable')
    anchor=c['power_anchor']
    try:
        for i,offset in enumerate(v.SLOTS):
            while elapsed(anchor,sample())<offset:
                if 'shared_a' in plan or 'm12' in plan:
                    from reliops.agent.shared_a_calendar import plan_remaining
                    plan_remaining(plan,'audit',now=sample()['wall'])
                sleep(min(5,offset-elapsed(anchor,sample())))
            now=sample();age=elapsed(anchor,now)
            if age>=v.AUDIT_DEADLINE:
                ledger.append('audit_expired',clock=now);return
            out=campaign/('audit-round-'+str(i+1))
            ledger.append('audit_round',clock=now,output=str(out))
            result=collect(plan,campaign,out)
            if 'shared_a' in plan or 'm12' in plan:
                from reliops.agent.shared_a_calendar import plan_remaining
                plan_remaining(plan,'audit',now=sample()['wall'])
            evidence={str((out/'audit.json').absolute()):p.sha((out/'audit.json').read_bytes())}
            ledger.append('audit_result',clock=sample(),status='finalized' if result['audit_complete'] else 'pending',evidence=evidence)
            if result['audit_complete']:return
        ledger.append('fail',reason='finite audit slots exhausted; state verified, audit incomplete')
    except BaseException as exc:
        if not ledger.state['closed'] or safety_only:
            ledger.append('fail',reason='audit finalization failed: '+type(exc).__name__)
        raise
