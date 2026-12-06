#!/usr/bin/env python3
"""P7 condition binding on the unchanged admitted application/reset controller."""
import importlib.util,pathlib,sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/p5'))
spec=importlib.util.spec_from_file_location('p7_shared_controller',ROOT/'scripts/shared_a/controller.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
from reliops.agent.p7_policy import PROFILE,EXPERIMENT
from reliops.agent.p7_accounting import P7Ledger
from reliops.evaluation.p5_support_v2 import score
from reliops.gateway.contract import digest
p4=base.p4


class Cycle(base.Cycle):
    execution_profile=PROFILE
    experiment_id=EXPERIMENT
    support_score=staticmethod(lambda events:score(events,experiment_id=EXPERIMENT))

    def campaign_event(self,action,**data):
        spec=importlib.util.spec_from_file_location('p7_supervisor_control',ROOT/'scripts/p7/supervisor.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        ledger=module.Ledger(self.args.batch,self.args.candidate,self.owner)
        try:ledger.append(action,**data)
        finally:ledger.close()
        if action=='reset':
            cost=P7Ledger(self.args.task_ledger)
            try:
                closed={e['attempt'] for e in cost.events if e['event']=='shared_episode_closed'}
                prior=[e for e in cost.events if e['event']=='shared_local_cleanup' and e['attempt'] not in closed]
                base.require(len(prior)==1,'P7 predecessor accounting ambiguous')
                cost.close_episode(prior[0]['attempt'],disposition='valid',reset_complete=True,
                                   evidence=digest((self.root/'pre-injection-reset.json').read_bytes()))
            finally:cost.close()


if __name__=='__main__':
    import json,os
    from trusted_env import check_running,check_exec_config
    from p7_plan import validate
    plan=json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes());validate(plan)
    check_running(plan);check_exec_config(plan['kubeconfig'],plan)
    p4.main(Cycle)
