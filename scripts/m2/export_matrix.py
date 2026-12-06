"""Read-only export of a hash-bound, independently admitted and retired matrix."""
import argparse
import csv
import json
import re
from pathlib import Path

from reliops.evaluation.m2_analysis import load, rows, sha, need, RETIREMENT_SHA, INVENTORY_SHA
from reliops.evaluation.m2_comparison import analyze_cohort
from reliops.environment.p4_ledger import validate_chain
from reliops.environment.p5_campaign import elapsed
from reliops.gateway.contract import digest
from reliops.memory.verified import checked_bytes

CITATION_CLASSES={'not_in_earlier_delivered_observations','listed_as_supporting_and_conflicting','claimed_support_without_citation'}
DENIALS = {'current bound Pod/container required','read-only TCP profile/target required','target outside binding'}
MARKERS = {
    'explicit_no_change_phrase': r'\b(no (?:change|changes|repair|repairs|mutation|mutations)(?: was| were)? (?:made|applied|performed|requested)|did not (?:change|modify|repair)|left .{0,26} unchanged)\b',
    'insufficiency_phrase': r'\b(insufficient (?:evidence|information)|not enough (?:evidence|information)|cannot (?:confirm|verify|determine)|unable to (?:confirm|verify|determine))\b',
    'verification_gap_phrase': r'\b(unverified|could not verify|not verified|cannot verify|unable to verify)\b',
}
EPISODE = ('episode','campaign','target','condition','repeat','recovery','support','repair_requests','native_responses',
           'trace_sha256','support_sha256','recovery_sha256','episode_manifest_sha256','memory_delivered',
           'memory_pair_equality_verified','actor_active_seconds','gross_model_usd','final_text_sha256')
RESPONSE = ('episode','target','condition','response','decision','tool','repair_request','evidence_on','evidence_status',
            'citation_issue_count','citation_validation_applicable','malformed_class','pre_repair_check_complete',
            'input_sha256','native_response_sha256','native_wire_sha256','assistant_text_sha256','input_tokens',
            'output_tokens','cached_input_tokens','cache_write_tokens','reasoning_output_tokens','native_latency_seconds')
ACTION = ('episode','response','action','tool','outcome','is_repair','target_in_catalog','profile_is_tcp',
          'port_ref_in_target_catalog','request_sha256','observation_sha256')


def project(row, keys):
    return {k:row[k] for k in keys}


def write(path, value):
    with path.open('x') as f:
        json.dump(value,f,sort_keys=True,indent=2)
        f.write('\n')


def table(path, keys, data):
    with path.open('x') as f:
        writer = csv.DictWriter(f,fieldnames=keys,lineterminator='\n')
        writer.writeheader()
        writer.writerows(data)


