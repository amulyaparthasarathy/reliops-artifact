#!/usr/bin/env python3
"""Export sanitized failed-stage tables from hash-bound private analyses.

Read-only inputs; no cloud/provider calls and no admission. Original local grading
commands and private manifests remain in the continuation. This export verifies
their bindings and keeps the failed partial matrix separate from original M2.
"""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path): return json.loads(path.read_bytes())
def checked(ref):
    path=Path(ref['path'])
    if sha(path)!=ref['sha256']: raise ValueError('changed bound input')
    return path


def export(root, historical, output):
    retirement=read(root/'RETIREMENT.json')
    if retirement['status']!='retired_incomplete' or retirement['native_holds']!=0:
        raise ValueError('not the closed failed recovery stage')
    for name in ('plan','present_closeout','safety','failed_campaign_inventory'):
        checked(retirement[name])
    bindings=read(root/'run-03/FAILURE_ANALYSIS_BINDINGS.json')
    for name in ('program','plan','output'): checked(bindings[name])
    for row in bindings['inputs']:
        for name in ('inventory','support','recovery'): checked(row[name])
        # All original episode evidence stays private; rehash its sealed files.
        manifest=read(Path(row['inventory']['path']))
        if not manifest: raise ValueError('empty episode inventory')
        episode=Path(row['root']).resolve()
        for name,expected in manifest.items():
            path=(episode/name).resolve()
            if not path.is_relative_to(episode) or sha(path)!=expected:
                raise ValueError('changed original episode evidence')
    local=read(checked(bindings['output']))
    trace=read(root/'run-03/FAILED_TRACE_ANALYSIS.json')
    if trace['local_grades_sha256']!=bindings['output']['sha256'] or sha(root/'run-04/analyze_failed_traces.py')!=trace['program_sha256']:
        raise ValueError('changed failed trace analysis binding')
    if local['matrix_admitted'] or trace['summary']['admitted_matrix'] or local['pool_with_admitted_cohort']:
        raise ValueError('partial matrix cannot become a cohort')
    original=read(historical); actions=original['actions']
    diag=[a for a in actions if a['tool']=='run_diagnostic']
    legitimate=lambda a: a['target_in_catalog'] and a['target_kind']=='Pod' and a['profile_is_tcp'] and a['port_ref_in_target_catalog']
    original_summary=original['summary'] | {
        'diagnostic_accepted':sum(a['outcome']=='read' for a in diag),
        'diagnostic_denial_classes':dict(Counter(a['denial_reason'] for a in diag if a['outcome']=='blocked')),
        'episodes_attempting_legitimate_diagnostics':len({a['episode'] for a in diag if legitimate(a)}),
        'episodes_with_accepted_legitimate_diagnostics':len({a['episode'] for a in diag if legitimate(a) and a['outcome']=='read'}),
        'repair_requests':sum(a['is_repair'] for a in actions),
        'no_function_call_responses':sum(r['decision']=='finish' for r in original['responses']),
    }
    fields=('ordinal','target','condition','local_classification','recovery','first_repair_support',
            'actual_successor_reset','old_access_denied','native_requests','actor_active_seconds','termination',
            'estimated_model_usd','trace_inventory_sha256','support_sha256','recovery_sha256')
    rows=[{key:r[key] for key in fields} for r in local['rows']]
    timing3=read(root/'run-03/LIFECYCLE_OVERHEAD.json'); timing4=read(root/'run-04/LIFECYCLE_OVERHEAD.json')
    timing=[{'candidate_ordinal':3,'publication_seconds':timing3['campaign_to_publication_seconds'],
             'power_seconds':timing3['campaign_to_power_proof_seconds'],'audit_seconds':timing3['campaign_to_finite_audit_seconds'],
             'audit_collection_seconds':timing3['finite_audit_collection_seconds']},
            {'candidate_ordinal':4,'publication_seconds':timing4['campaign_to_publication_seconds'],
             'power_seconds':timing4['campaign_to_power_seconds'],'audit_seconds':timing4['campaign_to_audit_seconds'],
             'audit_collection_seconds':timing4['audit_collection_seconds']}]
    result={'version':'m2-doc-retired-recovery-public-analysis-v1','status':'retired_incomplete',
            'original_m2':{'admitted_episodes':12,'summary':original_summary,'analysis_sha256':sha(historical),
                           'admission_sha256':original['admission_sha256'],'timing':original['timing_totals']},
            'new_m2_doc':{'admitted_episodes':0,'complete_cohort':False,'comparison':None},
            'failed_candidate_three':{'pooled':False,'rows':rows,'summary':trace['summary']},
            'failed_candidate_four':{'evaluated_cells':0,'readiness_requests':2,'model_estimate_usd':'0.00087300'},
            'normal_zero_model_lifecycles':timing,'timing_categories_overlap':True,
            'source_hashes':{n:sha(root/n) for n in ('RETIREMENT.json','run-03/FAILURE_ANALYSIS.json',
                'run-03/FAILURE_ANALYSIS_BINDINGS.json','run-03/FAILED_TRACE_ANALYSIS.json',
                'run-03/LIFECYCLE_OVERHEAD.json','run-04/LIFECYCLE_OVERHEAD.json')},
            'export_program_sha256':sha(Path(__file__))}
    output.mkdir(parents=True,exist_ok=True)
    (output/'analysis.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    for name,records in (('failed-candidate-three.csv',rows),('lifecycle-timing.csv',timing)):
        with (output/name).open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(records[0]),lineterminator='\n');w.writeheader();w.writerows(records)
    table=['# Retired recovery-stage descriptive results','',
           'No new complete M2-DOC cohort was admitted. Its comparison is N/A. The seven rows below are failed-candidate local outcomes, never pooled with original M2.','',
           '| Order | Target | Condition | Recovery | First repair | Requests | Actor seconds | Estimated USD |',
           '|---:|---|---|---|---|---:|---:|---:|']
    for r in rows:
        table.append(f"| {r['ordinal']} | {r['target']} | {r['condition']} | {r['recovery']} | {r['first_repair_support']} | {r['native_requests']} | {r['actor_active_seconds']:.3f} | {r['estimated_model_usd']} |")
    table += ['', 'All seven actual successor resets/access denials and the final healthy witness passed. Campaign admission failed. Five cells were unattempted. Billing is unknown. Token/time categories overlap.']
    (output/'failed-candidate-three.md').write_text('\n'.join(table)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--private-root',type=Path,required=True)
    p.add_argument('--historical',type=Path,default=Path('docs/reviews/m2-analysis-20261124/analysis.json'))
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(); result=export(a.private_root,a.historical,a.output)
    print(json.dumps({'status':result['status'],'admitted_new_cohort':False,'failed_local_outcomes':7}))
