"""Durable task-wide activation/startup accounting. No cloud dispatch.

A reserved start is consumed before the native command and is never refunded.
Settlement requires independent power evidence. Historical policies require a
pre-fault disposition; v4 permits qualified development defects after a fault,
without changing the failed outcome or supplying historical reset admission.
"""
import contextlib
import fcntl
import json
import os
import pathlib
import sys
import time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
import readiness_policy as p
from recovery_stop import save

VERSION='p5-task-budget-v1'
PUBLICATION='p5-task-budget-v2'
ENGINEERING='p5-task-budget-v3'
DEVELOPMENT='p5-task-budget-v4'
SHARED='shared-a-task-budget-v1'
RESEARCH='shared-a-task-budget-v2'
RECOVERY='shared-a-task-budget-v3'
P7='p7-task-budget-v1'
M12='m1-m2-task-budget-v1'
M12_V2='m1-m2-task-budget-v2'
M2_SUCCESSOR='m2-successor-task-budget-v1'
M2_DOC='m2-doc-task-budget-v1'
M2_RECOVERY='m2-doc-recovery-task-budget-v1'
M2_COMPLETION='m2-doc-completion-task-budget-v1'


def contract(plan):
    c=plan['task_budget']
    if c['version'] in (M12,M12_V2,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION):
        from m12_plan import task_contract
        return task_contract(plan)
    if c['version']==P7:
        from p7_plan import task_contract
        return task_contract(plan)
    if c['version']==RECOVERY:
        from research_recovery import contract as recovery_contract
        return recovery_contract(plan)
    if c['version'] in (SHARED,RESEARCH):
        p.need((c['prior_startups'],c['maximum_additional_startups'],c['maximum_activations'],c['maximum_replacements'])==((7,6,3,2) if c['version']==RESEARCH else (7,2,1,0))
               and abs(c['prior_running_seconds']-12046.620823144913)<.000001,
               'shared A task authority limits differ')
        p.need(plan.get('shared_a',{}).get('policy',{}).get('version')==('shared-a-budget-v2' if c['version']==RESEARCH else 'shared-a-budget-v1') and
               pathlib.Path(c['root']).is_absolute() and c['authority']==plan['managed_lifecycle']['authority'],
               'shared A task binding')
        return c
    expected = (6,8,10313.993536) if c['version']==DEVELOPMENT else (2,2,7390.556616) if c['version']==VERSION else (4,5,8626.659193) if c['version']==ENGINEERING else (3,3,7918.969840)
    p.need(c['version'] in (VERSION,PUBLICATION,ENGINEERING,DEVELOPMENT) and
           (c['prior_startups'],c['maximum_additional_startups'])==expected[:2] and
           c['maximum_activations']==(4 if c['version'] in (ENGINEERING,DEVELOPMENT) else 2) and c['maximum_replacements']==(3 if c['version'] in (ENGINEERING,DEVELOPMENT) else 1) and
           abs(c['prior_running_seconds']-expected[2])<.000001,'task authority limits differ')
    p.need(pathlib.Path(c['root']).is_absolute() and c['authority']==plan['managed_lifecycle']['authority'], 'task authority/root binding')
    return c


