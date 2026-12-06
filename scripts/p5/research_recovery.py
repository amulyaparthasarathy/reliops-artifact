"""Prospective recovery authority over an immutable retired research predecessor."""
import json,pathlib
from decimal import Decimal
import readiness_policy as p
from operational_handoff import bound

VERSION='shared-a-task-budget-v3'

def predecessor(reference):
    record=json.loads(bound({'predecessor':reference},'predecessor').read_bytes())
    p.need(record['version']=='shared-a-retired-predecessor-v1','recovery predecessor version')
    receipt=json.loads(bound(record,'receipt').read_bytes())
    plan_path=bound(record,'plan');old=json.loads(plan_path.read_bytes())
    p.need(old['task_budget']['version']=='shared-a-task-budget-v2','recovery predecessor authority')
    from task_budget import audit,state
    accounting=audit(old);s,_=state(old)
    p.need(accounting['activations']==3 and accounting['additional_startups']==2 and
           accounting['cumulative_startups']==9 and accounting['remaining_startups']==4 and
           accounting['running_seconds']==record['prior_running_seconds']==receipt['cumulative_running_seconds'],
           'recovery predecessor counters/exposure')
    p.need(receipt['all_unused_shared_A_authority_ended'] is True and receipt['valid_A_outcomes']==0 and
           receipt['shared_checkpoint_created'] is False,'recovery predecessor not retired')
    # Verify every old authority/plan and batch/model terminal state, without
    # appending to or changing the old ledgers or inventing missing audit success.
    from reliops.agent.shared_a_accounting import SharedLedger
    from reliops.environment.shared_a_campaign import initial
    import importlib.util
    spec=importlib.util.spec_from_file_location('recovery_old_reducer',p.ROOT/'scripts/shared_a/campaign_audit.py')
    reducer=importlib.util.module_from_spec(spec);spec.loader.exec_module(reducer)
    for activation in s['activations']:
        path=pathlib.Path(activation['plan'])
        p.need(p.sha(path.read_bytes())==activation['plan_sha256'],'recovery old plan changed')
        old_batch=json.loads(path.read_bytes());current=reducer.initial(old_batch['candidate'],old_batch['owner'],True);last='0'*64
        for i,f in enumerate(sorted(pathlib.Path(old_batch['batch_root']).glob('event-*.json')),1):
            e=json.loads(f.read_bytes());body={k:v for k,v in e.items() if k!='sha256'}
            p.need(e['sequence']==i and e['previous']==last and p.digest(body)==e['sha256'],'recovery old batch integrity')
            current=reducer.advance(current,e['action'],clock=e['clock'],**e['data'])
            p.need(current==e['state'],'recovery old batch replay');last=e['sha256']
        p.need(current['closed'],'recovery old batch open')
        model=pathlib.Path(old_batch['shared_a']['task_ledger'])
        if model.exists():
            inventory=json.loads(bound(record,'inventory').read_bytes())
            p.need(p.sha(model.read_bytes())==inventory['files'][str(model.relative_to(record['root']))]['sha256'],
                   'retired model ledger changed')
            ledger=SharedLedger(model)
            try:p.need(not ledger.pending() and sum(e['event']=='shared_stop' for e in ledger.events)==1 and
                       not any(e['event']=='shared_complete' for e in ledger.events),'recovery old model authority')
            finally:ledger.close()
        else:p.need(not current['campaigns'],'missing used model ledger')
    # A sealed exact inventory pins the old task and cash histories. Its bytes
    # were fully checked on handoff preparation; relevant authority records are
    # checked again here on every contract use.
    inventory=json.loads(bound(record,'inventory').read_bytes())
    root=pathlib.Path(record['root'])
    required=[pathlib.Path(old['task_budget']['root'])]
    required += [pathlib.Path(a['batch']) for a in s['activations']]
    for directory in required:
        actual={str(f.relative_to(root)) for f in directory.rglob('*') if f.is_file()}
        expected={n for n in inventory['files'] if (root/n).is_relative_to(directory)}
        p.need(actual==expected,'retired ledger membership changed')
        for name in actual:p.need(p.sha((root/name).read_bytes())==inventory['files'][name]['sha256'],'retired ledger changed')
    cash=bound(record,'model_ledger');events=[json.loads(x) for x in cash.read_bytes().splitlines()];last='0'*64
    for i,e in enumerate(events,1):
        p.need(e['sequence']==i and e['previous']==last and p.digest({k:v for k,v in e.items() if k!='sha256'})==e['sha256'],'prior cash chain');last=e['sha256']
    settlements={e['invocation']:Decimal(e['gross_usd']) for e in events if e['event']=='research_model_settlement'}
    holds=[e for e in events if e['event']=='research_model_hold']
    committed=Decimal(events[0]['contract']['prior_model_commitment_usd'])+sum((settlements.get(e['invocation'],Decimal(e['reserved_usd'])) for e in holds),Decimal(0))
    p.need(len(holds)==4 and str(committed)==record['prior_model_commitment_usd']==receipt['model_accounting']['combined_model_commitment_usd'],
           'recovery prior model commitment')
    return record|{'verified_accounting':accounting,'prior_native_requests':len(holds)}

