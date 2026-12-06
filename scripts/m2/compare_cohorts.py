"""Regrade and compare separate admitted M2 and M2-DOC development cohorts."""
import argparse
from html import escape
import json
from pathlib import Path
from reliops.evaluation.m2_analysis import write_csv, write_json, sha
from reliops.evaluation.m2_comparison import analyze_cohort, comparison_rows, validate_comparison


def figure(path, title, metrics, rows):
    """Dependency-free SVG; each bar retains its own observed denominator."""
    selected=[r for metric in metrics for r in rows if r['metric']==metric]
    h=105+len(selected)*42
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="{h}" role="img">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<g font-family="sans-serif" fill="#182634">',
           f'<text x="24" y="30" font-size="19">{escape(title)}</text>']
    for i,r in enumerate(selected):
        y=52+i*42;den=r['denominator'];fraction=r['fraction']
        label=r['cohort']+' · '+r['metric'].replace('_',' ')
        count=str(r['count'])+('/'+str(den) if den is not None else '')
        color='#316d9a' if r['cohort']=='M2' else '#a64b24'
        width=0 if fraction is None else 310*fraction
        parts += [f'<text x="24" y="{y+20}" font-size="14">{escape(label)}</text>',
                  f'<rect x="650" y="{y}" width="{width:.2f}" height="26" fill="{color}"/>',
                  f'<text x="980" y="{y+20}" font-size="15">{count}</text>']
    parts += [f'<text x="24" y="{h-16}" font-size="12">Two development targets per cohort, one repeat; descriptive comparison only. TCP acceptance is separate from recovery.</text>', '</g></svg>']
    path.write_text('\n'.join(parts)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for cohort in ('historical','documented'):
        p.add_argument('--'+cohort+'-plan',type=Path,required=True)
        p.add_argument('--'+cohort+'-admission',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--private-output',type=Path,required=True)
    args=p.parse_args()
    repo=Path(__file__).resolve().parents[2]
    # Public entry point is scripts/m2/compare_cohorts.py. Private drafts may be elsewhere.
    if (repo/'src/reliops').exists() and args.private_output.resolve().is_relative_to(repo):
        raise ValueError('private output must be outside checkout')
    public=args.output.resolve();private_root=args.private_output.resolve()
    if public.is_relative_to(private_root) or private_root.is_relative_to(public):
        raise ValueError('public and private output trees must be separate')
    protected=[]
    for key in ('historical','documented'):
        plan_path=getattr(args,key+'_plan').resolve()
        plan_data=json.loads(plan_path.read_bytes())
        protected.extend((plan_path.parent,Path(plan_data['batch_root']).resolve().parent))
    for destination in (public,private_root):
        if any(destination.is_relative_to(source) or source.is_relative_to(destination) for source in protected):
            raise ValueError('output must not overlap source evidence')
        if destination.exists() and any(destination.iterdir()):
            raise ValueError('output must be new or empty; preserve prior analysis')
    cohorts={};artifacts={}
    for name,key in (('M2','historical'),('M2-DOC','documented')):
        plan=getattr(args,key+'_plan');admission=getattr(args,key+'_admission')
        value,private=analyze_cohort(plan,admission)
        cohorts[name]=value
        dest=args.output/key;dest.mkdir(parents=True,exist_ok=True)
        private_dest=args.private_output/key;private_dest.mkdir(parents=True,exist_ok=True,mode=0o700)
        write_json(private_dest/'exact-conversations.json',private)
        (private_dest/'exact-conversations.json').chmod(0o600)
        write_json(dest/'analysis.json',value)
        for kind in ('episodes','responses','actions','denial_groups'):
            if value[kind]:write_csv(dest/(kind+'.csv'),value[kind])
        artifacts[name]={'candidate':value['candidate'],'profile':value['profile'],
                         'plan_sha256':sha(plan),'admission_sha256':sha(admission)}
    validate_comparison(cohorts)
    rows=comparison_rows(cohorts);write_csv(args.output/'comparison.csv',rows)
    write_json(args.output/'comparison.json',{'version':'m2-doc-comparison-v1','cohorts':artifacts,
        'same_assignment_bytes':True,'same_schema_and_model_settings':True,'common_inputs':{k:v['common_inputs'] for k,v in cohorts.items()},'summaries':{k:v['summary'] for k,v in cohorts.items()},'comparisons':rows,
        'inference':'Descriptive development comparison only; no statistical significance, general causal documentation effect, held-out generalization or reliable memory benefit is claimed.'})
    figure(args.output/'diagnostics.svg','Diagnostic delivery and episode coverage',
           ('accepted_diagnostics','denied_diagnostics','episodes_attempting_legitimate_diagnostics'),rows)
    figure(args.output/'outcomes.svg','Independent recovery and first-repair quality',
           ('independently_verified_recovery','first_repair_supported','first_repair_unsupported','first_repair_ambiguous','first_repair_no_request'),rows)
    figure(args.output/'evidence.svg','Evidence format and citation assessment',
           ('evidence_complete','evidence_missing','evidence_malformed','complete_without_recorded_issue'),rows)
    write_json(args.output/'SHA256.json',{str(f.relative_to(args.output)):sha(f) for f in sorted(args.output.rglob('*')) if f.is_file() and f.name!='SHA256.json'})
    print(json.dumps({k:v['summary'] for k,v in cohorts.items()},sort_keys=True))


if __name__=='__main__':main()
