"""Finite P5 startup publication wait. No lifecycle or credential dispatch.

Every pass regrades from the immutable Gate A baseline. The cumulative observed
hash set is an additional continuity constraint, never a permission allowlist.
"""
import importlib.util
import json
import pathlib
import time
import readiness_policy as p
import prospective as v
from publication_policy import contract
from collect_readiness import Collector, collect_common
from recovery_stop import save
from prospective_io import checked, read, seal, transition, credential_evidence

ROOT=pathlib.Path(__file__).resolve().parents[2]
pause=time.sleep


class PublicationTimeout(ValueError):
    pass


def age(campaign):
    from supervisor import clock_module,elapsed
    return elapsed(read(campaign,'clock-anchor'),clock_module.sample())


def pending_only(plan,result):
    """Only absent terminal publication of own start/VMSS/credential can wait."""
    a=p.activity_module();target=a.target(plan)
    vm,=[x['id'].lower() for x in plan['resource_inventory']['node-resources']
         if x['type'].lower()==a.VMSS]
    for item in result['pending']:
        # M1/M2 only: the managed validator already checks deployment validation
        # scope, native identity and its own-start correlation. Missing terminal
        # publication may wait; it still cannot authorize an incident.
        validation_pending = False
        if ('m12' in plan and plan.get('managed_lifecycle', {}).get('version') in ('m1-m2-managed-lifecycle-v1','m2-successor-managed-lifecycle-v1','m2-doc-managed-lifecycle-v1','m2-doc-recovery-managed-lifecycle-v1','m2-doc-completion-managed-lifecycle-v1')
                and len(item) == 3):
            from managed_lifecycle import VALIDATE
            import re
            reports = result.get('managed_operations', [])
            own_start = {r['correlation_id'] for r in reports
                         if r['phase'] == 'start' and r['resource_id'] == target and r['operation'] == a.START
                         and r['native_event_ids']}
            deployment = re.fullmatch(re.escape(vm.split('/providers/')[0]) +
                                     r'/providers/microsoft.resources/deployments/[a-z0-9_.()-]+', item[0])
            validation_pending = deployment is not None and item[1] == VALIDATE and item[2] in own_start and any(
                r['phase'] == 'start' and r['complete'] is False and r['native_event_ids'] and
                (r['resource_id'], r['operation'], r['correlation_id']) == tuple(item) for r in reports)
        update_pending = ('update_operation_accounting' in plan and item and
                          item[0]=='update-terminal-publication-pending' and
                          item in result.get('update_operation_accounting',{}).get('pending',[]))
        recovery_pending=(plan.get('task_budget',{}).get('version') in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1')
            and item and item[0] in ('repair-unpublished','repair-terminal-publication','repair-child-terminal','repair-policy-proof')
            and item in result.get('recovery_access',{}).get('pending',[]))
        p.need(update_pending or recovery_pending or item in (['unpublished-own-start'],['unpublished-own-vmss-write'],['credential-terminal-publication-pending']) or
               (len(item)==3 and (item[0],item[1]) in
                ((target,a.START),(vm,a.VMSS+'/write'))) or validation_pending,
               'startup pending effect is not publication-only')
    return bool(result['pending'])


def observed_hashes(campaign):
    """Continuity only, including records in a failed pass; never exemptions."""
    hashes={}
    roots=list((campaign/'startup-publication').glob('initial'))+list((campaign/'startup-publication').glob('poll-*'))
    roots.append(campaign/'prospective-startup')
    for root in roots:
        for label in ('activity','node-activity'):
            path=root/(label+'.json')
            if not path.exists():continue
            p.need(not path.is_symlink(),'publication observation symlink')
            for page in json.loads(path.read_bytes())['pages']:
                for event in page['body']['value']:
                    key=event['eventDataId'];h=p.digest(event)
                    p.need(key not in hashes or hashes[key]==h,'changed observed publication event')
                    hashes[key]=h
    return hashes


def evaluate(plan,campaign,root,state_root,previous):
    v.current_state(plan,lambda n:read(state_root,n),'Running')
    reader=lambda n:read(root if n in ('activity','node-activity') else state_root,n)
    baseline=checked(campaign,'prospective-baseline.json')
    result=v.activity(plan,reader,read(root,'evaluation-time')['epoch'],
        transitions=[transition(plan,campaign,'start')],prior=baseline['activity']['event_hashes'],
        allow_pending=True,credential=credential_evidence(plan,campaign),credential_required=True)
    p.need(all(result['event_hashes'].get(k)==h for k,h in previous.items()),
           'lost/changed publication-wait evidence')
    pending_only(plan,result)
    return result