def contract(plan):
    c=plan['task_budget'];old=predecessor(c['predecessor'])
    p.need(c['version']==VERSION and
           (c['prior_activations'],c['prior_startups'],c['maximum_additional_startups'],c['maximum_activations'],c['maximum_replacements'])==(3,9,4,4,3) and
           c['prior_running_seconds']==old['prior_running_seconds'],'recovery authority limits')
    p.need(pathlib.Path(c['root']).is_absolute() and str(pathlib.Path(c['root']))!=str(pathlib.Path(old['root'])/'task-budget') and
           c['authority']==plan['managed_lifecycle']['authority'] and
           c['authority']['sha256']!=json.loads(bound(old,'plan').read_bytes())['task_budget']['authority']['sha256'],
           'recovery distinct prospective authority/root')
    p.need(plan['shared_a']['policy']['version']=='shared-a-budget-v2' and
           plan['shared_a']['research_budget']['prior_model_commitment_usd']==old['prior_model_commitment_usd'] and
           plan['shared_a']['research_budget']['prior_evidence_sha256']==c['predecessor']['sha256'] and
           plan['shared_a']['research_budget']['ledger']!=old['model_ledger']['path'],
           'recovery cash carryforward')
    return c


def constructor_failure(plan,entry,review):
    """Exact observed pre-client namespace rejection; never a reset receipt."""
    import re
    root=pathlib.Path(entry['root']);campaign=root.parent
    p.need(review['classification']=='constructor_namespace_rejection' and
           root.is_dir() and not root.is_symlink() and not list(root.iterdir()),
           'constructor failure has unexpected episode artifacts')
    index=next(i for i,e in enumerate(json.loads(sorted(pathlib.Path(plan['batch_root']).glob('event-*.json'))[-1].read_bytes())['state']['attempts']) if e['root']==str(root))
    p.need(not re.fullmatch(r'reliops-p4-[0-9a-f]{20}',plan['namespaces'][index]),'constructor failure namespace was compatible')
    error=campaign/(root.name+'.stderr');exit_file=campaign/(root.name+'.exit.json')
    p.need(p.sha(error.read_bytes())==review['stderr_sha256'] and json.loads(exit_file.read_bytes())==1 and
           error.read_text().endswith('ValueError: opaque P4 namespace required\n') and
           'in __init__' in error.read_text(),'constructor failure not demonstrated')
    command=json.loads((campaign/(root.name+'.command.json')).read_bytes())
    p.need(command[:3]==[plan['python'],'-B',str(p.ROOT/'scripts/shared_a/controller.py')] and
           all(command[command.index('--'+key)+1]==value for key,value in
               (('namespace',plan['namespaces'][index]),('output',str(root)),('candidate',plan['candidate']),('owner',plan['owner']))),
           'constructor failure command binding')
    source=p.ROOT/'scripts/p4/controller.py'
    p.need(p.sha(source.read_bytes())==plan['closure'][str(source)]['sha256'] and
           source.read_text().index("'opaque P4 namespace required'") < source.read_text().index('config.load_kube_config('),
           'constructor ordering/source differs')
    p.need(not any(json.loads(f.read_bytes())['action']=='inject' for f in pathlib.Path(plan['batch_root']).glob('event-*.json')),
           'constructor failure has fault intent')
    return {'present_containment_verified':True,'experimental_reset_admitted':False,'Kubernetes_client_initialized':False}
