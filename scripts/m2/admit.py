#!/usr/bin/env python3
"""Independent read-only P5 admission. No cloud, provider, or ledger mutation."""
import argparse
import importlib.util
import pathlib
from reliops.gateway.contract import decode, digest, encode
from reliops.environment.shared_a_campaign import initial_m2 as initial, advance
from reliops.environment.p6_reset import verify_reset
from reliops.environment.p4_ledger import validate_chain

ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('p5_admission_attempt',ROOT/'scripts/m2/attempt.py')
attempt=importlib.util.module_from_spec(spec); spec.loader.exec_module(attempt)


def read(root,name): return decode((root/name).read_bytes())
def need(value,message):
    if not value: raise ValueError(message)


def verify_inputs(plan, activation):
    from m12_plan import bound
    approved=bound({'path':activation['plan'],'sha256':activation['plan_sha256']})
    need(decode(approved.read_bytes())==plan,'M2 admission plan differs from activated bytes')
    from m2_plan import validate_bindings
    validate_bindings(plan,historical=True)
    if 'engineering_successor' in plan.get('m2_doc',{}):
        from m2_doc_cleanup import verify_cleanup
        verify_cleanup(plan,pathlib.Path(plan['campaign_paths'][0]))
    if 'm2_engineering_replacement' in plan:
        from reliops.experiments.m12_stage import Stage
        from m2_prestartup_successor import admission_entry
        stage=Stage(plan['m12']['stage_ledger'])
        try:admission_entry(plan,activation,stage)
        finally:stage.close()


