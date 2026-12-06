"""Task-wide finite read-only reconciliation of the latest predecessor stop.

The caller owns the existing operation/live leases and supplies frozen inputs.
This path cannot start, stop, obtain credentials, or admit an experiment.
"""
import json
import os
import pathlib
import shutil
import time
import readiness_policy as p
from collect_readiness import Collector,collect_common
from recovery_stop import save
from prospective_io import seal,read
from operational_handoff import verify


def limits(plan):
    value={'authority':plan['managed_lifecycle']['authority'],'windows':2,'seconds_per_window':1500,
           'total_reads':80,'per_command_seconds':30,'per_pass_seconds':170}
    if plan.get('handoff_budget_policy')=='m2-successor-handoff-budget-v1':
        from m2_successor_contract import task_contract
        task_contract(plan)
        value.update(version='m2-successor-handoff-budget-v1',windows=8,total_reads=320,
                     maximum_activations=4,full_pass_reserve=58,pooled=True)
    if plan.get('handoff_budget_policy')=='m1-m2-handoff-budget-v2':
        p.need(plan['m12']['policy']['version']=='m1-m2-budget-v2','amended handoff authority')
        value.update(version='m1-m2-handoff-budget-v2',windows=16,total_reads=640,
                     windows_per_activation=2,reads_per_activation=80,maximum_activations=8,
                     prior_inventory=plan['prior_handoff_budget'])
    if plan.get('handoff_budget_policy')=='m1-m2-handoff-budget-v1':
        p.need(plan['managed_lifecycle']['version']=='m1-m2-managed-lifecycle-v1','M1/M2 handoff authority')
        value.update(version='m1-m2-handoff-budget-v1',windows=6,total_reads=240,
                     windows_per_activation=2,reads_per_activation=80,maximum_activations=3,
                     prior_inventory=plan['prior_handoff_budget'])
    if plan.get('handoff_budget_policy')=='p7-handoff-budget-v1':
        p.need(plan['managed_lifecycle']['version']=='p7-managed-lifecycle-v1','P7 handoff authority')
        value.update(version='p7-handoff-budget-v1',windows=6,total_reads=240,
                     windows_per_activation=2,reads_per_activation=80,maximum_activations=3,
                     retired_predecessor=plan['task_budget']['predecessor'])
    if plan['managed_lifecycle']['version']=='p5-managed-lifecycle-v5':
        value.update(version='p5-handoff-budget-v2',windows=8,total_reads=320,
                     windows_per_activation=2,reads_per_activation=80,maximum_activations=4)
    if plan.get('handoff_budget_policy')=='shared-a-handoff-budget-v2':
        p.need(plan['managed_lifecycle']['version']=='shared-a-managed-lifecycle-v2',
               'research handoff authority')
        value.update(version='shared-a-handoff-budget-v2',windows=6,total_reads=240,
                     windows_per_activation=2,reads_per_activation=80,maximum_activations=3,
                     prior_inventory=plan['prior_handoff_budget'])
    if plan.get('handoff_budget_policy')=='shared-a-handoff-budget-v3':
        p.need(plan['managed_lifecycle']['version']=='shared-a-managed-lifecycle-v3','recovery handoff authority')
        value.update(version='shared-a-handoff-budget-v3',windows=8,total_reads=320,
                     windows_per_activation=2,reads_per_activation=80,maximum_activations=4,
                     retired_predecessor=plan['task_budget']['predecessor'])
    return value


def carried(plan):
    """Carry the exact exhausted initial ledger; never reset its reads/windows."""
    if plan.get('handoff_budget_policy') not in ('shared-a-handoff-budget-v2','m1-m2-handoff-budget-v1','m1-m2-handoff-budget-v2'):return [],[]
    from operational_handoff import bound
    record=json.loads(bound({'prior':plan['prior_handoff_budget']},'prior').read_bytes())
    root=pathlib.Path(record['root'])
    p.need(root.is_absolute() and not root.is_symlink() and root.stat().st_uid==os.getuid()
           and not root.stat().st_mode&0o077,'carried handoff ownership')
    actual={str(f.relative_to(root)):p.sha(f.read_bytes()) for f in root.rglob('*') if f.is_file()}
    p.need(not any(f.is_symlink() for f in root.rglob('*')) and actual==record['files'],
           'carried handoff ledger changed')
    if plan.get('handoff_budget_policy') in ('m1-m2-handoff-budget-v1','m1-m2-handoff-budget-v2'):
        contract=read(root,'contract')
        p.need(contract['version']=='m1-m2-read-only-entry-v1' and
               (contract['stage_windows_ceiling'],contract['stage_reads_ceiling'],
                contract['version_windows_ceiling'],contract['version_reads_ceiling'],
                contract['window_seconds'],contract['command_seconds'])==(6,240,2,80,1500,30),
               'carried M1/M2 entry contract')
        windows=[json.loads(f.read_bytes()) for f in sorted(root.glob('window-*.json'))]
        p.need(all(x['consumed'] is True and x['version_allocation']==1 for x in windows),'entry version allocation')
        calls=[json.loads(f.read_bytes()) for f in sorted((root/'calls').glob('call-*.json'))]
        p.need(1<=len(windows)<=2 and len(calls)<=80,'carried entry bounds')
        return [x|{'activation':1} for x in windows],calls
    expected={'authority':plan['managed_lifecycle']['authority'],'windows':2,'seconds_per_window':1500,
              'total_reads':80,'per_command_seconds':30,'per_pass_seconds':170}
    p.need(read(root,'contract')==expected,'carried initial handoff contract')
    windows=[json.loads(f.read_bytes())|{'activation':1} for f in sorted(root.glob('window-*.json'))]
    calls=[json.loads(f.read_bytes()) for f in sorted((root/'calls').glob('call-*.json'))]
    p.need(1<=len(windows)<=2 and len(calls)<=80,'carried initial handoff bounds')
    return windows,calls