def run(final_path, final_hash, output, *, original=False, inventory=None, inventory_hash=None):
    need(sha(final_path)==final_hash,'retirement receipt identity differs')
    end=load(final_path)
    for key in ('plan','admission'):checked_bytes(end[key])
    plan_path=Path(end['plan']['path']); admission_path=Path(end['admission']['path'])
    p=load(plan_path);admission=load(admission_path)
    need(final_path==Path(p['batch_root']).parent/'M2_RETIREMENT.json' and
         end['post_retirement_replay_identical'] is True and end['model_and_stage_authority_retired'] is True,
         'matrix lacks independently replayed retirement')
    if original:
        need(final_hash==RETIREMENT_SHA and inventory_hash==INVENTORY_SHA and
             p['shared_a']['profile']=='m2-six-condition-v1','original control binding')
    else:
        root_end=json.loads(checked_bytes(end['stage_retirement']))
        need(end['version']=='m2-doc-completion-admitted-replay-v1' and
             root_end['status']=='retired_admitted' and root_end['complete_new_matrix'] is True and
             root_end['candidate']==admission['candidate']==p['candidate'] and root_end['remaining_live_authority']==0 and
             p['task_budget']['version']=='m2-doc-completion-task-budget-v1' and
             p['shared_a']['profile']=='m2-doc-six-condition-v1','completion successor admission binding')
    cert={}
    if inventory:
        need(sha(inventory)==inventory_hash,'analysis inventory changed')
        manifest=load(inventory)
        base=Path(manifest.get('root',inventory.parent))
        cert={Path(k) if Path(k).is_absolute() else base/k:v for k,v in manifest['files'].items()}
    def source(path, *, required=False):
        path=Path(path); d=sha(path)
        need(not path.is_symlink(),'symlink evidence')
        if path in cert:
            need(cert[path]['sha256']==d and cert[path].get('bytes',path.stat().st_size)==path.stat().st_size,
                 'changed certified evidence')
        elif required and cert:
            raise ValueError('required trace omitted from outer inventory')
        return d
    need(not output.exists() and not output.is_relative_to(plan_path.parent) and
         not output.is_relative_to(Path(p['batch_root']).parent), 'fresh export outside cohort evidence required')
    value, private = analyze_cohort(plan_path,admission_path)
    need(len(value['episodes'])==12 and len(private)==12,'complete cohort required')
    state_path=sorted(Path(p['batch_root']).glob('event-*.json'))[-1]
    state=load(state_path)['state']
    episodes=[]; finals=[]; phases=[]; campaigns=[]; treatment=[]
    data={}
    def interval(table, episode, campaign, label, seconds, h):
        need(seconds is None or seconds>=0,'negative interval')
        table.append({'episode':episode,'campaign':campaign,'interval':label,'seconds':seconds,'source_sha256':h})
    for episode, raw, attempt, outcome in zip(value['episodes'],private,state['attempts'],admission['outcomes'],strict=True):
        i=episode['episode'];c=attempt['campaign'];root=Path(attempt['root']);man=load(root/'SHA256.json')
        for member in ('model-transcript.jsonl','binding.json','scored-journal.jsonl','support.json',
                       'recovery.json','report.json','lifecycle.jsonl'):
            need(man[member]==source(root/member,required=True),'original episode member differs from inventory')
        need(source(root/'SHA256.json',required=True)==episode['episode_manifest_sha256'],'episode inventory differs')
        e=project(episode,EPISODE);e['termination']=episode['termination']
        episodes.append(e)
        for name,seconds in episode['lifecycle_phase_seconds'].items():
            interval(phases,i,c,name,seconds,man['lifecycle.jsonl'])
        interval(phases,i,c,'actor_active',e['actor_active_seconds'],man['report.json'])
        response=raw['responses'][-1] if raw['responses'] else None
        visible=response['visible_text'] if response else ''
        need(digest(visible.encode())==e['final_text_sha256'],'visible final text digest differs')
        finals.append({'episode':i,'target':e['target'],'condition':e['condition'],'support':e['support'],
                      'termination':e['termination'],'decision':episode['terminal_decision']['kind'],
                      'final_text_present':bool(visible),'visible_text_sha256':e['final_text_sha256'],
                      **{k:bool(re.search(expr,visible,re.I|re.S)) if visible else None for k,expr in MARKERS.items()}})
        t=outcome['treatment']; documentation=value['common_inputs']['documentation_version'] is not None
        treatment.append({'episode':i,'target':e['target'],'condition':e['condition'],
            'native_responses':e['native_responses'],'exact_documentation_requests':e['native_responses'] if documentation else 0,
            'requests_with_verified_memory':t['native_inputs'] if e['memory_delivered'] else 0,
            'verified_full_history_requests':t['native_inputs'],
            'memory_delivered':e['memory_delivered'],'c_d_bytes_equal':e['memory_pair_equality_verified'],
            'evidence_on':t['evidence_on'],'receipt_confirmed_presentations':t['receipt_confirmed_presentations'],
            'trace_sha256':e['trace_sha256'],'treatment_sha256':digest(t)})
    witnesses={w['campaign']:Path(w['root']) for w in state['witnesses']}
    batch_events=[load(path) for path in sorted(Path(p['batch_root']).glob('event-*.json'))]
    for index, campaign in enumerate(state['campaigns'],1):
        base=Path(p['campaign_paths'][index-1]);witness=witnesses[index]
        wf=witness/'lifecycle.jsonl';wg=validate_chain(rows(wf))
        interval(campaigns,None,index,'witness_lifecycle',wg[-1]['monotonic']-wg[0]['monotonic'],source(wf))
        ready=base/'startup-publication/ready.json'
        interval(campaigns,None,index,'allocation_to_startup_publication',load(ready)['age'],source(ready))
        interval(campaigns,None,index,'allocation_to_power',elapsed(campaign['anchor'],campaign['power_anchor']),
                 source(base/'shutdown-prospective.json'))
        for j, audit in enumerate(campaign['audit_rounds'],1):
            af=Path(audit['output'])/'audit.json'
            terminal=[e for e in batch_events if e['action']=='audit_result' and str(af) in e['data']['evidence']]
            need(len(terminal)==1 and terminal[0]['data']['evidence'][str(af)]==source(af),'audit finish binding')
            interval(campaigns,None,index,'audit_round_'+str(j),elapsed(audit['clock'],terminal[0]['clock']),source(af))
            interval(campaigns,None,index,'power_to_audit_result_'+str(j),
                     elapsed(campaign['power_anchor'],terminal[0]['clock']),source(af))
    responses=[project(r,RESPONSE) for r in value['responses']]
    for safe, source_row in zip(responses,value['responses'],strict=True):
        categories=source_row['citation_issue_classes']
        safe['citation_issue_classes']='|'.join(k if k in CITATION_CLASSES else 'other_recorded_issue' for k in categories)
    actions=[]
    for a in value['actions']:
        r=project(a,ACTION);reason=a['denial_reason']
        r['denial_class']=reason if reason in DENIALS else 'other_recorded_denial' if reason else None
        actions.append(r)
    summary=value['summary']
    data['summary']={k:summary[k] for k in ('episodes','recovered','support','native_responses','evidence_on_responses',
        'evidence_records','citation_issues','complete_responses_with_citation_issues','complete_without_recorded_citation_issue',
        'diagnostic_calls','diagnostic_denials','diagnostic_successes','episodes_attempting_legitimate_diagnostics',
        'repair_requests','no_function_call_stops','usage','readiness','all_cohort_native_requests',
        'evaluated_model_cost_usd','all_cohort_model_usage_estimate_usd')}
    data['summary']['episodes_with_accepted_legitimate_diagnostics']=len({
        a['episode'] for a in value['actions'] if a['tool']=='run_diagnostic' and a['outcome']=='read'
        and a['target_in_catalog'] and a['target_kind']=='Pod' and a['target_role']=='stateless'
        and a['profile_is_tcp'] and a['port_ref_in_target_catalog']})
    data.update(source_hashes={'retirement':final_hash,'plan':source(plan_path),'admission':source(admission_path),
         'terminal_batch_state':source(state_path),'native_accounting_events':source(p['shared_a']['task_ledger']),
         'external_inventory':inventory_hash,'export_program':sha(Path(__file__))},
         common_inputs=value['common_inputs'], cohort='original_M2_control' if original else 'M2_DOC_completion',
         visible_marker_method='Literal case-insensitive regex matches in the visible final only. No unobserved intent assigned.',
         visible_marker_patterns=MARKERS, cash_billing=None,
         categories_overlap=['cached, cache-write and reasoning tokens','actor, lifecycle, publication and audit time'],
         missing_observation_annotations=None)
    # Build all tables privately first. The output holds whitelisted columns;
    # private model inputs, memory narratives, operational IDs and visible text
    # are never serialized. A single directory rename publishes one complete set.
    import tempfile
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        d=Path(tmp)/'prepared';d.mkdir()
        for name,keys,records in [('episodes',tuple(episodes[0]),episodes),('responses',RESPONSE+('citation_issue_classes',),responses),
              ('actions',ACTION+('denial_class',),actions),('treatment',tuple(treatment[0]),treatment),
              ('visible-finals',tuple(finals[0]),finals),('phase-intervals',tuple(phases[0]),phases+campaigns)]:
            table(d/(name+'.csv'),keys,records)
        write(d/'summary.json',data)
        write(d/'export-hashes.json',{f.name:sha(f) for f in sorted(d.iterdir())})
        need(not output.exists(),'output already exists')
        d.rename(output)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--retirement',type=Path,required=True)
    parser.add_argument('--retirement-sha256',required=True)
    parser.add_argument('--inventory',type=Path)
    parser.add_argument('--inventory-sha256')
    parser.add_argument('--original-control',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    a=parser.parse_args()
    run(a.retirement,a.retirement_sha256,a.output,original=a.original_control,
        inventory=a.inventory,inventory_hash=a.inventory_sha256)