class BoundedCollector(Collector):
    def __init__(self,plan,root,campaign,*,extra=True):
        super().__init__(plan,root)
        self.campaign=campaign;self.extra=extra
        left=contract(plan)['startup_seconds']-age(campaign)
        if left<=1:raise PublicationTimeout('original startup deadline exhausted')
        self.deadline=time.monotonic()+min(170,left)

    def request(self,label,args,optional=False):
        if age(self.campaign)>=2700:raise PublicationTimeout('original startup deadline exhausted')
        from scoped_reads import check
        p.need(not optional,'publication collector read shape');check(self.plan,label,args)
        if self.extra:
            root=self.campaign/'startup-publication'/'calls'
            index=len(list(root.glob('call-*.json')))
            if index>=100:raise PublicationTimeout('additional startup read budget exhausted')
            # Reserved before dispatch, including failed invocations/pagination.
            save(root/('call-%03d.json'%(index+1)),{'sequence':index+1,
                'pass':str(self.root),'label':label,'command':args,'age':age(self.campaign)})
        return super().request(label,args,optional)


def collect(plan,campaign,root,previous,*,full,extra,slot):
    root.mkdir(mode=0o700)
    save(root/'intent.json',{'age':age(campaign),'slot':slot,'full':full,'extra':extra})
    c=BoundedCollector(plan,root,campaign,extra=extra)
    from m12_audit import completion
    if completion(plan):
        from m2_completion_capture import prepare
        prepare(plan, root, 'publication', time.time() + max(0,c.deadline-time.monotonic()))
    if full:collect_common(c,plan['activity_anchor_epoch'])
    else:
        for label,group in zip(('activity','node-activity'),p.GROUPS):
            c.activity(label,group,plan['activity_anchor_epoch'])
    state_root=root if full else campaign/'startup-publication'/'initial'
    if completion(plan):
        from m2_completion_capture import finish
        finish(plan, root, lambda n:read(root if n in ('activity','node-activity') else state_root,n))
    elif plan.get('task_budget',{}).get('version')=='m2-doc-recovery-task-budget-v1':
        from m2_recovery_policy_capture import collect as collect_policy
        collect_policy(plan,campaign,root,lambda n:read(root if n in ('activity','node-activity') else state_root,n),
                       time.time()+max(0,c.deadline-time.monotonic()))
    save(root/'evaluation-time.json',{'epoch':time.time(),'age':age(campaign)})
    result=evaluate(plan,campaign,root,state_root,previous)
    seal(root,'pass.json',{'activity':result,'state_root':str(state_root)})
    return result


