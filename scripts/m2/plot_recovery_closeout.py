#!/usr/bin/env python3
"""Plot sanitized descriptive failed-stage data; no cohort-effect comparison."""
import argparse
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def plot(root):
    d=json.loads((root/'analysis.json').read_bytes())
    assert d['new_m2_doc']['comparison'] is None and not d['failed_candidate_three']['pooled']
    plt.rcParams.update({'svg.hashsalt':'reliops-retired-recovery-v1','font.size':10})
    fig,axes=plt.subplots(1,2,figsize=(11,4.3),layout='constrained')
    rows=d['failed_candidate_three']['rows']
    axes[0].bar(range(7),[r['native_requests'] for r in rows],color='#356b9a')
    axes[0].set_xticks(range(7),[f"{r['target']}\n{r['condition']}" for r in rows],fontsize=8)
    axes[0].set_ylabel('Evaluated native requests')
    axes[0].set_title('Seven failed-candidate local outcomes\nExcluded from an admitted cohort')
    ts=d['normal_zero_model_lifecycles']
    for i,(key,label,color) in enumerate([('publication_seconds','Startup publication','#356b9a'),('power_seconds','Stopped/zero proof','#a57624'),('audit_seconds','Finite audit','#43836a')]):
        axes[1].bar([x+(i-1)*.24 for x in range(2)],[r[key]/60 for r in ts],width=.24,label=label,color=color)
    axes[1].set_xticks([0,1],['Candidate 3','Candidate 4'])
    axes[1].set_ylabel('Minutes since campaign allocation')
    axes[1].set_title('Normal zero-model lifecycle milestones\nCumulative, overlapping intervals')
    axes[1].legend(fontsize=8)
    output=root/'descriptive-results.svg'
    fig.savefig(output,metadata={'Date':None})
    output.write_text('\n'.join(line.rstrip() for line in output.read_text().splitlines())+'\n')
    plt.close(fig)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path)
    plot(p.parse_args().root)
