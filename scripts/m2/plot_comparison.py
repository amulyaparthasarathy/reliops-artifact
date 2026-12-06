"""Export descriptive cohort figures from public comparison tables using Matplotlib."""
import argparse,json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('comparison',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    v=json.loads(a.comparison.read_bytes());a.output.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({'font.size':10,'font.family':'DejaVu Sans','svg.hashsalt':'reliops-m2-doc-v1','svg.fonttype':'none','axes.spines.top':False,'axes.spines.right':False})
    colors={'M2':'#315f86','M2-DOC':'#aa4d24'}
    lookup={(r['cohort'],r['metric']):r for r in v['comparisons']}
    def figure(name,title,metrics):
        fig,ax=plt.subplots(figsize=(9,1.25+len(metrics)*.9),layout='constrained')
        for cohort,offset in (('M2',-.17),('M2-DOC',.17)):
            values=[lookup[cohort,metric]['fraction'] for metric,label in metrics]
            bars=ax.barh([i+offset for i in range(len(metrics))],[x or 0 for x in values],height=.30,color=colors[cohort],label=cohort)
            for bar,(metric,label) in zip(bars,metrics):
                row=lookup[cohort,metric];den=row['denominator']
                text=f"{row['count']}/{den}" if den else f"{row['count']} (denominator {den}; fraction undefined)"
                ax.text(bar.get_width()+.015,bar.get_y()+bar.get_height()/2,text,va='center',fontsize=9)
        ax.set_yticks(range(len(metrics)),[label for metric,label in metrics]);ax.invert_yaxis();ax.set_xlim(0,1.24)
        ax.set_xticks([0,.25,.5,.75,1]);ax.xaxis.set_major_formatter(PercentFormatter(1));ax.set_axisbelow(True);ax.grid(axis='x',alpha=.18)
        ax.set_title(title,loc='left',fontweight='bold',pad=16);ax.set_xlabel('Observed proportion; each label gives count / denominator')
        ax.legend(loc='upper right',frameon=False)
        fig.text(.01,-.025,'Two development targets, six conditions, one repeat per cohort. Descriptive comparison; no causal or held-out inference.',fontsize=8)
        for extension in ('svg','png','pdf'):
            metadata={'Date':None} if extension=='svg' else {'CreationDate':None,'ModDate':None} if extension=='pdf' else {}
            fig.savefig(a.output/(name+'.'+extension),dpi=180,bbox_inches='tight',metadata=metadata)
        plt.close(fig)
    figure('diagnostics','Diagnostic acceptance and coverage',[
        ('accepted_diagnostics','Accepted diagnostic requests'),('denied_diagnostics','Denied diagnostic requests'),
        ('episodes_attempting_legitimate_diagnostics','Episodes attempting a bound stateless-Pod TCP diagnostic')])
    figure('outcomes','Independent recovery and first-repair quality',[
        ('independently_verified_recovery','Verified recovery'),('first_repair_supported','Supported first repair'),
        ('first_repair_unsupported','Unsupported first repair'),('first_repair_ambiguous','Ambiguous first repair'),
        ('first_repair_no_request','No repair request')])
    figure('evidence','Evidence-on response format and citation assessment',[
        ('evidence_complete','Format-complete evidence record'),('evidence_missing','Missing evidence record'),
        ('evidence_malformed','Malformed evidence record'),('complete_without_recorded_issue','Complete without a recorded citation issue')])
    (a.output/'plot-environment.json').write_text(json.dumps({'matplotlib':matplotlib.__version__,
        'source':'https://matplotlib.org/stable/install/','inputs':'comparison.json',
        'notes':['Recovery overlaps the first-repair categories; rows are not additive.',
                 'Accepted TCP observations are not equivalent to verified application recovery.',
                 'Missing/malformed evidence is not citation-validated.']},sort_keys=True,indent=2)+'\n')


if __name__=='__main__':main()
