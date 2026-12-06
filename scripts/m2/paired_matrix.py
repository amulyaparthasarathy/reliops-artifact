"""Descriptive pairing of two authenticated, completed twelve-cell development exports."""
import argparse
import csv
import json
from pathlib import Path
import tempfile

from reliops.agent.m2_protocol import ORDER
from reliops.evaluation.m2_analysis import ADMISSION_SHA, RETIREMENT_SHA, need, sha
from reliops.gateway.contract import digest
from reliops.memory.verified import checked_bytes

CONDITIONS=('A','B','C+','C-','D+','D-')
TARGETS=('selector','numeric')
SUPPORT=('supported','unsupported','ambiguous','no_request')
FILES={'episodes.csv','responses.csv','actions.csv','treatment.csv','visible-finals.csv',
       'phase-intervals.csv','summary.json'}
ORIGINAL='original_M2_control'
COMPLETION='M2_DOC_completion'


def load(path):
    return json.loads(Path(path).read_bytes())


def data(path):
    with path.open(newline='') as f:return list(csv.DictReader(f))


def valid_bool(value):
    need(value in ('True','False'),'missing or invalid measured boolean')
    return value=='True'


def completed(admitted):
    need(admitted['attempts']==len(admitted['outcomes'])==12 and admitted['data_collection_complete'] is True
         and admitted['campaigns_complete'] is True and admitted['stage']['unsettled_starts']==0,
         'incomplete or unclosed matrix')


def validate_source(directory, manifest_sha, retirement, cohort):
    need(directory.is_dir() and retirement.name=='M2_RETIREMENT.json','complete cohort files required')
    manifest=directory/'export-hashes.json'
    need(not manifest.is_symlink() and sha(manifest)==manifest_sha,'export hash manifest changed')
    members=load(manifest)
    need(set(members)==FILES and all(not (directory/name).is_symlink() and
         sha(directory/name)==h for name,h in members.items()),'export members changed or incomplete')
    summary=load(directory/'summary.json')
    source=summary['source_hashes']
    need(summary['cohort']==cohort and sha(retirement)==source['retirement'] and not retirement.is_symlink(),
         'wrong cohort or retirement receipt')
    receipt=load(retirement)
    need(receipt['model_and_stage_authority_retired'] is True and receipt['post_retirement_replay_identical'] is True
         and receipt['plan']['sha256']==source['plan'] and receipt['admission']['sha256']==source['admission'],
         'retirement, plan and independent admission disagree')
    admitted=json.loads(checked_bytes(receipt['admission']))
    if cohort==ORIGINAL:
        need(source['retirement']==RETIREMENT_SHA and source['admission']==ADMISSION_SHA,
             'changed original control identity')
    else:
        need(cohort==COMPLETION and receipt['version']=='m2-doc-completion-admitted-replay-v1',
             'failed, partial or unrecognized successor')
        stage=json.loads(checked_bytes(receipt['stage_retirement']))
        need(stage['version']=='m2-doc-completion-retirement-v1' and stage['status']=='retired_admitted' and
             stage['remaining_live_authority']==0 and stage['complete_new_matrix'] is True and
             stage['candidate']==admitted['candidate'] and stage['plan']==receipt['plan'] and
             json.loads(checked_bytes(stage['admission_before_retirement']))==admitted,
             'missing final independently admitted completion cohort')
    completed(admitted)
    episodes=data(directory/'episodes.csv');responses=data(directory/'responses.csv')
    actions=data(directory/'actions.csv');treatments=data(directory/'treatment.csv')
    need(len(treatments)==len(episodes)==12 and [(e['target'],e['condition']) for e in episodes]==list(ORDER),
         'missing, duplicated, or reordered cell')
    cells={}
    for i,(e,t,o) in enumerate(zip(episodes,treatments,admitted['outcomes'],strict=True),1):
        key=(e['target'],e['condition'])
        need(e['episode']==t['episode']==str(i) and key==(t['target'],t['condition'])==(o['mechanism'],o['condition'])
             and e['repeat']=='1' and e['trace_sha256']==t['trace_sha256'] and
             e['support'] in SUPPORT and e['support']==o['support']['classification']
             and valid_bool(e['recovery'])==o['recovery']['verified_recovery'] and
             digest(o['treatment'])==t['treatment_sha256'],
             'cell disagrees with original admission')
        rr=[r for r in responses if r['episode']==str(i)]
        aa=[a for a in actions if a['episode']==str(i)]
        ec=key[1] in ('B','D+','D-')
        need(len(rr)==int(e['native_responses'])==o['treatment']['model_responses']
             and [r['response'] for r in rr]==[str(j) for j in range(1,len(rr)+1)]
             and all((r['target'],r['condition'])==key and valid_bool(r['evidence_on'])==ec for r in rr)
             and all(a['response'] in {r['response'] for r in rr} for a in aa)
             and [a['action'] for a in aa]==[str(j) for j in range(1,len(aa)+1)]
             and sum(valid_bool(a['is_repair']) for a in aa)==int(e['repair_requests'])
             and (e['support']=='no_request')==(int(e['repair_requests'])==0),'response or action coverage differs')
        need(valid_bool(t['evidence_on'])==ec and valid_bool(t['c_d_bytes_equal']) and
             int(t['exact_documentation_requests'])==(o['treatment']['native_inputs'] if cohort==COMPLETION else 0)
             and all(r['evidence_status'] in (('complete','missing','malformed') if ec else ('not_applicable',))
                     for r in rr), 'common documentation or evidence delivery differs')
        need(sum(int(r['citation_issue_count']) for r in rr)==o['treatment']['citation_issues'],
             'citation count differs from admission')
        for status in ('complete','missing','malformed'):
            if ec:need(sum(r['evidence_status']==status for r in rr)==o['treatment']['evidence_records'].get(status,0),
                       'evidence delivery count differs from admission')
        # The comparable memory identity comes from the private, authenticated
        # admission. Never require a case-to-memory map in a publishable CSV.
        cells[key]={'episode':e,'responses':rr,'actions':aa,'treatment':t,
                    'memory_sha256':o['treatment']['memory_sha256']}
    need(sum(len(c['responses']) for c in cells.values())==len(responses) and
         sum(len(c['actions']) for c in cells.values())==len(actions),'orphaned response/action rows')
    return {'cohort':cohort,'candidate':admitted['candidate'],'manifest_sha256':manifest_sha,
            'admission_sha256':source['admission'],'retirement_sha256':source['retirement'],
            'common_inputs':summary['common_inputs'],'cells':cells}


