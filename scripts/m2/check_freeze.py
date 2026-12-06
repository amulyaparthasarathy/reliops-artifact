"""Check the existing scientific-freeze inventory offline; 2 means unready."""
import argparse
import csv
from pathlib import Path
from reliops.evaluation.study_readiness import check
from reliops.evaluation.m2_analysis import load,write_json,sha
ROOT=Path(__file__).resolve().parents[2]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,default=ROOT/'data/manifests/scientific_freeze.json')
    p.add_argument('--inventory',type=Path,default=ROOT/'data/manifests/scenario_inventory.csv')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    with a.inventory.open() as f:inventory=list(csv.DictReader(f))
    result=check(load(a.manifest),inventory,ROOT)
    result.update(manifest_sha256=sha(a.manifest),inventory_sha256=sha(a.inventory))
    write_json(a.output,result)
    print('scientifically_ready:',result['scientifically_ready'],'gaps:',len(result['gaps']))
    return 0 if result['scientifically_ready'] else 2


if __name__=='__main__':raise SystemExit(main())