def state(plan,at=None):
    c=contract(plan);root=pathlib.Path(c['root']);previous='0'*64
    result={'activations':[],'starts':[],'settlements':{}}
    if c['version']==M12_V2:
        from m12_plan import predecessor_task_state
        result=predecessor_task_state(plan)
    for i,path in enumerate(sorted(root.glob('event-*.json')),1):
        e=json.loads(path.read_bytes());body={k:v for k,v in e.items() if k!='sha256'}
        p.need(e['sequence']==i and e['previous']==previous and p.digest(body)==e['sha256'] and
               e['contract']==p.digest(c),'task ledger integrity/authority')
        data=e['data']
        if e['action']=='activate':
            p.need(len(result['activations'])<c['maximum_activations'] and data['ordinal']==len(result['activations'])+1 and
                   all(x['batch']!=data['batch'] for x in result['activations']),'task activation ceiling/reuse')
            p.need(not result['activations'] or data.get('replacement_verified') is True,'replacement disposition absent')
            result['activations'].append(data)
        elif e['action']=='start':
            p.need(len(result['starts'])<c['maximum_additional_startups'] and data['activation']==len(result['activations']) and
                   all(x['campaign']!=data['campaign'] for x in result['starts']),'task startup ceiling/reuse')
            p.need(all(x['campaign'] in result['settlements'] for x in result['starts']),'unsettled startup exposure')
            if c['version'] in (DEVELOPMENT,RESEARCH,RECOVERY):
                p.need(len([x for x in result['starts'] if x['activation']==data['activation']])<2,'development per-batch start ceiling')
            if c['version'] in (P7,M2_SUCCESSOR,M2_DOC):
                p.need(len([x for x in result['starts'] if x['activation']==data['activation']])<4,'P7 per-batch start ceiling')
            if c['version'] in (M2_RECOVERY,M2_COMPLETION):
                p.need(sum(x['activation']==data['activation'] for x in result['starts'])<6,'recovery per-candidate startup ceiling')
            result['starts'].append(data)
        elif e['action']=='settle':
            p.need(data['campaign'] in [x['campaign'] for x in result['starts']] and
                   data['campaign'] not in result['settlements'] and data['running_seconds']>=0,'task settlement without unique start')
            result['settlements'][data['campaign']]=data
        else:raise ValueError('unknown task ledger action')
        previous=e['sha256']
    if at is not None:
        # Validate the entire durable chain, then replay only the entry-time prefix.
        prefix=predecessor_task_state(plan,at=at) if c['version']==M12_V2 else {'activations':[],'starts':[],'settlements':{}}
        for path in sorted(root.glob('event-*.json')):
            e=json.loads(path.read_bytes())
            if e['epoch']>at:continue
            key={'activate':'activations','start':'starts','settle':'settlements'}[e['action']]
            if key=='settlements':prefix[key][e['data']['campaign']]=e['data']
            else:prefix[key].append(e['data'])
        result=prefix
    return result,previous


