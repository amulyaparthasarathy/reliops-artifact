"""Late independent power observation and conservative interrupted exposure.

This reader cannot issue a stop, reopen a campaign, or make a timed proof pass.
Its input is a sealed, complete scoped collection, with original native receipts.
"""
import json
from pathlib import Path
from m12_plan import bound,need,digest

KIND='m2-doc-recovery-late-observation-v1'


def verify(plan,reference):
    from m2_recovery_contract import enabled,route
    from prospective_io import checked,read
    from recovery_stop import check_aks,check_vmss,check_inventory
    from task_budget import state
    import readiness_policy as p
    need(enabled(plan),'late observation outside recovery authority')
    r=json.loads(bound(reference).read_bytes());campaign=Path(r['campaign'])
    route(plan,campaign)
    need(r['version']==KIND and r['historical_proof_passed'] is False
         and r['historical_audit_passed'] is False and r['actual_shutdown_time'] is None
         and json.loads(bound(r['plan']).read_bytes())==plan,'late observation scope/binding')
    root=bound(r['collection']).parent;c=checked(root,'COLLECTION.json')
    need(c['collection_complete'] and c['authority']==plan['task_budget']['authority'],
         'late observation requires complete bounded collection')
    current,_=state(plan);start,=[x for x in current['starts'] if x['campaign']==str(campaign)]
    need(start['plan_sha256']==r['plan']['sha256'],'late startup plan binding')
    began=start['reserved_at'];stamp=campaign/'commands/start.start'
    if stamp.exists():began=min(began,p.epoch(stamp.read_text().strip()))
    need(read(root,'collection')['started']>=began,'late observation predates startup')
    account=read(root,'account');user=read(root,'user')
    need(account['id']==plan['subscription_id'] and account['tenantId']==plan['tenant_id']
         and p.sha(user['id'].encode())==plan['user_object_id_sha256'],'late observation foreign identity')
    for label in ('rg','node-rg'):
        group=read(root,label);expected=plan['group_inventory'][label]
        need(all(group.get(k)==expected.get(k) for k in ('id','location','tags')),'late observation foreign group')
    for label in ('resources','node-resources'):check_inventory(plan,label,read(root,label))
    need(check_aks(plan,read(root,'aks-before'))==('Stopped','Succeeded'),'late observation AKS not stopped')
    check_vmss(plan,read(root,'vmss'),True)
    ended=read(root,'collection')['finished']
    need(ended>=began and r['observed_stopped_at']==ended
         and r['running_seconds']==max(9000,ended-began),'late exposure must retain full reservation plus longer uncertainty')
    return r


def publish(plan,path,campaign,collection,output):
    from production_preactivation import save,ref
    from prospective_io import read
    import task_budget as task
    import readiness_policy as p
    current,_=task.state(plan);start,=[x for x in current['starts'] if x['campaign']==str(campaign)]
    began=start['reserved_at'];stamp=Path(campaign)/'commands/start.start'
    if stamp.exists():began=min(began,p.epoch(stamp.read_text().strip()))
    ended=read(bound(collection).parent,'collection')['finished']
    record={'version':KIND,'plan':ref(path),'campaign':str(campaign),'collection':collection,
            'historical_proof_passed':False,'historical_audit_passed':False,'actual_shutdown_time':None,
            'observed_stopped_at':ended,'running_seconds':max(9000,ended-began)}
    save(Path(output),record);verify(plan,ref(output))
    with task.locked(plan):
        current,_=task.state(plan);need(str(campaign) not in current['settlements'],'duplicate interrupted settlement')
        task.append(plan,'settle',{'campaign':str(campaign),'running_seconds':record['running_seconds'],
            'stopped_at':ended,'kind':KIND,'proof_path':str(output),'proof_sha256':ref(output)['sha256'],
            'historical_proof_passed':False,'historical_audit_passed':False,'actual_shutdown_time':None})
        from m12_plan import settle_stage
        settle_stage(plan,Path(campaign),record['running_seconds'],ended,Path(output),KIND)
    return record
