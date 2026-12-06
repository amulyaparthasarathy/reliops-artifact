"""Generate report figures from a hash-verified sanitized matrix export."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def plot(source, destination):
    sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
    expected=json.loads((source/'export-hashes.json').read_bytes())
    if any(sha(source/name)!=digest for name,digest in expected.items()):
        raise ValueError('changed matrix export')
    with (source/'episodes.csv').open() as f: episodes=list(csv.DictReader(f))
    with (source/'phase-intervals.csv').open() as f: phases=list(csv.DictReader(f))
    meta=json.loads((source/'summary.json').read_bytes())
    labels=('A','B','C+','C-','D+','D-')
    targets=('selector','numeric')
    slots={(e['target'],e['condition']):e for e in episodes}
    if len(episodes)!=len(slots) or set(slots)!={(t,c) for t in targets for c in labels}:
        raise ValueError('incomplete pairing')
    destination.mkdir(mode=0o700)
    plt.rcParams.update({'svg.hashsalt':'reliops-matrix-v1','svg.fonttype':'none','axes.spines.top':False,
                         'axes.spines.right':False,'font.size':10})
    fig,(matrix,interval)=plt.subplots(2,1,figsize=(9,6.0),height_ratios=(1.1,1.6),layout='constrained')
    title='Completion M2-DOC' if meta['cohort']=='M2_DOC_completion' else 'Original M2'
    matrix.set(title=title+' development episodes',xlim=(-.5,5.5),ylim=(1.5,-.5))
    matrix.set_xticks(range(6),labels);matrix.set_yticks(range(2),targets)
    matrix.tick_params(length=0)
    for i,t in enumerate(targets):
        for j,c in enumerate(labels):
            e=slots[t,c]; recovered=e['recovery']=='True'
            matrix.add_patch(plt.Rectangle((j-.5,i-.5),1,1,color='#397ba3' if recovered else '#e7eef2',ec='white'))
            support={'no_request':'no request','ambiguous':'ambiguous','supported':'supported','unsupported':'unsupported'}[e['support']]
            matrix.text(j,i,('Recovered' if recovered else 'No recovery')+'\n'+support,ha='center',va='center',
                        fontsize=8,color='white' if recovered else '#132734')
    for spine in matrix.spines.values():spine.set_visible(False)
    names=('install','seed','fault_activation','actor_active','reset')
    selected={n:[float(r['seconds']) for r in phases if r['interval']==n and r['seconds']] for n in names}
    for i,n in enumerate(names):
        vals=selected[n]
        if not vals:continue
        interval.scatter(vals,[i]*len(vals),s=26,color='#78aabe',alpha=.6)
        interval.plot([median(vals)],[i],'|',mew=3,ms=15,color='#123b52')
    interval.set_yticks(range(len(names)),['Install','Seed','Fault activation','Actor active','Local reset'])
    interval.invert_yaxis();interval.grid(axis='x',alpha=.15)
    interval.set_title('Measured episode intervals',loc='left')
    interval.set_xlabel('Seconds per episode. The tick marks the median. Intervals can overlap.')
    fig.savefig(destination/'matrix.svg',metadata={'Date':None})
    fig.savefig(destination/'matrix.png',dpi=180)
    fig.savefig(destination/'matrix.pdf',metadata={'CreationDate':None,'ModDate':None})
    plt.close(fig)
    (destination/'figure-input.json').write_text(json.dumps({'export_sha256':sha(source/'export-hashes.json'),
        'plotter_sha256':sha(Path(__file__)),'matplotlib':matplotlib.__version__},sort_keys=True)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path);parser.add_argument('destination',type=Path)
    args=parser.parse_args();plot(args.source,args.destination)
