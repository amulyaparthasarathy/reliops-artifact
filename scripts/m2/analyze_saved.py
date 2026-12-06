"""Reproduce the November 24 M2 analysis, private exact audit and public tables."""
import argparse
import json
from pathlib import Path

from reliops.evaluation.m2_analysis import analyze, write_csv, write_json, sha
from reliops.agent.common_tool_docs import identity,preview_request

ROOT=Path(__file__).resolve().parents[2]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence-root',type=Path,required=True)
    parser.add_argument('--private-output',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=ROOT/'docs/reviews/m2-analysis-20261124')
    args=parser.parse_args()
    if args.private_output.resolve().is_relative_to(ROOT):raise ValueError('private output must be outside checkout')
    if any(p.resolve().is_relative_to(args.evidence_root.resolve()) for p in (args.private_output,args.output)):
        raise ValueError('outputs must not be inside sealed evidence')
    value,private,plan=analyze(args.evidence_root,ROOT/'docs/reviews/2026-11-24_M2_DEVELOPMENT_RESULTS.json',ROOT/'data/analysis/m2-20261124/annotations.json')
    args.output.mkdir(parents=True,exist_ok=True);args.private_output.mkdir(parents=True,exist_ok=True)
    write_json(args.private_output/'exact-conversations.json',private)
    value['common_documentation_option']=identity()
    write_json(args.output/'analysis.json',value)
    for key in ('episodes','responses','actions'):write_csv(args.output/(key+'.csv'),value[key])
    outcome=[{k:e[k] for k in ('target','condition','repeat','pair_id','recovery','support','repair_requests')} for e in value['episodes']]
    write_csv(args.output/'outcomes.csv',outcome)
    support=[{'category':k,'episodes':v,'denominator':12} for k,v in value['summary']['support'].items()]
    write_csv(args.output/'first-repair.csv',support)
    treatment=[]
    for e in value['episodes']:
        rr=[r for r in value['responses'] if r['episode']==e['episode'] and r['evidence_on']]
        if not rr:continue
        treatment.append({'target':e['target'],'condition':e['condition'],'responses':len(rr),
           **{s:sum(r['evidence_status']==s for r in rr) for s in ('complete','missing','malformed')},
           'citation_issues':sum(r['citation_issue_count'] for r in rr),
           'complete_without_recorded_citation_issue':sum(r['evidence_status']=='complete' and not r['citation_issue_count'] for r in rr),
           'repair_responses':sum(r['repair_request'] for r in rr),'pre_repair_completeness':None})
    write_csv(args.output/'treatment.csv',treatment)
    write_json(args.output/'allocation-flow.json',value['allocation_flow'])
    write_csv(args.output/'usage.csv',[{k:r[k] for k in ('episode','target','condition','response','input_tokens','output_tokens','cached_input_tokens','cache_write_tokens','reasoning_output_tokens','native_latency_seconds')} for r in value['responses']])
    write_csv(args.output/'timing.csv',[{k:e[k] for k in ('episode','target','condition','actor_active_seconds','lifecycle_observation_seconds','lifecycle_phase_seconds')} for e in value['episodes']])
    from reliops.agent.p5_transcript import SharedTranscript
    from reliops.evaluation.m2_trace import Memory
    catalog={'pod_example':{'kind':'Pod','name':'example-api','role':'stateless','ports':{'rpc':8080},'containers':['app']}}
    history=SharedTranscript('synthetic',catalog,Memory()).history
    write_json(args.output/'tool-documentation-preview.json',preview_request(history,False))
    flow=value['allocation_flow']
    write_csv(args.output/'allocation.csv',[
       {'population':'current successor preparations','stage':'unqualified','count':len(flow['unqualified_preparations']),'overlaps':'not an episode count'},
       {'population':'current successor candidates','stage':'qualified and activated','count':len(flow['candidates']),'overlaps':'includes failed and admitted candidates'},
       {'population':'current successor campaigns','stage':'prestartup failure','count':sum(c['startups']==0 for c in flow['candidates']),'overlaps':'included in four campaign opportunities'},
       {'population':'admitted candidate','stage':'completed campaigns','count':len(value['campaigns']),'overlaps':'contains twelve episodes'},
       {'population':'admitted candidate','stage':'valid episodes','count':len(value['episodes']),'overlaps':'contains one recovery and eleven nonrecoveries'},
       {'population':'earlier failed campaign','stage':'retained outcomes','count':flow['historical_five']['attempted_cells'],'overlaps':'separate candidate; excluded from new matrix'},
       {'population':'earlier failed campaign','stage':'unattempted cells','count':flow['historical_five']['unattempted_cells'],'overlaps':'separate candidate; never imputed'}])
    summary=value['summary']
    (args.output/'summary.md').write_text(
        '# Generated M2 descriptive summary\n\n'
        f"{summary['episodes']} admitted episodes; {summary['recovered']} recovery; "
        f"support categories: {summary['support']}.\n\n"
        f"Evidence-on: {summary['evidence_on_responses']} responses; {summary['evidence_records']}; "
        f"{summary['citation_issues']} citation issues in {summary['complete_responses_with_citation_issues']} complete responses. "
        f"{summary['complete_without_recorded_citation_issue']} complete responses without a recorded issue. "
        'Missing/malformed responses are not citation-validated. Pre-repair completeness N/A (0/0).\n\n'
        f"{summary['diagnostic_denials']} of {summary['diagnostic_calls']} diagnostic calls were denied. "
        'No causal attribution or improved-performance claim follows. All outcomes retained.\n\n'
        'Development only: two targets, one routing lineage, one repeat; no held-out inference.\n')
    # Dependency-free SVG is a standard vector artifact, not an AI-generated image.
    def bars(filename,title,items,denominator):
        from html import escape
        parts=['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="'+str(110+len(items)*44)+'" role="img">',
          '<rect width="100%" height="100%" fill="white"/>',
          '<g font-family="sans-serif" font-size="16" fill="#182634">',
          '<text x="24" y="30">'+escape(title)+'</text>']
        for i,(label,count) in enumerate(items):
            y=65+i*44
            parts.extend([f'<text x="24" y="{y+18}">{escape(label)}</text>',
                f'<rect x="330" y="{y}" width="{count/denominator*340:.2f}" height="25" fill="#316d9a"/>',
                f'<text x="690" y="{y+18}">{count}/{denominator}</text>'])
        parts+=['<text x="24" y="'+str(95+len(items)*44)+'" font-size="12">Development descriptions only; categories do not establish independent repair support.</text>','</g></svg>']
        (args.output/filename).write_text('\n'.join(parts)+'\n')
    bars('first-repair.svg','First-repair distribution: all twelve valid episodes',[(r['category'],r['episodes']) for r in support],12)
    bars('evidence-delivery.svg','Evidence-on response delivery',list(value['summary']['evidence_records'].items()),42)
    bars('citation-assessment.svg','Evidence-on response assessment (descriptive)',[
       ('Complete, no recorded issue',summary['complete_without_recorded_citation_issue']),('Complete, citation issue',summary['complete_responses_with_citation_issues']),('Missing: not validated',summary['evidence_records']['missing']),('Malformed: not validated',summary['evidence_records']['malformed'])],42)
    # Six-condition paired outcome matrix generated from the episode table.
    parts=['<svg xmlns="http://www.w3.org/2000/svg" width="820" height="240" role="img">',
           '<rect width="100%" height="100%" fill="white"/><g font-family="sans-serif" fill="#182634">',
           '<text x="20" y="30" font-size="20">Twelve admitted development episodes</text>']
    for j,c in enumerate(('A','B','C+','C-','D+','D-')):
        x=145+j*110;parts.append(f'<text x="{x}" y="65">{c}</text>')
        for i,target in enumerate(('selector','numeric')):
            e=next(e for e in value['episodes'] if (e['target'],e['condition'])==(target,c))
            y=80+i*55;color='#316d9a' if e['recovery'] else '#e3e9ed';label='R / U' if e['recovery'] else 'NR / NQ'
            parts.append(f'<rect x="{x-8}" y="{y}" width="100" height="40" fill="{color}"/><text x="{x}" y="{y+26}" fill="'+('white' if e['recovery'] else '#182634')+f'">{label}</text>')
    parts+=['<text x="20" y="106">Selector</text><text x="20" y="161">Numeric</text>',
            '<text x="20" y="215" font-size="13">R: recovery; NR: no recovery; U: unsupported first repair; NQ: no repair request. One repeat.</text></g></svg>']
    (args.output/'outcomes.svg').write_text('\n'.join(parts)+'\n')
    from reliops.evaluation.study_readiness import forecast,check
    import csv
    manifest=ROOT/'data/manifests/scientific_freeze.json';inventory=ROOT/'data/manifests/scenario_inventory.csv'
    with inventory.open() as f: inventory_rows=list(csv.DictReader(f))
    readiness=check(json.loads(manifest.read_bytes()),inventory_rows,ROOT)
    readiness.update(manifest_sha256=sha(manifest),inventory_sha256=sha(inventory))
    write_json(args.output/'readiness.json',readiness)
    write_json(args.output/'forecast.json',forecast(plan,value,args.evidence_root))
    (args.output/'SHA256.json').unlink(missing_ok=True)
    write_json(args.output/'SHA256.json',{p.name:sha(p) for p in sorted(args.output.iterdir()) if p.is_file()})
    print(value['summary'])


if __name__=='__main__':main()