def aggregate(batch,candidate,owner,plan=None,*,partial=False):
    paths=sorted(pathlib.Path(batch).glob('event-*.json'))
    audit=bool(paths and decode(paths[0].read_bytes())['state'].get('audit_version'))
    if audit:
        need(plan is not None and plan['candidate']==candidate and plan['owner']==owner and plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'),'prospective independent approved plan required')
        import sys
        sys.path.insert(0,str(ROOT/'scripts/p5'))
        spec=importlib.util.spec_from_file_location('shared_admit_audit',ROOT/'scripts/m2/campaign_audit.py')
        audit_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit_module)
        audit_initial,audit_advance=audit_module.for_plan(plan)
        state=audit_initial(candidate,owner,True);reducer=audit_advance
    else:state=initial(candidate,owner);reducer=advance
    previous='0'*64; events=[]
    for path in sorted(pathlib.Path(batch).glob('event-*.json')):
        event=decode(path.read_bytes()); unsigned={k:v for k,v in event.items() if k!='sha256'}
        need(event['sequence']==len(events)+1 and event['previous']==previous and digest(unsigned)==event['sha256'],'campaign journal corrupt')
        state=reducer(state,event['action'],clock=event['clock'],**event['data'])
        need(state==event['state'],'campaign replay differs')
        previous=event['sha256']; events.append(event)
    need((1<=len(state['attempts'])<=12 if partial else len(state['attempts'])==12) and not state['closed'] and not state['pending_reset'],'failed/incomplete attempt accounting')
    need(all(c['shutdown_verified'] for c in state['campaigns']) and all(w['cleaned'] for w in state['witnesses']),'shutdown/witness incomplete')
    need(plan is not None and 'm2' in plan and 'task_budget' in plan,'M2 independent production plan required')
    if plan and 'task_budget' in plan:
        from task_budget import audit as task_audit,state as task_state
        task_audit(plan)
        task,_=task_state(plan)
        activation,=[x for x in task['activations'] if x['batch']==str(batch)]
        need(activation['candidate']==candidate and len([x for x in task['starts'] if x['activation']==activation['ordinal'] and (plan['task_budget']['version'] not in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1') or x['campaign'] in plan['campaign_paths'])])==len(state['campaigns']),'task/campaign accounting differs')
        verify_inputs(plan,activation)
    entries=state['attempts']+state['witnesses']; roots=[pathlib.Path(e['root']) for e in entries]
    prior_activity=None
    if plan['task_budget']['version'] in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_entry import prior_lifecycle
        prior_activity=prior_lifecycle(plan)[1]
    for index,campaign in enumerate(state['campaigns'],1):
        campaign_roots={pathlib.Path(e['root']).parent for e in entries if e['campaign']==index}
        need(len(campaign_roots)==1,'ambiguous campaign evidence root')
        campaign_root=campaign_roots.pop()
        evidence=campaign.get('shutdown_evidence')
        need(isinstance(evidence,dict) and (len(evidence)>3 if audit else len(evidence)==3),'shutdown receipts absent')
        if audit:
            from prospective_stop import verify_power
            from prospective_io import checked
            need(verify_power(campaign_root)==evidence,'power evidence substituted')
            need(campaign.get('audit_status')=='finalized','audit pending/expired')
            for name,h in campaign['audit_evidence'].items():
                path=pathlib.Path(name)
                need(path.is_relative_to(campaign_root) and not path.is_symlink() and digest(path.read_bytes())==h,'audit evidence changed')
                if path.name=='audit.json':checked(path.parent,'audit.json')
            checked(campaign_root/'prospective-terminal','phase.json')
            from prospective_io import regrade_campaign
            prior_activity=regrade_campaign(plan,campaign_root,campaign,prior=prior_activity)['event_hashes']
        for name,sha in evidence.items():
            path=pathlib.Path(name)
            need(path.is_relative_to(campaign_root) and not path.is_symlink() and digest(path.read_bytes())==sha,'shutdown receipt altered')
        aks_paths=[pathlib.Path(n) for n in evidence if n.endswith('/independent-aks.json')]
        vmss_paths=[pathlib.Path(n) for n in evidence if n.endswith('/independent-vmss.json')]
        need(len(aks_paths)==len(vmss_paths)==1,'shutdown readbacks missing')
        aks=decode(aks_paths[0].read_bytes());vmss=decode(vmss_paths[0].read_bytes())
        need(aks['name']=='withheld-cluster-name.invalid' and aks['powerState']['code']=='Stopped' and aks['provisioningState']=='Succeeded' and
             len(vmss)==1 and vmss[0]['sku']['capacity']==0,'independent shutdown failed')

    identities=[read(r,'identity.json') for r in roots]
    need(all(i['candidate']==candidate and i['owner']==owner for i in identities),'candidate/owner changed')
    for key in ('namespace','episode_id','initialization_id'):
        need(len({i[key] for i in identities})==len(roots),'reused identity')
    tokens=set(); capabilities=set(); observation_ids=set(); outcomes=[]
    for entry,root,identity in zip(entries,roots,identities):
        witness='cleaned' in entry
        outcome=attempt.classify_for_plan(plan,root,0,witness)
        need(outcome['classification']==('witness' if witness else 'valid'),'independent attempt disposition failed: '+outcome['reason'])
        phases=validate_chain([decode(x) for x in (root/'lifecycle.jsonl').read_bytes().splitlines()])
        current={e['data']['operation']['token'] for e in phases if e['event']=='app_intent'}
        binding=read(root,'binding.json'); cap=binding['capability_sha256']
        journal=[decode(x) for x in (root/'archived-audit/events.jsonl').read_bytes().splitlines()]
        observations={e['observation']['observation_id'] for e in journal if e['event']=='prepared'}
        need(not tokens&current and cap not in capabilities and not observations&observation_ids,'reused token/capability/history')
        tokens|=current; capabilities.add(cap); observation_ids|=observations
        if witness: continue
        need(plan is not None and read(root,'report.json')['task_ledger']==plan['shared_a']['task_ledger'],
             'episode task ledger substituted')
        if audit:
            from prospective_io import checked,read as management_read,transition,credential_evidence
            import prospective
            management=root/'management-gate-b';m=checked(management,'phase.json')
            start=checked(root.parent/'prospective-startup','phase.json')
            need(prospective.current_state(plan,lambda n:management_read(management,n),'Running')==m['state'],'incident state substituted')
            need(m['candidate']==candidate and m['state']['children']==start['state']['children'] and m['state']['network_sha256']==start['state']['network_sha256'],'incident management identity/membership')
            recomputed=prospective.activity(plan,lambda n:management_read(management,n),m['evaluated'],prior=start['activity']['event_hashes'],credential=credential_evidence(plan,root.parent))
            need(recomputed==m['activity'] and recomputed['audit_complete'],'incident management gate substituted')
        faults=[e for e in phases if e['event']=='fault_intent']; need(len(faults)==1,'fault dispatch accounting')
        if plan and plan.get('retired_setup_credentials'):
            denial=read(root,'retired-setup-denial.json')
            proofs=[e for e in phases if e['event']=='retired_setup_denied']
            need(len(proofs)==1 and proofs[0]['sequence']<faults[0]['sequence'] and
                 proofs[0]['data']['receipt_sha256']==digest((root/'retired-setup-denial.json').read_bytes()) and
                 denial['candidate']==candidate and denial['fresh_namespace']==identity['namespace'] and
                 [r['manifest_sha256'] for r in denial['results']]==[r['sha256'] for r in plan['retired_setup_credentials']] and
                 all(r['old_token_denied'] is True and r['http_status'] in (401,403) and
                     r['retrospective_reset_admission'] is False for r in denial['results']),
                 'retired setup denial missing or after fault')
        if plan and plan.get('development_reentry'):
            from development_reentry import verify
            verify(plan,root)
        path=faults[0]['data']['patch'][-1]['path']
        need((entry['mechanism']=='selector' and path=='/spec/selector') or
             (entry['mechanism']=='numeric' and path.startswith('/spec/ports/') and path.endswith('/targetPort')),'mechanism differs')
        successors=[]
        for next_entry,next_root in zip(entries,roots):
            proof_path=next_root/'pre-injection-reset.json'
            if proof_path.is_file():
                proof=decode(proof_path.read_bytes())
                if proof['previous_episode']==identity['episode_id']:
                    need(next_entry['campaign']==entry['campaign'],'reset clock parked across campaigns')
                    successors.append((next_root,proof))
        need(len(successors)==1,'missing or nonunique successor')
        successor,receipt=successors[0]; original=read(root,'reset-local.json')
        for key in ('clock_boot_id','reset_started_monotonic','reset_started_boottime'):
            need(original[key]==receipt['proof'][key],'reset clock replaced')
        proof=receipt['proof']; cross=read(successor,'cross-episode.json')
        empty=read(successor,'empty.json'); seed=read(successor,'seed-snapshot.json'); pre=read(successor,'healthy_preflight-response.json')
        proof=proof|cross|{'next_collections_empty':empty['complete'] and empty['counts']=={'users':0,'posts':0},
                          'next_seed_healthy':seed['complete'] and seed['counts']=={'users':3,'posts':3},
                          'next_preflight_healthy':pre['http_success'] and pre['user_post'] is not None and pre['user_post']==pre['home_post']}
        reset=verify_reset(proof); need(reset['passed'] and receipt['result']==verify_reset(receipt['proof']),'independent reset failed')
        from reliops.agent.accounting import Ledger as TraceLedger
        from reliops.evaluation.m2_trace import grade as treatment_grade
        from m2_plan import cells
        cell=cells(plan)[len(outcomes)]
        trace=TraceLedger(root/'model-transcript.jsonl')
        try:treatment=treatment_grade(binding,trace.events,cell['evidence_on'],cell['memory_utf8'].encode())
        finally:trace.close()
        outcomes.append({'treatment':treatment,'condition':entry['condition'],'mechanism':entry['mechanism'],'episode_id':identity['episode_id'],
                         'support':outcome['support'],'recovery':outcome['recovery'],'reset':reset})
    return matrix_accounting(state,plan,candidate,owner,outcomes,partial=partial)


def matrix_accounting(state,plan,candidate,owner,outcomes,*,partial=False):
    """Final accounting join after the independent per-episode measurements.

    Kept separate so real stage/model/reducer continuation can be exercised with
    explicitly synthetic external outcomes, without mocking accounting guards.
    The production aggregate above remains the sole complete admission entry.
    """
    need((1<=len(state['attempts'])<=12 if partial else len(state['attempts'])==12) and
         len(outcomes)==len(state['attempts']) and not state['closed'] and not state['pending_reset'],
         'failed/incomplete matrix accounting')
    need(all(c['shutdown_verified'] and c.get('audit_status')=='finalized' for c in state['campaigns']) and
         all(w['cleaned'] for w in state['witnesses']), 'matrix closeout incomplete')
    from reliops.agent.m2_accounting import M2Ledger as SharedLedger
    need(pathlib.Path(plan['shared_a']['task_ledger']).is_file(),'model ledger absent')
    accounting=SharedLedger(plan['shared_a']['task_ledger'])
    try:
        policy=accounting.policy()
        need(policy['approval']['candidate']==candidate and policy['approval']['owner']==owner and
             policy['approval']['price_sha256']==plan['shared_a']['price_sha256'],'model authority differs')
        intents=[e for e in accounting.events if e['event']=='direct_attempt_intent']
        from reliops.agent.m2_protocol import ORDER
        from m2_plan import cells
        need(len(intents)==len(state['attempts']) and [(e['cell_id'],e['namespace']) for e in intents]==
             [(c['cell_id'],c['namespace']) for c in cells(plan)][:len(intents)],'M2 model slot bindings differ')
        need(not accounting.pending(),'provider dispatch disposition unresolved')
        closed=[e for e in accounting.events if e['event']=='shared_episode_closed']
        need(len(closed)==len(state['attempts']) and all(e['disposition']=='valid' and e['reset_complete'] is True for e in closed),
             'model mechanism accounting incomplete')
        total=str(accounting.committed())
    finally:accounting.close()
    from reliops.experiments.m12_stage import Stage
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        stage.policy(historical=True)
        starts=[e for e in stage.events if e['event']=='m12_start']
        settled={e['campaign'] for e in stage.events if e['event']=='m12_running_settled'}
        need(all(e['campaign'] in settled for e in starts),'M2 unsettled running exposure')
        allocations=[e for e in stage.events if e['event']=='m12_cell' and e['candidate']==candidate]
        need(len(allocations)==len(state['attempts']) and [e['root'] for e in allocations]==[e['root'] for e in state['attempts']],
             'M2 stage allocations differ')
        stage_result={'starts':len(starts),'unsettled_starts':0,'allocated_cells':len(allocations)}
    finally:stage.close()
    need([(e['mechanism'],e['condition']) for e in state['attempts']]==list(ORDER)[:len(state['attempts'])],'M2 cell order differs')
    need(len({m for o in outcomes for m in o['treatment']['returned_models']})<=1,'M2 material returned model mismatch')
    return {'version':'m2-admission-v1','candidate':candidate,'data_collection_complete':len(state['attempts'])==12,'campaigns_complete':True,
            'shared_checkpoint':False,'source_memory_verified':True,'attempts':len(state['attempts']),
            'campaigns':len(state['campaigns']),'outcomes':outcomes,'model_commitment_upper_usd':total,'stage':stage_result,
            'billing':None,'independent_research_replication':False}



if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('batch',type=pathlib.Path);p.add_argument('--candidate',required=True);p.add_argument('--owner',required=True)
    p.add_argument('--plan',type=pathlib.Path)
    a=p.parse_args();print(encode(aggregate(a.batch,a.candidate,a.owner,decode(a.plan.read_bytes()) if a.plan else None)).decode())
