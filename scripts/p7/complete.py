#!/usr/bin/env python3
"""Independent complete comparison, then irreversible P7 authority retirement."""
import argparse,pathlib,sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/p5'))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from admit import aggregate
from reliops.agent.p7_accounting import P7Ledger
from reliops.agent.p7_stage import Stage
from reliops.gateway.contract import decode,digest
from recovery_stop import save

def main():
    parser=argparse.ArgumentParser();parser.add_argument('plan',type=pathlib.Path);parser.add_argument('output',type=pathlib.Path)
    a=parser.parse_args();plan=decode(a.plan.read_bytes())
    result=aggregate(pathlib.Path(plan['batch_root']),plan['candidate'],plan['owner'],plan)
    ledger=P7Ledger(plan['shared_a']['task_ledger'])
    try:receipt=ledger.complete(digest(result))
    finally:ledger.close()
    stage=Stage(plan['p7']['stage_ledger'])
    try:
        if stage.unsettled_starts():raise ValueError('P7 unsettled exposure')
        retired=stage.append('p7_stage_retired',reason='both matched mechanism comparisons independently admitted',
                             evidence=digest(result),no_transfer_to_later_stages=True,execution_authority_ended=True)
    finally:stage.close()
    save(a.output,{'version':'p7-task-complete-v1','candidate':plan['candidate'],'admission':result,
                   'model_receipt':receipt,'stage_retirement':retired,'execution_authority_ended':True})

if __name__=='__main__':main()
