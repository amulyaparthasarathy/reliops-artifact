"""Versioned read-only engineering eligibility; preserve original scientific outcomes."""
import json
import pathlib
import readiness_policy as p
from reliops.environment.p4_ledger import validate_chain
from reliops.environment.p4_reset import authorize_deletion
from operational_handoff import bound


def verify_failed_pre_fault(plan,state,record):
    p.need(state['closed'] and len(state['campaigns'])<=2 and not state['witnesses'] and
           not state['pending_reset'],'engineering predecessor not terminal/pre-fault')
    p.need(len(state['attempts'])<=1,'multiple research attempts cannot be replaced')
    # Terminal result replaces the reducer's earlier 'injected' disposition.
    # Inspect persisted intent history too; final state alone cannot prove absence.
    if 'batch_root' in plan:
        p.need(not any(json.loads(f.read_bytes())['action']=='inject'
                       for f in pathlib.Path(plan['batch_root']).glob('event-*.json')),
               'persisted fault intent cannot be replaced')
    retirement=json.loads(bound(record,'retirement').read_bytes()) if state['attempts'] else None
    for entry in state['attempts']:
        root=pathlib.Path(entry['root'])
        manifest=json.loads((root/'SHA256.json').read_bytes())
        files={str(f.relative_to(root)):p.sha(f.read_bytes()) for f in root.rglob('*') if f.is_file() and f!=root/'SHA256.json'}
        p.need(not any(f.is_symlink() for f in root.rglob('*')) and files==manifest,'failed preparation evidence changed')
        phases=validate_chain([json.loads(line) for line in (root/'lifecycle.jsonl').read_bytes().splitlines()])
        p.need(not any(e['event'] in ('fault_intent','client_start','credentials_revoked') for e in phases),
               'evaluated action or later lifecycle prohibits engineering replacement')
        report=json.loads((root/'failure-report.json').read_bytes())
        p.need(report.get('started') is False and not (root/'report.json').exists() and
               not (root/'scored-journal.jsonl').exists(),'evaluated outcome cannot be replaced')
        for event in phases:
            if event['event']=='app_intent':
                p.need(event['data']['operation']['phase']=='healthy_preflight','non-healthy application write')
            if event['event']=='app_response':
                r=event['data']['response'];p.need(r['write_attempted'] is True and r['write_uncertain'] is False,
                                                'uncertain healthy fixture write')
        reset=json.loads((root/'reset-local.json').read_bytes())
        p.need(all(reset.get(k) is True for k in ('namespace_absent','old_pods_absent','grants_absent','processes_gone','no_pvc_or_host_state')),
               'engineering cleanup ownership/exposure unresolved')
        deletion,=[e['data'] for e in phases if e['event']=='namespace_delete_intent']
        identity=json.loads((root/'identity.json').read_bytes())
        ns=json.loads(sorted(root.glob('*-get-namespace.stdout'))[-1].read_bytes())
        inventories=sorted(root.glob('*-get-deployments-replicasets-pods-services-endpoints-endpointslices-configmaps-secrets-serviceaccounts-roles-rolebindings-networkpolicies-persistentvolumeclaims.stdout'))
        inventory=json.loads(inventories[-1].read_bytes())['items']
        p.need(authorize_deletion(ns,identity['owner'],identity['session'],deletion['uid'],inventory,deletion['owned'])==deletion['namespace'],
               'engineering namespace UID authorization')
        for label in ('namespace-deleted','old-pods-absent'):
            receipt,=root.glob('*-'+label+'.result.json')
            p.need(json.loads(receipt.read_bytes())['returncode']==0,'engineering cleanup readback failed')
        pods,=root.glob('*-old-pods-absent.stdout')
        old_pods={r['metadata']['uid'] for r in inventory if r['kind']=='Pod'}
        p.need(not any(r['metadata']['uid'] in old_pods or r['metadata']['namespace']==deletion['namespace']
                       for r in json.loads(pods.read_bytes())['items']),'old fixture pods remain')
        export,=root.glob('*-fixture-state-export.result.json')
        p.need(json.loads(export.read_bytes())['returncode']==0 and (root/'fixture-state.tar.gz').read_bytes()==
               export.with_name(export.name.replace('.result.json','.stdout')).read_bytes(),'engineering fixture export incomplete')
        evidence=retirement['attempts'][str(root)]
        p.need(evidence['terminal_inventory_sha256']==p.sha((root/'SHA256.json').read_bytes()) and
               evidence['ownership_cleanup_verified'] is True and evidence['no_active_sessions'] is True and
               evidence['no_security_or_foreign_effect'] is True,'retirement review binding')
        for active in root.rglob('runtime'):
            if not active.is_dir():continue
            # An explicitly retired predecessor may preserve immutable private
            # forensic copies. They must be nonwritable and never used as mounts.
            records=evidence['restricted_roots'];p.need(str(active) in records,'active credential root remains')
            for f in (active,*active.rglob('*')):
                p.need(not f.is_symlink() and not f.stat().st_mode&0o222 and not f.stat().st_mode&0o077,
                       'quarantined runtime permissions')
        p.need(evidence['old_token_denial'] in ('verified','deferred_to_fresh_pre_fault_api'),
               'retired access disposition missing')
    return {'eligible_pre_fault_engineering':True,'failed_attempts_retained':len(state['attempts']),
            'experimental_admission':False}