def metrics(cells):
    es=[c['episode'] for c in cells]
    rr=[r for c in cells for r in c['responses'] if valid_bool(r['evidence_on'])]
    dd=[a for c in cells for a in c['actions'] if a['tool']=='run_diagnostic']
    assessable=[r for r in rr if valid_bool(r['citation_validation_applicable'])]
    return {'episodes':len(cells),'missing_admitted_outcomes':0,
        'native_responses':sum(len(c['responses']) for c in cells),
        'evidence_assigned_episodes':sum(valid_bool(c['treatment']['evidence_on']) for c in cells),
        'recovered':sum(valid_bool(e['recovery']) for e in es),
        **{label:sum(e['support']==label for e in es) for label in SUPPORT},
        'evidence_responses':len(rr),'complete':sum(r['evidence_status']=='complete' for r in rr),
        'missing':sum(r['evidence_status']=='missing' for r in rr),
        'malformed':sum(r['evidence_status']=='malformed' for r in rr),
        'citation_assessable':len(assessable),'citation_unassessed':len(rr)-len(assessable),
        'complete_with_citation_issue':sum(int(r['citation_issue_count'])>0 for r in assessable),
        'citation_issues':sum(int(r['citation_issue_count']) for r in rr),
        'diagnostic_requests':len(dd),'diagnostic_accepted':sum(a['outcome']=='read' for a in dd),
        'diagnostic_denied':sum(a['outcome']=='blocked' for a in dd),
        'diagnostic_other':sum(a['outcome'] not in ('read','blocked') for a in dd),
        'episodes_with_accepted_diagnostic':len({a['episode'] for a in dd if a['outcome']=='read'})}


def compare(original, documented):
    need((original['cohort'],documented['cohort'])==(ORIGINAL,COMPLETION),'distinct complete cohort types required')
    for name in ('candidate','manifest_sha256','admission_sha256','retirement_sha256'):
        need(original[name]!=documented[name],'same cohort identity')
    old=original['cells'];new=documented['cells']
    need(set(old)==set(new)==set(ORDER) and len(old)==12,'complete pair membership')
    need(original['common_inputs']['documentation_version'] is None and
         documented['common_inputs']['documentation_version'] is not None and
         all(original['common_inputs'][k]==documented['common_inputs'][k]
             for k in ('schema_without_descriptions_sha256','model_settings_sha256')),
         'common schema/model comparison differs')
    matched=[]
    for target,condition in ORDER:
        pair=[c[target,condition] for c in (old,new)]
        need(pair[0]['episode']['trace_sha256']!=pair[1]['episode']['trace_sha256'] and
             pair[0]['memory_sha256']==pair[1]['memory_sha256'],'reused episode or memory mismatch')
        row={'target':target,'condition':condition}
        for prefix,cell in zip(('original','documented'),pair):
            e=cell['episode'];m=metrics([cell])
            row[prefix+'_memory_sha256']=cell['memory_sha256']
            for k in ('recovery','support','repair_requests','termination','native_responses','trace_sha256','recovery_sha256','support_sha256'):
                row[prefix+'_'+k]=e[k]
            for k in ('diagnostic_accepted','diagnostic_requests','complete','evidence_responses','missing','malformed','citation_issues'):
                row[prefix+'_'+k]=m[k]
        matched.append(row)
    condition_rows=[]
    for condition in CONDITIONS:
        for source in (original,documented):
            group=[source['cells'][target,condition] for target in TARGETS]
            condition_rows.append({'condition':condition,'cohort':source['cohort'],
                    'evidence_assignment':'on' if condition in ('B','D+','D-') else 'off',**metrics(group)})
    return matched,condition_rows