def reservations(plan,root):
    windows,calls=carried(plan)
    # The amended stage permits sixteen windows. Lexical order puts window-10
    # before window-2 and falsely rejects the preserved activation sequence.
    import re
    numbered=[]
    for path in root.glob('window-*.json'):
        match=re.fullmatch(r'window-([1-9][0-9]*)\.json',path.name)
        p.need(match is not None,'handoff window ordinal filename')
        numbered.append((int(match[1]),path))
    numbered.sort()
    p.need([n for n,_ in numbered]==list(range(len(windows)+1,len(windows)+len(numbered)+1)),
           'missing/repeated handoff window ordinal')
    windows += [json.loads(x.read_bytes()) for _,x in numbered]
    calls += [json.loads(x.read_bytes()) for x in sorted((root/'calls').glob('call-*.json'))]
    return windows,calls


def available(plan,root):
    windows,calls=reservations(plan,root);rule=limits(plan)
    if rule.get('version') and not rule.get('pooled'):
        selected={x['root'] for x in windows if x['activation']==plan['task_activation']}
        used=sum(str(pathlib.Path(x['root']).parent) in selected for x in calls)
        from m12_handoff_amendment import personal
        return min(rule['total_reads']-len(calls),personal(plan,root,plan['task_activation'])[1]-used)
    return rule['total_reads']-len(calls)


def verify_budget(plan):
    if plan.get('task_budget',{}).get('version')=='m2-doc-completion-task-budget-v1':
        from reliops.experiments.m2_completion_reads import verify
        from reliops.experiments.m12_stage import Stage
        stage = Stage(plan['m12']['stage_ledger'])
        try:
            stage.policy(historical=True)
            return verify(stage.events)
        finally:stage.close()
    if plan.get('task_budget',{}).get('version')=='m2-doc-recovery-task-budget-v1':
        from m2_recovery_entry import verify_budget as recovery_budget
        return recovery_budget(plan)
    """Independent finite accounting; old task-wide policy remains reproducible."""
    if plan.get('handoff_budget_policy')=='m2-doc-preliminary-entry-v1':
        from m2_doc_entry import verify_budget as documented
        return documented(plan)
    root=pathlib.Path(plan['handoff_budget']);rule=limits(plan)
    p.need(root.is_absolute() and not root.is_symlink() and root.stat().st_uid==os.getuid() and
           not root.stat().st_mode&0o077,'handoff budget ownership')
    p.need(read(root,'contract')==rule,'handoff budget contract')
    windows,calls=reservations(plan,root)
    p.need((0 if rule.get('version') else 1)<=len(windows)<=rule['windows'],'handoff window count')
    roots=[pathlib.Path(x['root']) for x in windows]
    p.need(len(roots)==len(set(roots)),'reused handoff window')
    p.need(len(calls)<=rule['total_reads'],'handoff call ceiling')
    if rule.get('version'):
        p.need(type(plan['task_activation']) is int and 1<=plan['task_activation']<=rule['maximum_activations'],'handoff activation')
        p.need(all(type(x.get('activation')) is int and 1<=x['activation']<=plan['task_activation'] for x in windows),
               'handoff window activation identity')
        p.need([x['activation'] for x in windows]==sorted(x['activation'] for x in windows),'handoff activation order')
        for activation in (() if rule.get('pooled') else range(1,rule['maximum_activations']+1)):
            selected={x['root'] for x in windows if x['activation']==activation}
            from m12_handoff_amendment import personal
            max_windows,max_reads=personal(plan,root,activation)
            p.need(len(selected)<=max_windows and sum(str(pathlib.Path(x['root']).parent) in selected for x in calls)<=max_reads,
                   'handoff per-activation limit')
    keys=set()
    from scoped_reads import check
    for i,c in enumerate(calls,1):
        out=pathlib.Path(c['root']);key=(str(out),c['label'])
        p.need(c['sequence']==i and 0<=c['age']<1500 and out.parent in roots and key not in keys,'handoff reservation identity/time')
        check(plan,c['label'],c['command']);keys.add(key)
        command=out/'readiness-commands'/(c['label']+'.command.json')
        if command.exists():p.need(json.loads(command.read_bytes())==c['command'],'handoff command differs')
    actual={(str(x.parent.parent),x.name.removesuffix('.command.json')) for window in roots
            for x in window.glob('pass-*/readiness-commands/*.command.json')}
    p.need(actual<=keys,'unreserved handoff invocation')
    return {'windows':len(windows),'reserved_cli_reads':len(calls),'dispatched_cli_reads':len(actual)}


