#!/usr/bin/env python3
"""Independently regrade collected evidence, then durably retire unused authority."""
import argparse,pathlib,sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'p5'))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from admit import aggregate
from reliops.agent.shared_a_accounting import SharedLedger
from reliops.gateway.contract import decode,digest,encode
from recovery_stop import save

def main():
    p=argparse.ArgumentParser();p.add_argument('plan',type=pathlib.Path);p.add_argument('output',type=pathlib.Path)
    a=p.parse_args();plan=decode(a.plan.read_bytes())
    result=aggregate(pathlib.Path(plan['batch_root']),plan['candidate'],plan['owner'],plan)
    ledger=SharedLedger(plan['shared_a']['task_ledger'])
    try:
        completed=[e for e in ledger.events if e['event']=='shared_complete']
        receipt=completed[0] if completed else ledger.complete(digest(result))
        if receipt['evidence']!=digest(result):raise ValueError('completion evidence changed')
        save(a.output,{'version':'shared-a-task-complete-v1','candidate':plan['candidate'],
                      'admission':result,'accounting_receipt':receipt,'execution_authority_ended':True})
    finally:ledger.close()
if __name__=='__main__':main()