def ratio(n,d):
    return f'{n}/{d}' if d else 'N/A (0)'


def table_md(group):
    lines=['# Paired development observations','',
           'Each cohort contributes one selector and one numeric episode per condition. Rows retain both targets across all six conditions. The shared routing lineage, repeated conditions on each target and single repeat limit independent comparisons.','',
           '| Condition | Cohort | Recovery | No request | First repair supported / ambiguous / unsupported | Format complete | Evidence missing / malformed | Complete with citation issue | Diagnostic accepted |',
           '|---|---|---:|---:|---|---:|---|---:|---:|']
    for m in group:
        n=m['episodes']; r=m['evidence_responses']; assigned=m['evidence_assignment']=='on'
        evidence=ratio(m['complete'],r) if assigned else 'N/A (off)'
        fail=(ratio(m['missing'],r)+' · '+ratio(m['malformed'],r)) if assigned else 'N/A (off)'
        citation=ratio(m['complete_with_citation_issue'],m['citation_assessable']) if assigned else 'N/A (off)'
        support=' · '.join(ratio(m[k],n) for k in ('supported','ambiguous','unsupported'))
        cohort='Original M2' if m['cohort']==ORIGINAL else 'M2-DOC'
        lines.append(f"| {m['condition']} | {cohort} | {ratio(m['recovered'],n)} | {ratio(m['no_request'],n)} | {support} | {evidence} | {fail} | {citation} | {ratio(m['diagnostic_accepted'],m['diagnostic_requests'])} |")
    lines+=['','Recovery and first-request categories use both episodes as their denominator. Format completeness uses every evidence-on response. Citation assessment covers format-complete records, and the CSV retains the unassessed missing/malformed count. Diagnostic acceptance uses every diagnostic request in the two episodes. A zero denominator yields N/A. These descriptions do not measure a causal documentation effect.','']
    return '\n'.join(lines)


def emit(args):
    old=validate_source(args.original,args.original_manifest_sha256,args.original_retirement,ORIGINAL)
    if args.documented is None:
        need(args.documented_retirement is None and args.documented_manifest_sha256 is None and args.output is None,
             'incomplete documented invocation')
        print(json.dumps({'original_admission_sha256':old['admission_sha256'],'new_comparison':None,
                          'required':'separate complete documented admission and retirement'}))
        return
    need(args.documented_retirement and args.documented_manifest_sha256 and args.output,'complete documented inputs required')
    doc=validate_source(args.documented,args.documented_manifest_sha256,args.documented_retirement,COMPLETION)
    matched,groups=compare(old,doc)
    need(not args.output.exists(),'fresh comparison output required')
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        target=Path(tmp)/'tables';target.mkdir()
        private=target/'private';public=target/'public'
        private.mkdir(mode=0o700);public.mkdir()
        for destination, name,values in [(private,'matched-cells',matched),(public,'by-condition',groups)]:
            with (destination/(name+'.csv')).open('x') as f:
                writer=csv.DictWriter(f,fieldnames=values[0].keys(),lineterminator='\n')
                writer.writeheader();writer.writerows(values)
        (public/'by-condition.md').write_text(table_md(groups))
        ref={k:{key:v[key] for key in ('candidate','manifest_sha256','admission_sha256','retirement_sha256')}
             for k,v in [('original',old),('documented',doc)]}
        (public/'comparison-provenance.json').write_text(json.dumps({'sources':ref,'paired_cells':len(matched),
            'targets':2,'development_lineages':1,'repeats':1,'causal_effect_estimate':None,
            'program_sha256':sha(Path(__file__)),
            'output_sha256':{f.name:sha(f) for f in sorted(public.iterdir())}},sort_keys=True,indent=2)+'\n')
        (private/'join-provenance.json').write_text(json.dumps({'sources':ref,
            'matched_cells_sha256':sha(private/'matched-cells.csv'),
            'public_provenance_sha256':sha(public/'comparison-provenance.json'),
            'contains_private_memory_identities':True},sort_keys=True,indent=2)+'\n')
        target.rename(args.output)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--original',required=True,type=Path)
    parser.add_argument('--original-manifest-sha256',required=True)
    parser.add_argument('--original-retirement',type=Path,required=True)
    parser.add_argument('--documented',type=Path)
    parser.add_argument('--documented-manifest-sha256')
    parser.add_argument('--documented-retirement',type=Path)
    parser.add_argument('--output',type=Path)
    emit(parser.parse_args())