def gate_b(plan,root):
    spec=importlib.util.spec_from_file_location('publication_gate_b',ROOT/'scripts/p4/preflight.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    actual=module.gate_b(plan,lambda n:read(root,n))
    p.need(actual==read(root,'gate-b'),'refreshed application Gate B differs')
    return actual


def verify(plan,campaign,*,complete=True,require_ready=True):
    """Independent replay of every observed pass and every additional CLI call."""
    contract(plan);base=campaign/'startup-publication'
    schedule=read(base,'schedule')
    p.need(schedule=={'anchor_sha256':p.sha((campaign/'clock-anchor.json').read_bytes()),
                     'candidate':plan['candidate'],'slots_seconds':list(range(60,2700,60)),
                     'deadline_seconds':2700,'additional_cli_reads':100},'publication schedule changed')
    roots=[base/'initial']+sorted(base.glob('poll-*'))
    final=campaign/'prospective-startup'
    if final.exists():roots.append(final)
    observed={};last_age=-1;slots=[];commands={}
    from m12_audit import completion
    for index,root in enumerate(roots):
        if completion(plan):
            from m2_completion_capture import verify as verify_supplement
            verify_supplement(plan, root)
        intent=read(root,'intent');stamp=read(root,'evaluation-time')
        p.need(last_age<=intent['age']<=stamp['age']<2700 and stamp['age']-intent['age']<=170,
               'publication pass clock/deadline')
        last_age=stamp['age']
        p.need(intent['full']==(index==0 or root==final) and intent['extra']==(index!=0),
               'publication pass allocation')
        if index and root!=final:
            slot=intent['slot'];p.need(slot in schedule['slots_seconds'] and slot not in slots and
                slot<=intent['age']<slot+60,'publication slot invalid/repeated/missed');slots.append(slot)
        row=checked(root,'pass.json');state_root=root if intent['full'] else base/'initial'
        p.need(row['state_root']==str(state_root),'publication state source changed')
        actual=evaluate(plan,campaign,root,state_root,observed)
        p.need(actual==row['activity'],'publication independent regrade differs')
        observed=actual['event_hashes']
        if index:
            for path in (root/'readiness-commands').glob('*.command.json'):
                label=path.name.removesuffix('.command.json')
                commands[(str(root),label)]=json.loads(path.read_bytes())
    calls=sorted((base/'calls').glob('call-*.json'));p.need(len(calls)<=100,'publication call ceiling')
    reservations={}
    for i,path in enumerate(calls,1):
        c=json.loads(path.read_bytes());key=(c['pass'],c['label'])
        p.need(c['sequence']==i and 0<=c['age']<2700 and key not in reservations,'publication call reservation')
        from scoped_reads import check
        check(plan,c['label'],c['command'])
        reservations[key]=c['command']
    p.need(commands==reservations,'publication command accounting differs')
    if complete:
        p.need(roots[-1]==final and actual['audit_complete'],'publication not complete')
        phase=checked(final,'phase.json')
        p.need(phase['activity']==actual and phase['state']==v.current_state(plan,lambda n:read(final,n),'Running'),
               'final startup evidence differs')
        application=gate_b(plan,final/'application')
        if require_ready:
            ready=checked(base,'ready.json')
            p.need(ready['candidate']==plan['candidate'] and ready['age']<2700 and
                   ready['final_phase_sha256']==p.sha((final/'phase.json').read_bytes()) and
                   ready['gate_b']==application,'publication ready binding')
    return {'event_hashes':observed,'additional_cli_reads':len(calls),'complete':complete}


def verify_timeout(plan,campaign):
    failure=read(campaign/'startup-publication','failure')
    p.need(failure['classification']=='publication_timeout' and failure['campaign']==str(campaign),
           'replacement requires publication exhaustion')
    # Failed/interrupted collector evidence is retained. Regrade the last full
    # completed pass, including all invalid records if any, before replacement.
    roots=[campaign/'startup-publication'/'initial']+sorted((campaign/'startup-publication').glob('poll-*'))
    previous={};had_pending=False
    if (campaign/'prospective-startup').exists():roots.append(campaign/'prospective-startup')
    for root in roots:
        if not (root/'pass.json').exists():
            p.need(not list((root/'readiness-commands').glob('*.command.json')),'ungraded partial publication evidence')
            continue
        row=checked(root,'pass.json')
        actual=evaluate(plan,campaign,root,pathlib.Path(row['state_root']),previous)
        p.need(actual==row['activity'],'timeout publication evidence differs');previous=actual['event_hashes']
        had_pending=had_pending or pending_only(plan,actual)
    p.need(previous and had_pending,
           'timeout lacks otherwise valid publication evidence')
    p.need(failure['age']>=2640 or failure['reserved_reads']>=100 or
           (failure['reason']=='insufficient budget for final qualification' and failure['reserved_reads']>80),
           'publication exhaustion not established')
    return failure


def run(plan,campaign,refresh):
    contract(plan);base=campaign/'startup-publication';base.mkdir(mode=0o700)
    (base/'calls').mkdir()
    save(base/'schedule.json',{'anchor_sha256':p.sha((campaign/'clock-anchor.json').read_bytes()),
        'candidate':plan['candidate'],'slots_seconds':list(range(60,2700,60)),
        'deadline_seconds':2700,'additional_cli_reads':100})
    try:
        result=collect(plan,campaign,base/'initial',{},full=True,extra=False,slot=None)
        while not result['audit_complete']:
            if len(list((base/'calls').glob('call-*.json')))>80:
                raise PublicationTimeout('insufficient budget for final qualification')
            current=age(campaign)
            slot=(int(current)//60+1)*60
            if slot>=2700:raise PublicationTimeout('original startup deadline exhausted')
            pause(max(0,slot-current))
            result=collect(plan,campaign,base/('poll-%04d'%slot),result['event_hashes'],full=False,extra=True,slot=slot)
        # Reserve room for a full final management pass. Pagination counts too.
        if len(list((base/'calls').glob('call-*.json')))>82:
            raise PublicationTimeout('insufficient budget for final qualification')
        final=campaign/'prospective-startup'
        result=collect(plan,campaign,final,result['event_hashes'],full=True,extra=True,slot=None)
        p.need(result['audit_complete'],'new pending operation at final qualification')
        p.need(refresh(2700-age(campaign))==0,'fresh application Gate B failed')
        p.need(age(campaign)<2700,'final startup qualification deadline')
        state=v.current_state(plan,lambda n:read(final,n),'Running')
        seal(final,'phase.json',{'candidate':plan['candidate'],'phase':'startup','state':state,
             'activity':result,'evaluated':read(final,'evaluation-time')['epoch']})
        independently_verified=verify(plan,campaign,require_ready=False)
        if age(campaign)>=2700:raise PublicationTimeout('original startup deadline exhausted')
        seal(base,'ready.json',{'candidate':plan['candidate'],'age':age(campaign),
             'gate_b':gate_b(plan,final/'application'),'final_phase_sha256':p.sha((final/'phase.json').read_bytes())})
        return independently_verified
    except BaseException as exc:
        save(base/'failure.json',{'classification':'publication_timeout' if isinstance(exc,PublicationTimeout) else 'invalid_or_failed_startup',
             'campaign':str(campaign),'reason':str(exc),'age':age(campaign),
             'reserved_reads':len(list((base/'calls').glob('call-*.json')))})
        raise