def verify_closed_development(plan,state,record):
    """Present containment for a closed development batch, not old reset success.

    Faults and adverse grades remain recorded. Technical attribution/qualification
    is checked separately at new activation; safety is never inferred from it.
    """
    p.need(state['closed'] and 0<=len(state['campaigns'])<=2 and len(state['attempts'])<=4 and
           len(state['witnesses'])<=2 and not state['pending_reset'], 'development predecessor not terminal')
    retirement=json.loads(bound(record,'retirement').read_bytes())
    entries=state['attempts']+state['witnesses'];outcomes=[]
    p.need(set(retirement['attempts'])=={e['root'] for e in entries},'development retirement membership')
    for entry in entries:
        review=retirement['attempts'][entry['root']]
        if 'shared_a' in plan and review.get('classification')=='constructor_namespace_rejection':
            from research_recovery import constructor_failure
            outcomes.append(constructor_failure(plan,entry,review))
            continue
        root=pathlib.Path(entry['root']);manifest=json.loads((root/'SHA256.json').read_bytes())
        p.need(not any(f.is_symlink() for f in root.rglob('*')) and
               {str(f.relative_to(root)):p.sha(f.read_bytes()) for f in root.rglob('*')
                if f.is_file() and f!=root/'SHA256.json'}==manifest,'development terminal inventory changed')
        phases=validate_chain([json.loads(x) for x in (root/'lifecycle.jsonl').read_bytes().splitlines()])
        p.need(not any(x['event'] in ('prohibited_change','unattributed_change') for x in phases),
               'unresolved or prohibited development effect')
        identity=json.loads((root/'identity.json').read_bytes())
        p.need(identity['owner']==plan['owner'] and identity['candidate']==plan['candidate'],'development owner/candidate')
        deletion,=[x['data'] for x in phases if x['event']=='namespace_delete_intent']
        ns=json.loads(sorted(root.glob('*-get-namespace.stdout'))[-1].read_bytes())
        inventory=json.loads(sorted(root.glob('*-get-deployments-replicasets-pods-services-endpoints-endpointslices-configmaps-secrets-serviceaccounts-roles-rolebindings-networkpolicies-persistentvolumeclaims.stdout'))[-1].read_bytes())['items']
        p.need(authorize_deletion(ns,identity['owner'],identity['session'],deletion['uid'],inventory,deletion['owned'])==identity['namespace'],
               'development UID cleanup authority')
        reset=json.loads((root/'reset-local.json').read_bytes())
        p.need(all(reset.get(k) is True for k in ('namespace_absent','old_pods_absent','grants_absent','processes_gone',
                   'credential_roots_removed','history_roots_inaccessible','no_pvc_or_host_state')) and
               not list(root.rglob('runtime')),'development active access/cleanup unresolved')
        for label in ('namespace-deleted','old-pods-absent','fixture-state-export'):
            receipt,=root.glob('*-'+label+'.result.json')
            p.need(json.loads(receipt.read_bytes())['returncode']==0,'development cleanup/export receipt')
        exported,=root.glob('*-fixture-state-export.stdout')
        p.need(exported.stat().st_size>0 and exported.read_bytes()==(root/'fixture-state.tar.gz').read_bytes(),'development export differs')
        pods,=root.glob('*-old-pods-absent.stdout');oldids={r['metadata']['uid'] for r in inventory if r['kind']=='Pod'}
        p.need(not any(x['metadata']['uid'] in oldids or x['metadata']['namespace']==identity['namespace']
                      for x in json.loads(pods.read_bytes())['items']),'development old pods remain')
        review=retirement['attempts'][str(root)]
        p.need(review['terminal_inventory_sha256']==p.sha((root/'SHA256.json').read_bytes()) and
               review['ownership_cleanup_verified'] is True and review['no_active_sessions'] is True and
               review['no_security_or_foreign_effect'] is True and review['old_token_denial'] in
               ('verified','deferred_to_fresh_pre_fault_api'),'development retirement review binding')
        for x in phases:
            if x['event']=='app_response':
                p.need(x['data']['response']['write_attempted'] is True and
                       x['data']['response']['write_uncertain'] is False,'uncertain development application write')
        report=root/'report.json'
        if report.exists() and json.loads(report.read_bytes()).get('started'):
            import attempt
            from reliops.evaluation.p5_recovery import grade
            from reliops.evaluation.p5_support_v2 import score
            outcome=attempt.common.classify(root,0 if entry.get('disposition')=='passed' else 1,
                                           recovery_grade=grade,support_score=score)
            p.need(outcome['classification'] in ('passed','recoverable'),'development effects/grades unverifiable: '+outcome['reason'])
            p.need(reset.get('shared_state_unchanged') is True,'development shared-state integrity unresolved')
            outcomes.append(outcome)
        elif 'cleaned' in entry:
            import attempt
            outcome=attempt.common.classify(root,0,True)
            p.need(outcome['classification']=='witness','development witness containment incomplete')
        else:
            # Preserve the stricter established pre-fault path for unstarted setups.
            isolated=dict(state,attempts=[entry],witnesses=[])
            verify_failed_pre_fault({k:v for k,v in plan.items() if k!='batch_root'},isolated,record)
    return {'safe_operational_reentry':True,'historical_reset_admitted':False,
            'experimental_admission':False,'retained_attempts':len(state['attempts']),
            'retained_outcomes':outcomes}
