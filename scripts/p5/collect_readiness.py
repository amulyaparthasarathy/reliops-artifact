#!/usr/bin/env python3
"""Bounded trusted P5 read collection. Executing main requires live approval.

Only fixed scoped reads. No startup, credentials acquisition, login, retries,
provider work or cleanup. Tests inject fake executables and temporary HOME.
"""
import argparse
import datetime as dt
import json
import os
import pathlib
import subprocess
import time
from readiness_policy import (ACTIVITY, GROUPS, CLUSTER, PLAN, activity_url,
                              continuation, digest, epoch, forecast, gate, need, sha)
from trusted_env import check_running, build


def save(path, value):
    with path.open('x') as f:
        json.dump(value,f,sort_keys=True,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())


class Collector:
    def __init__(self,plan,root):
        self.plan=plan;self.root=root;self.started=time.time();self.deadline=time.monotonic()+170
        from m12_audit import completion
        self.native_audit_proof = completion(plan)
        self.env=build(plan,os.environ['P5_PLAN'],root)
        self.commands=root/'readiness-commands';self.commands.mkdir()
    def request(self,label,args,optional=False):
        remaining=self.deadline-time.monotonic()
        if 'shared_a' in self.plan or 'm12' in self.plan:
            from reliops.agent.shared_a_calendar import plan_remaining
            remaining=min(remaining,plan_remaining(self.plan,'audit'))
        need(remaining>1,'readiness deadline')
        save(self.commands/(label+'.command.json'),args)
        if getattr(self, 'native_audit_proof', False):
            from supervisor import clock_module
            stamp = clock_module.sample()
            self.audit_ordinal = getattr(self, 'audit_ordinal', 0) + 1
            save(self.commands/(label+'.start.json'),stamp['wall'])
            save(self.commands/(label+'.dispatch.json'), {'ordinal': self.audit_ordinal,
                 'argv': args, 'clock': stamp, 'timeout_seconds': min(30, remaining)})
        else:save(self.commands/(label+'.start.json'),time.time())
        code=124
        with (self.commands/(label+'.stdout')).open('xb') as out,(self.commands/(label+'.stderr')).open('xb') as err:
            try:code=subprocess.run(args,env=self.env,stdout=out,stderr=err,timeout=min(30,remaining)).returncode
            except subprocess.TimeoutExpired:pass
        if getattr(self, 'native_audit_proof', False):
            save(self.commands/(label+'.finish.json'), {'clock': clock_module.sample(), 'exit_code': code})
        save(self.commands/(label+'.exit.json'),code)
        if code:
            if optional:return None,code
            raise ValueError('readiness command failed: '+label)
        raw=(self.commands/(label+'.stdout')).read_bytes();need(len(raw)<=16*1024*1024,'oversize readiness response')
        try:return json.loads(raw),0
        except ValueError:
            if optional:return None,65
            raise
    def read(self,label,args):
        value,_=self.request(label,args);save(self.root/(label+'.json'),value);return value
    def activity(self,label,group,anchor):
        start=self.plan['prospective']['history_start'] if self.plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7') else anchor-300
        end=time.time()
        if 'shared_a' in self.plan or 'm12' in self.plan:
            from reliops.agent.shared_a_calendar import history
            history(self.plan.get('m12',self.plan.get('shared_a',{})).get('calendar'),start,end)
        else:need(0<end-start<=10*86400,'stop anchor beyond ten-day window')
        first=activity_url(self.plan['subscription_id'],group,start,end);url=first;pages=[];seen=set()
        for i in range(getattr(self,'activity_page_cap',20)):
            need(url not in seen,'activity pagination cycle');seen.add(url)
            value,code=self.request(label+'-'+str(i),['az','rest','--method','get','--url',url])
            pages.append({'url':url,'exit_code':code,'body':value})
            url=value.get('nextLink')
            if not url:break
            continuation(url,first)
        else:raise ValueError('activity page ceiling')
        save(self.root/(label+'.json'),{'version':self.plan['activity_policy'],'start':start,'end':end,
             'started':end,'finished':time.time(),'pages':pages})
    def billing(self):
        batch=pathlib.Path(self.plan['batch_root']);batch.mkdir(mode=0o700,exist_ok=True)
        intent=batch/'billing-intent.json';result=batch/'billing-result.json'
        if not self.plan.get('billing_query'):
            value={'status':'not_requested','billed_usd':None,'current_billed_spend':'unavailable'}
        elif intent.exists():
            need(json.loads(intent.read_text()).get('candidate')==self.plan['candidate'],'optional billing intent belongs to another candidate')
            value=json.loads(result.read_text()) if result.exists() else {'status':'unavailable','billed_usd':None,'reason':'previous optional dispatch unresolved; no replay'}
            if value['status']=='available' and time.time()-value['latest_usage_epoch']>48*3600:
                value=dict(value,status='stale',reused_optional_observation=True)
        else:
            save(intent,{'candidate':self.plan['candidate'],'epoch':time.time(),'maximum_dispatches':1})
            query={'type':'ActualCost','timeframe':'Custom','timePeriod':{'from':'withheld-utc-26',
                   'to':dt.datetime.now(dt.timezone.utc).isoformat()},'dataset':{'granularity':'Daily',
                   'aggregation':{'cost':{'name':'PreTaxCost','function':'Sum'}},
                   'grouping':[{'type':'Dimension','name':'ResourceGroup'}],
                   'filter':{'dimensions':{'name':'ResourceGroup','operator':'In','values':list(GROUPS)}}}}
            body=self.root/'cost-query.json';save(body,query)
            url=f"https://management.azure.com/subscriptions/{self.plan['subscription_id']}/providers/Microsoft.CostManagement/query?api-version=2023-03-01"
            data,code=self.request('cost',['az','rest','--method','post','--url',url,'--body','@'+str(body)],optional=True)
            if code:
                error=(self.commands/'cost.stderr').read_text()
                value={'status':'throttled' if '429' in error or 'Too Many Requests' in error else 'unavailable',
                       'billed_usd':None,'exit_code':code,'current_billed_spend':'unavailable'}
            else:value=billing_rows(data,time.time())
            value.update(driver_dispatches=1,driver_retries=0,cli_transport='pinned az rest uses requests Session default zero retries; auth refresh internals not counted')
            save(result,value)
        save(self.root/'billing.json',value)