def pending_stop(result):
    p.need(result['state_valid'] and not result['errors'],'handoff has non-publication failure')
    a=p.activity_module()
    for item in result['activity']['pending']:
        p.need(item==['unpublished-own-stop'] or
               (len(item)==3 and item[1] in (a.STOP,a.DELETE_INSTANCES,a.LB_WRITE) and
                any(x['resource_id']==item[0] and x['operation']==item[1] and x['correlation_id']==item[2] and
                    x['phase']=='stop' for x in result['activity']['managed_operations'])),
               'handoff pending effect is not predecessor stop publication')


class BoundedCollector(Collector):
    def __init__(self,plan,root,budget,anchor):
        super().__init__(plan,root);self.budget=budget;self.anchor=anchor
        from supervisor import clock_module,elapsed
        self.elapsed=lambda:elapsed(anchor,clock_module.sample())
        p.need(self.elapsed()<1500,'handoff waiting window exhausted')
        self.deadline=time.monotonic()+min(170,1500-self.elapsed())

    def request(self,label,args,optional=False):
        _,calls=reservations(self.plan,self.budget)
        p.need(available(self.plan,self.budget)>0 and self.elapsed()<1500,'task handoff read/time budget exhausted')
        from scoped_reads import check
        p.need(not optional,'handoff read shape');check(self.plan,label,args)
        save(self.budget/'calls'/('call-%03d.json'%(len(calls)+1)),
             {'sequence':len(calls)+1,'root':str(self.root),'label':label,'command':args,'age':self.elapsed()})
        return super().request(label,args,optional)


def run(plan,template,budget,root,authority):
    from supervisor import clock_module,elapsed
    budget=pathlib.Path(budget);root=pathlib.Path(root)
    if not budget.exists():
        budget.mkdir(mode=0o700);(budget/'calls').mkdir()
        save(budget/'contract.json',limits(plan))
    p.need(authority==plan['managed_lifecycle']['authority'] and read(budget,'contract')==limits(plan),'handoff task authority changed')
    windows,_=reservations(plan,budget);p.need(len(windows)<limits(plan)['windows'],'handoff waiting windows exhausted')
    if limits(plan).get('version'):
        verify_budget(plan)
        if limits(plan).get('pooled'):
            p.need(available(plan,budget)>=limits(plan)['full_pass_reserve'], 'handoff complete-pass reserve exhausted')
        else:
            from m12_handoff_amendment import personal
            p.need(sum(x['activation']==plan['task_activation'] for x in windows)<personal(plan,budget,plan['task_activation'])[0] and available(plan,budget)>=18,
                   'handoff activation window/read reserve exhausted')
    root.mkdir(mode=0o700);anchor=clock_module.sample()
    save(budget/('window-%d.json'%(len(windows)+1)),{'root':str(root),'anchor':anchor,
         'plan_sha256':p.digest(plan),'template_sha256':p.digest(template),
         **({'activation':plan['task_activation']} if limits(plan).get('version') else {})})
    observed={};initial=None;full=True;index=0
    while True:
        out=root/('pass-%02d'%index);out.mkdir(mode=0o700)
        c=BoundedCollector(plan,out,budget,anchor)
        if full:collect_common(c,plan['activity_anchor_epoch'])
        else:
            for label,group in zip(('activity','node-activity'),p.GROUPS):c.activity(label,group,plan['activity_anchor_epoch'])
            # Explicitly retained state from the first full pass; never claimed
            # as a new observation. Completion always requires another full pass.
            for path in initial.glob('*.json'):
                if path.name not in ('activity.json','node-activity.json','capture.json'):
                    shutil.copyfile(path,out/path.name)
        seal(out,'capture.json',{'version':'p5-operational-capture-v2','evaluated':time.time(),
            'full':full,'cached_state_source':None if full else str(initial),'experimental_gate':False,
            'window_age':elapsed(anchor,clock_module.sample())})
        manifest=template|{'collection_receipt':{'path':str(out/'capture.json'),'sha256':p.sha((out/'capture.json').read_bytes())}}
        save(out/'manifest.json',manifest)
        result=verify(manifest,allow_pending=True);save(out/'regrade.json',result)
        pending_stop(result)
        p.need(all(result['activity']['event_hashes'].get(k)==h for k,h in observed.items()),'handoff waiting event continuity')
        observed=result['activity']['event_hashes']
        if result['eligible'] and full:return manifest,result
        if initial is None:initial=out
        full=result['eligible']
        remaining=available(plan,budget)
        reserve=(limits(plan)['full_pass_reserve']+(0 if full else 40)) if limits(plan).get('pooled') else (18 if full else 20)
        p.need(remaining>=reserve,'handoff final-refresh reserve exhausted')
        age=elapsed(anchor,clock_module.sample())
        if not full:
            slot=(int(age)//60+1)*60;p.need(slot<1500,'handoff waiting deadline')
            time.sleep(max(0,slot-age))
        index+=1