@contextlib.contextmanager
def locked(plan):
    root=pathlib.Path(contract(plan)['root']);root.mkdir(mode=0o700,exist_ok=True)
    p.need(not root.is_symlink() and root.stat().st_uid==os.getuid() and not root.stat().st_mode&0o077,'task ledger ownership')
    fd=os.open(root/'lease',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield root
    finally:os.close(fd)


def append(plan,action,data):
    _,previous=state(plan);root=pathlib.Path(contract(plan)['root'])
    body={'sequence':len(list(root.glob('event-*.json')))+1,'previous':previous,
          'contract':p.digest(contract(plan)),'action':action,'data':data,'epoch':time.time()}
    save(root/('event-%04d.json'%body['sequence']),body|{'sha256':p.digest(body)})
    state(plan)


def replacement(plan,previous,record):
    if contract(plan)['version']==P7:
        from p7_operations import verify_successor
        return verify_successor(plan,previous,record)
    p.need(contract(plan)['version']!=SHARED,'shared A has no replacement authority')
    if contract(plan)['version']in (RESEARCH,RECOVERY):
        from research_successor import verify
        return verify(plan,previous,record)
    from operational_handoff import bound
    old_path=bound(record,'plan');old=json.loads(old_path.read_bytes())
    p.need(str(old_path)==previous['plan'] and p.sha(old_path.read_bytes())==previous['plan_sha256'] and
           record['classification'] in (('trusted_development_defect','publication_timeout') if contract(plan)['version']==DEVELOPMENT else ('trusted_preincident_defect','publication_timeout') if contract(plan)['version'] in (PUBLICATION,ENGINEERING) else ('trusted_preincident_defect',)),'replacement predecessor/classification')
    failure=bound(record,'failure_evidence')
    if record['classification']=='publication_timeout':
        from publication_wait import verify_timeout
        verify_timeout(old,pathlib.Path(json.loads(failure.read_bytes())['campaign']))
    from campaign_audit import initial,advance
    current=initial(old['candidate'],old['owner'],True);last='0'*64
    paths=sorted(pathlib.Path(old['batch_root']).glob('event-*.json'))
    for i,path in enumerate(paths,1):
        e=json.loads(path.read_bytes());p.need(e['sequence']==i and e['previous']==last and
            p.digest({k:v for k,v in e.items() if k!='sha256'})==e['sha256'],'replacement batch integrity')
        current=advance(current,e['action'],clock=e['clock'],**e['data']);p.need(current==e['state'],'replacement batch replay');last=e['sha256']
    if contract(plan)['version'] in (ENGINEERING,DEVELOPMENT):
        from engineering import verify_failed_pre_fault,verify_closed_development
        (verify_closed_development if contract(plan)['version']==DEVELOPMENT else verify_failed_pre_fault)(old,current,record)
        proof=bound(record,'qualification')
        q=json.loads(proof.read_bytes())
        p.need(q['passed'] is True and q['previous_candidate']==old['candidate'] and
               q['candidate']==plan['candidate'] and plan['candidate']!=old['candidate'] and
               q['hypothesis']==record['hypothesis'] and q['regression'] and
               q['failure_sha256']==record['failure_evidence']['sha256'] and
               q['no_research_or_safety_exception'] is True,
               'replacement needs distinct qualified trusted correction')
        if contract(plan)['version']==DEVELOPMENT and record['classification']=='trusted_development_defect':
            evidence=json.loads(bound(q,'technical_evidence').read_bytes())
            p.need(evidence['reproduced'] is True and evidence['previous_candidate']==old['candidate'] and
                   evidence['failure_sha256']==record['failure_evidence']['sha256'] and
                   evidence['implementation_boundary'] and evidence['original_outcome_preserved'] is True,
                   'development retry requires relevant reproduced implementation defect')
        p.need(all((x.get('replacement_record') or {}).get('hypothesis')!=record['hypothesis']
                   for x in state(plan)[0]['activations']),'repeated engineering hypothesis')
    else:
        p.need(paths and current['closed'] and not current['attempts'] and not current['witnesses'] and
               not current['pending_reset'],'replacement prohibited after allocation or without closed batch')
    s,_=state(plan);p.need(all(x['campaign'] in s['settlements'] for x in s['starts']),'replacement requires verified shutdown')
    from managed_lifecycle import handoff
    h=handoff(plan)[1];p.need(time.time()>=h['earliest_successor_entry'],'replacement cooldown/handoff incomplete')


def activate(plan,path,replacement_record=None):
    if "m2" in plan:
        from m2_operations import activate
        return activate(plan,path,replacement_record)
    if contract(plan)['version'] in (M12,M12_V2,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION):
        from m12_plan import activate
        return activate(plan,path,replacement_record)
    if 'shared_a' in plan or 'm12' in plan:
        from reliops.agent.shared_a_calendar import plan_remaining
        plan_remaining(plan,'activate')
    from startup_inputs import validate
    validate(plan)
    with locked(plan):
        s,_=state(plan);p.need(len(s['activations'])<contract(plan)['maximum_activations'],'task activation allowance exhausted')
        if not s['activations'] and contract(plan)['version'] in (DEVELOPMENT,RECOVERY):
            p.need(replacement_record is not None,'initial development predecessor qualification required')
            from operational_handoff import bound
            predecessor=bound(replacement_record,'plan')
            replacement(plan,{'plan':str(predecessor),'plan_sha256':p.sha(predecessor.read_bytes())},replacement_record)
        if s['activations']:
            p.need(replacement_record is not None,'replacement evidence required')
            replacement(plan,s['activations'][-1],replacement_record)
        p.need(plan['task_activation']==len(s['activations'])+1 and plan['owner_approved'] is True,'task activation ordinal/approval')
        if contract(plan)['version'] in (SHARED,RESEARCH,RECOVERY):
            from pathlib import Path
            from plan_shared_a import validate
            validate(plan)
            p.need(len(plan['campaign_paths'])==2 and len(plan['namespaces'])==2 and len(plan['witness_namespaces'])==2,
                   'shared A finite lifecycle slots')
        if contract(plan)['version']==P7:
            from p7_plan import validate as p7_validate
            p7_validate(plan)
            from p7_production import verify_receipt
            qualification=verify_receipt(plan,path)
        if contract(plan)['version']==DEVELOPMENT:
            p.need(len(plan['campaign_paths'])==2 and len(plan['namespaces'])==4 and len(plan['witness_namespaces'])==2,
                   'development batch campaign/attempt/witness limits')
        p.need(all(x['batch']!=plan['batch_root'] for x in s['activations']) and len(plan['campaign_paths'])==len(set(plan['campaign_paths'])) and
               all(pathlib.Path(x).is_absolute() for x in plan['campaign_paths']),'task batch/campaign path reuse')
        qualification=qualification if contract(plan)['version']==P7 else None
        if contract(plan)['version']==RECOVERY:
            from production_preactivation import verify_receipt
            qualification=verify_receipt(plan,path)
        if contract(plan)['version']==P7:
            from p7_operations import activate_stage
            activate_stage(plan,path,qualification,replacement_record)
        append(plan,'activate',{'ordinal':plan['task_activation'],'plan':str(path),'plan_sha256':p.sha(path.read_bytes()),
               'candidate':plan['candidate'],'batch':plan['batch_root'],'campaigns':plan['campaign_paths'],
               'replacement_verified':bool(s['activations']),'replacement_record':replacement_record,
               **({'production_qualification':qualification,'cumulative_ordinal':contract(plan)['prior_activations']+plan['task_activation']} if qualification else {})})


def before_start(plan,path,campaign):
    from m12_audit import enabled,entry_capacity
    if enabled(plan):
        from prospective_io import read
        from m12_audit import completion
        if completion(plan):
            from m2_completion_capture import verify
            verify(plan, campaign)
        capacity = entry_capacity(plan,lambda name:read(campaign,name))
        p.need(read(campaign,'gate-a')['audit_capacity']==capacity,'fresh entry audit capacity changed')
        save(campaign/'audit-capacity-before-start.json',capacity)
    if 'shared_a' in plan or 'm12' in plan:
        from reliops.agent.shared_a_calendar import plan_remaining
        plan_remaining(plan,'campaign')
    from startup_inputs import validate
    validate(plan)
    if 'handoff_budget' in plan:
        from handoff_wait import verify_budget
        verify_budget(plan)
    with locked(plan):
        s,_=state(plan);p.need(s['activations'],'task plan has not been registered')
        active=s['activations'][-1]
        p.need(active['plan']==str(path) and active['plan_sha256']==p.sha(path.read_bytes()) and
               active['candidate']==plan['candidate'] and active['batch']==plan['batch_root'] and
               str(campaign) in active['campaigns'],'startup outside activated task plan')
        if contract(plan)['version'] in (DEVELOPMENT,RESEARCH,RECOVERY):
            p.need(len([x for x in s['starts'] if x['activation']==active['ordinal']])<2,'two campaigns per development batch')
        if contract(plan)['version'] in (P7,M2_SUCCESSOR,M2_DOC):
            p.need(len([x for x in s['starts'] if x['activation']==active['ordinal']])<4,'P7 four-campaign ceiling')
        if contract(plan)['version'] in (M2_RECOVERY,M2_COMPLETION):
            p.need(sum(x['activation']==active['ordinal'] for x in s['starts'])<6,'recovery per-candidate startup ceiling')
        p.need(len(s['starts'])<contract(plan)['maximum_additional_startups'] and all(x['campaign']!=str(campaign) for x in s['starts']) and
               all(x['campaign'] in s['settlements'] for x in s['starts']),'task startup cap/reuse/unsettled predecessor')
        if contract(plan)['version']==P7:
            from p7_operations import start_stage
            start_stage(plan,path,campaign)
        if contract(plan)['version'] in (M12,M12_V2,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION):
            from m12_plan import reserve_start
            reserve_start(plan,path,campaign)
        append(plan,'start',{'activation':active['ordinal'],'campaign':str(campaign),'plan':str(path),
               'plan_sha256':p.sha(path.read_bytes()),'reserved_at':time.time(),'dispatch_may_be_uncertain':True})


def require_active(plan,path):
    """Read-only shared dispatch binding; activation is a separate operation."""
    s,_=state(plan)
    p.need(s['activations'] and (contract(plan)['version'] in (RESEARCH,RECOVERY,P7,M12,M12_V2,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION) or len(s['activations'])==1),'shared task activation required')
    active=s['activations'][-1]
    p.need(active['plan']==str(path.absolute()) and active['plan_sha256']==p.sha(path.read_bytes()) and
           active['candidate']==plan['candidate'] and active['batch']==plan['batch_root'],
           'shared activated plan differs')


def settle(plan,path,campaign,proof_root,kind):
    if kind=='normal':
        from prospective_stop import verify_power_only
        proof=verify_power_only(proof_root);ended=proof['completed_local'];receipt=proof_root/'power-proof/power.json'
        p.need(proof_root==campaign and proof['candidate']==plan['candidate'],'normal settlement campaign/candidate')
    else:
        p.need(kind=='recovery','unknown settlement proof')
        from recovery_stop import verify_power
        proof=verify_power(plan,proof_root);ended=proof['completed']['wall'];receipt=proof_root/'power-proof.json'
        p.need(json.loads((proof_root/'binding.json').read_bytes())['plan_sha256']==p.sha(path.read_bytes()),'recovery settlement plan binding')
    with locked(plan):
        s,_=state(plan);p.need(str(campaign) not in s['settlements'],'task exposure already settled')
        start,=[x for x in s['starts'] if x['campaign']==str(campaign)]
        p.need(start['plan']==str(path) and start['plan_sha256']==p.sha(path.read_bytes()),'settlement plan differs')
        # Include the pre-dispatch reservation conservatively if native command
        # timing is missing. Never infer zero exposure from a missing receipt.
        stamp=campaign/'commands/start.start'
        began=min(start['reserved_at'],p.epoch(stamp.read_text().strip())) if stamp.exists() else start['reserved_at']
        p.need(ended>=began and ended-began<=9000,'settlement outside campaign plus fallback reserve')
        append(plan,'settle',{'campaign':str(campaign),'running_seconds':ended-began,'stopped_at':ended,
               'kind':kind,'proof_path':str(receipt),'proof_sha256':p.sha(receipt.read_bytes())})
        if contract(plan)['version'] in (M12,M12_V2,M2_SUCCESSOR,M2_DOC,M2_RECOVERY,M2_COMPLETION):
            from m12_plan import settle_stage
            settle_stage(plan,campaign,ended-began,ended,receipt,kind)
        if contract(plan)['version']==P7:
            from p7_operations import settle_stage
            settle_stage(plan,campaign,ended-began,ended,receipt,kind)


def exposure(plan,at=None):
    c=contract(plan);s,_=state(plan,at=at)
    p.need(all(x['campaign'] in s['settlements'] for x in s['starts']),'unsettled prior startup prevents entry')
    for row in s['settlements'].values():
        p.need(p.sha(pathlib.Path(row['proof_path']).read_bytes())==row['proof_sha256'],'changed task power proof')
    return c['prior_running_seconds']+sum(x['running_seconds'] for x in s['settlements'].values()),c['maximum_additional_startups']-len(s['starts'])


def audit(plan,at=None):
    """Independent terminal accounting, including immutable native receipts."""
    s,_=state(plan,at=at);seconds,remaining=exposure(plan,at=at)
    for start in s['starts']:
        path=pathlib.Path(start['plan']);approved=json.loads(path.read_bytes())
        p.need(p.sha(path.read_bytes())==start['plan_sha256'] and (contract(approved)==contract(plan) or
               c_predecessor_start(plan,start)),'task approved plan changed')
        campaign=pathlib.Path(start['campaign']);receipt=s['settlements'][str(campaign)]
        command=json.loads((campaign/'commands/start.command.json').read_bytes())
        p.need(command==['az','aks','start','--subscription',approved['subscription_id'],'--resource-group',p.GROUPS[0],
                        '--name',p.CLUSTER,'--no-wait'],'task native start command differs')
        proof_path=pathlib.Path(receipt['proof_path'])
        if receipt['kind']=='m2-doc-recovery-late-observation-v1':
            from m2_recovery_late import verify
            late=verify(approved,{'path':str(proof_path),'sha256':receipt['proof_sha256']})
            p.need(receipt['running_seconds']==late['running_seconds'] and
                   receipt['stopped_at']==late['observed_stopped_at'] and
                   receipt['historical_proof_passed'] is False and receipt['historical_audit_passed'] is False,
                   'late observation settlement substituted')
            continue
        if receipt['kind']=='m2-doc-full-reservation-v1':
            p.need(contract(approved)['version']==M2_DOC,'pause disposition outside M2-DOC')
            from m2_doc_pause import verify_disposition
            checked=verify_disposition({'path':str(proof_path),'sha256':receipt['proof_sha256']})
            d=checked['disposition']
            p.need(d['plan']=={'path':str(path),'sha256':start['plan_sha256']} and
                   d['campaign']==str(campaign) and receipt['running_seconds']==9000 and
                   receipt['stopped_at']==d['observed_stopped_at'] and
                   receipt['actual_shutdown_time'] is None and not receipt['historical_proof_passed'] and
                   not receipt['historical_audit_passed'],'pause accounting disposition substituted')
            continue
        if receipt['kind']=='normal':
            from prospective_stop import verify_power_only
            proof=verify_power_only(campaign);ended=proof['completed_local']
            p.need(proof['candidate']==approved['candidate'] and proof_path==campaign/'power-proof/power.json','task normal proof binding')
        else:
            from recovery_stop import verify_power
            root=proof_path.parent;proof=verify_power(approved,root);ended=proof['completed']['wall']
            p.need(json.loads((root/'binding.json').read_bytes())['plan_sha256']==start['plan_sha256'],'task recovery proof binding')
        began=min(start['reserved_at'],p.epoch((campaign/'commands/start.start').read_text().strip()))
        p.need(receipt['running_seconds']==ended-began and receipt['stopped_at']==ended,'task exposure substituted')
    counts={}
    if contract(plan)['version']==DEVELOPMENT:
        from campaign_audit import initial,advance
        attempts=witnesses=0
        for activation in s['activations']:
            approved=json.loads(pathlib.Path(activation['plan']).read_bytes());current=initial(approved['candidate'],approved['owner'],True);last='0'*64
            for i,path in enumerate(sorted(pathlib.Path(activation['batch']).glob('event-*.json')),1):
                e=json.loads(path.read_bytes());p.need(e['sequence']==i and e['previous']==last and p.digest({k:v for k,v in e.items() if k!='sha256'})==e['sha256'],'development batch hash chain')
                current=advance(current,e['action'],clock=e['clock'],**e['data']);p.need(current==e['state'],'development batch replay');last=e['sha256']
            p.need(len(current['attempts'])<=4 and len(current['witnesses'])<=2 and len(current['campaigns'])<=2,'development per-batch slots')
            attempts+=len(current['attempts']);witnesses+=len(current['witnesses'])
        p.need(attempts<=16 and witnesses<=8,'development task attempt/witness ceiling')
        counts={'allocated_attempts':attempts,'allocated_witnesses':witnesses}
    return counts|{'activations':len(s['activations']),'additional_startups':len(s['starts']),
            'cumulative_activations':contract(plan).get('prior_activations',0)+len(s['activations']),
            'cumulative_startups':contract(plan)['prior_startups']+len(s['starts']),'remaining_startups':remaining,'running_seconds':seconds}


def c_predecessor_start(plan, start):
    if contract(plan)['version'] != M12_V2: return False
    from m12_plan import predecessor_task_state
    return start in predecessor_task_state(plan)['starts']


if __name__=='__main__':
    mode=sys.argv[1];path=pathlib.Path(sys.argv[2]);plan=json.loads(path.read_bytes())
    if mode=='start':before_start(plan,path,pathlib.Path(sys.argv[3]))
    elif mode=='activate':activate(plan,path,json.loads(pathlib.Path(sys.argv[3]).read_bytes()) if len(sys.argv)>3 else None)
    elif mode=='settle':settle(plan,path,pathlib.Path(sys.argv[3]),pathlib.Path(sys.argv[4]),sys.argv[5])
    else:raise ValueError('unknown task budget operation')