def billing_rows(data,now):
    props=data.get('properties',{}) if isinstance(data,dict) else {}
    columns=[c.get('name') for c in props.get('columns',[])];rows=props.get('rows',[])
    if not rows or not {'PreTaxCost','Currency','ResourceGroup','UsageDate'}<=set(columns):
        return {'status':'partial','billed_usd':None,'reason':'missing billing rows/columns, not zero'}
    total=0;known_amounts=0;groups=set();latest=0;partial=bool(props.get('nextLink'))
    for row in rows:
        if len(row)!=len(columns):partial=True;continue
        x=dict(zip(columns,row))
        if x['Currency']!='USD':raise ValueError('unexpected billing currency')
        try:amount=float(x['PreTaxCost'])
        except (ValueError,TypeError):raise ValueError('corrupt billed amount')
        need(amount==amount and abs(amount)!=float('inf'),'nonfinite billed amount')
        known_amounts+=1;total+=max(0,amount)  # Never depend on credits to fit the ceiling.
        group=str(x['ResourceGroup']).lower();need(group in GROUPS,'foreign billing scope');groups.add(group)
        try:stamp=epoch(dt.datetime.strptime(str(x['UsageDate']),'%Y%m%d').replace(tzinfo=dt.timezone.utc).isoformat())
        except ValueError:partial=True;continue
        need(stamp<=now,'future billing date');latest=max(latest,stamp)
    status='partial' if partial or groups!=set(GROUPS) else 'stale' if now-latest>48*3600 else 'available'
    return {'status':status,'billed_usd':round(total,8) if known_amounts else None,'currency':'USD','latest_usage_epoch':latest,
            'complete_group_rows':groups==set(GROUPS),'billing_lag_still_possible':True}


def anchor(plan, *, verified_handoff=None):
    if 'managed_lifecycle' in plan:
        from managed_lifecycle import handoff
        initial_anchor=(verified_handoff.use(plan) if verified_handoff is not None else handoff(plan))[1]['cooldown_reference']
    else:initial_anchor=plan['activity_anchor_epoch']
    if plan.get('task_budget',{}).get('version') in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_entry import prior_lifecycle
        initial_anchor=max(initial_anchor,prior_lifecycle(plan)[2])
    batch=pathlib.Path(plan['batch_root'])
    events=sorted(batch.glob('event-*.json')) if batch.exists() else []
    if not events:return initial_anchor
    # Read/replay only this new batch using the independent pure reducer.
    from campaign_audit import for_plan
    initial,advance=for_plan(plan)
    from reliops.gateway.contract import digest
    state=initial(plan['candidate'],plan['owner'],plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'));previous='0'*64
    for index,path in enumerate(events,1):
        e=json.loads(path.read_text());body={k:v for k,v in e.items() if k!='sha256'}
        need(e['sequence']==index and e['previous']==previous and digest(body)==e['sha256'],'batch integrity')
        state=advance(state,e['action'],clock=e['clock'],**e['data']);need(state==e['state'],'batch replay');previous=e['sha256']
    need(not state['closed'] and not state['pending_reset'],'closed batch or active predecessor')
    if not state['campaigns']:return initial_anchor
    return verified_shutdown_anchor(plan, state['campaigns'][-1])


def verified_shutdown_anchor(plan, last):
    need(last['shutdown_verified'],'prior shutdown unverified')
    if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'):need(last.get('audit_status')=='finalized','prior audit incomplete')
    files=last['shutdown_evidence'];names=[n for n in files if n.endswith('/STOPPED')];need(len(names)==1,'missing stop anchor')
    from supervisor import shutdown_evidence
    need(shutdown_evidence(pathlib.Path(names[0]).parent,require_v2=plan.get('version') in ('p5-execution-plan-v4','p5-execution-plan-v5','p5-execution-plan-v6','p5-execution-plan-v7'),require_v3=plan.get('version')=='p5-execution-plan-v5',require_prospective=plan.get('version')=='p5-execution-plan-v7')==files,'prior independent shutdown receipts differ')
    for name,h in files.items():need(sha(pathlib.Path(name).read_bytes())==h,'shutdown evidence changed')
    return epoch(pathlib.Path(names[0]).read_text().strip())



def completion_history(plan):
    """Project Gate A inputs from one full replay under the current command."""
    from m12_audit import completion
    from m2_recovery_entry import prior_lifecycle
    from prospective_io import verified_batch_state, finalized_activity
    from reliops.experiments.m12_stage import Stage
    need(completion(plan), 'completion history version')
    state = verified_batch_state(plan)
    stage = Stage(plan['m12']['stage_ledger'])
    try:
        # Missing a whole research journal must not look like a first campaign.
        # Stage-closed research receipts bind the prefix at the next entry.
        closed = [e for e in stage.events if e['event'] == 'm12_campaign_closed'
                  and e['candidate'] == plan['candidate'] and e['campaign'] in plan['campaign_paths']]
    finally:
        stage.close()
    verify_research_prefix(plan, state, closed)
    reference, hashes, start = prior_lifecycle(plan)
    latest, history = finalized_activity(plan, state, (reference, hashes))
    if state['campaigns']:
        start = verified_shutdown_anchor(plan, state['campaigns'][-1])
    return start, latest, history


def verify_research_prefix(plan, state, closed):
    from m12_plan import bound
    need(len(closed) == len(state['campaigns']), 'completion research prefix membership')
    for ordinal, (closure, campaign) in enumerate(zip(closed, state['campaigns'], strict=True), 1):
        root = pathlib.Path(closure['campaign'])
        path = bound(closure['evidence'])
        need(path == root/'M2_CAMPAIGN_COMPLETE.json' and closure['admitted'] is True and
             root == pathlib.Path(plan['campaign_paths'][ordinal-1]) and
             str(root/'shutdown-prospective.json') in campaign['shutdown_evidence'],
             'completion campaign closeout membership')
        result = json.loads(path.read_bytes())
        need(result['candidate'] == plan['candidate'] and result['campaigns'] == ordinal and
             result['attempts'] == sum(a['campaign'] <= ordinal for a in state['attempts']),
             'completion research receipt differs')


def stop_reference(plan, *, verified_handoff=None):
    if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'):
        from prospective_io import previous_audit
        previous=previous_audit(plan,**({'verified_handoff':verified_handoff} if verified_handoff is not None else {}))
        if previous:return previous[0]
    # anchor() has already independently verified the current batch chain and
    # previous shutdown inventory. No new collection or parked reset here.
    batch=pathlib.Path(plan['batch_root'])
    events=sorted(batch.glob('event-*.json')) if batch.exists() else []
    if events:
        state=json.loads(events[-1].read_text())['state']
        if state['campaigns']:
            files=state['campaigns'][-1]['shutdown_evidence']
            names=[n for n in files if n.endswith('/terminal-activity.json')]
            need(len(names)==1,'prior shutdown lacks terminal activity observation')
            raw=pathlib.Path(names[0]).read_bytes();need(sha(raw)==files[names[0]],'changed prior terminal observation')
            return json.loads(raw)
    reference=pathlib.Path(plan['stop_observation']['path'])
    need(str(reference) in plan['closure'],'stop observation outside closure')
    raw=reference.read_bytes();need(sha(raw)==plan['stop_observation']['sha256'],'stop observation bytes changed')
    value=json.loads(raw)
    from readiness_policy import digest
    need(digest(value)==plan['stop_observation']['digest'],'stop observation digest changed')
    return value

def collect_common(c,stop_anchor):
    plan=c.plan;root=c.root;sub=plan['subscription_id']
    account=c.read('account',['az','account','show'])
    need(account['id']==sub and account['tenantId']==plan['tenant_id'],'account/tenant mismatch')
    user=c.read('user',['az','ad','signed-in-user','show']);need(sha(user['id'].encode())==plan['user_object_id_sha256'],'principal mismatch')
    for group,label in zip(GROUPS,('rg','node-rg')):
        c.read(label,['az','group','show','--subscription',sub,'-n',group])
    for group,label in zip(GROUPS,('resources','node-resources')):
        c.read(label,['az','resource','list','--subscription',sub,'-g',group])
    for group,label in zip(GROUPS,('locks','node-locks')):
        c.read(label,['az','lock','list','--subscription',sub,'-g',group])
    c.activity('activity',GROUPS[0],stop_anchor);c.activity('node-activity',GROUPS[1],stop_anchor)
    for label,args in [('vmss',['vmss','list']),('lb',['network','lb','list']),('public-ip',['network','public-ip','list'])]:
        c.read(label,['az',*args,'--subscription',sub,'-g',GROUPS[1]])
    if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'):
        from prospective_io import extras
        extras(c)
    readback=time.time();c.read('aks-before',['az','aks','show','--subscription',sub,'-g',GROUPS[0],'-n',CLUSTER])
    c.billing();save(root/'collection.json',{'started':c.started,'readback_at':readback,'finished':time.time()})


def run(plan,root):
    if 'handoff_replay_policy' not in plan:return run_collected(plan,root)
    from handoff_replay_scope import Scope
    proof=Scope(plan)
    try:return run_collected(plan,root,verified_handoff=proof)
    finally:proof.close()


def run_collected(plan,root,*,verified_handoff=None):
    proof_kwargs={'verified_handoff':verified_handoff} if verified_handoff is not None else {}
    check_running(plan);need(plan['version'] in (PLAN,'p5-execution-plan-v4','p5-execution-plan-v5','p5-execution-plan-v6','p5-execution-plan-v7'),'readiness version')
    need(plan.get('owner_approved') is True,'separate exact owner approval required')
    now=time.time();forecast(plan,now=now,**proof_kwargs)
    from m12_audit import completion
    if completion(plan):
        stop_anchor, reference, history = completion_history(plan)
        save(root/'stop-observation.json',reference)
        plan = dict(plan, stop_observation=dict(plan['stop_observation'], digest=digest(reference)),
                    prospective_prior_events=history)
    else:
        stop_anchor=anchor(plan,**proof_kwargs)
        if plan['version'] in ('p5-execution-plan-v4','p5-execution-plan-v5','p5-execution-plan-v6','p5-execution-plan-v7'):
            reference=stop_reference(plan,**proof_kwargs)
            save(root/'stop-observation.json',reference)
            plan=dict(plan,stop_observation=dict(plan['stop_observation'],digest=digest(reference)))
        if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'):
            from prospective_io import previous_audit
            previous=previous_audit(plan,**proof_kwargs)
            if previous:plan=dict(plan,prospective_prior_events=previous[1])
    c=Collector(plan,root)
    if completion(plan):
        from m2_completion_capture import prepare
        prepare(plan, root, 'campaign', time.time() + max(0,c.deadline-time.monotonic()))
    collect_common(c,stop_anchor)
    read=lambda name:json.loads((root/(name+'.json')).read_text())
    if completion(plan):
        from m2_completion_capture import finish
        finish(plan, root, read)
    elif plan.get('task_budget',{}).get('version')=='m2-doc-recovery-task-budget-v1':
        from m2_recovery_policy_capture import collect as collect_policy
        collect_policy(plan,root,root,read,time.time()+max(0,c.deadline-time.monotonic()))
    evaluated=time.time()
    save(root/'evaluation-time.json',{'version':'p5-evaluation-time-v1','epoch':evaluated,'anchor':stop_anchor})
    result=gate(plan,read,evaluated,stop_anchor,**proof_kwargs);save(root/'gate-a.json',result)
    if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'):
        from prospective_io import seal
        seal(root,'prospective-baseline.json',{'candidate':plan['candidate'],'activity':result['activity'],'state':result['state'],'evaluated':evaluated})
    save(root/'READS_COMPLETE',{'version':plan['version'],'passed':True})
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--existing-root',action='store_true');p.add_argument('--standalone',action='store_true');a=p.parse_args()
    plan=json.loads(pathlib.Path(os.environ['P5_PLAN']).read_text());root=pathlib.Path(os.environ['P5_CAMPAIGN_ROOT'])
    if not a.existing_root:root.mkdir(mode=0o700)
    try:run(plan,root)
    except BaseException as exc:
        if root.is_dir():save(root/'READINESS_FAILED.json',{'reason':str(exc),'resume_allowed':False})
        if a.standalone and plan.get('owner_approved') is True:
            from supervisor import Ledger
            if 'shared_a' in plan:
                import importlib.util
                spec=importlib.util.spec_from_file_location('shared_readiness_failure',pathlib.Path(__file__).resolve().parents[1]/'shared_a/supervisor.py')
                module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);Ledger=module.Ledger
                module.retire_model(plan,'standalone readiness failed: '+type(exc).__name__)
            ledger=Ledger(plan['batch_root'],plan['candidate'],plan['owner'],audit=plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'))
            try:
                if not ledger.state['closed']:ledger.append('fail',reason='standalone readiness failed: '+type(exc).__name__)
            finally:ledger.close()
        raise
    finally:
        if root.is_dir():
            save(root/'READINESS_SHA256.json',{str(p.relative_to(root)):sha(p.read_bytes()) for p in sorted(root.rglob('*')) if p.is_file()})
