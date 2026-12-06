"""M2 treatments on the existing application, independent graders and resets."""
import importlib.util
import pathlib
import sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/p5'))
sys.path.insert(1, str(ROOT / 'scripts/m12'))
from m12_plan import load
base = load('m2_shared_controller', ROOT / 'scripts/shared_a/controller.py')
from reliops.agent.m2_protocol import PROFILE, EXPERIMENT
import os
if os.environ.get('P5_PLAN'):
    import json
    from reliops.agent.m2_profiles import protocol
    configured=json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes())
    if 'm2' in configured:
        selected=protocol(configured['shared_a']['profile'])
        PROFILE,EXPERIMENT=selected.PROFILE,selected.EXPERIMENT
from reliops.agent.m2_accounting import M2Ledger
from reliops.evaluation.p5_support_v2 import score
from reliops.gateway.contract import digest
p4 = base.p4


common = load('m2_common_write',ROOT/'scripts/m12/controller.py')


class Cycle(common.CommonWriteContract,base.Cycle):
    actor_kind='model'

    def create(self,docs):
        import copy
        docs=copy.deepcopy(docs)
        for doc in docs:
            if doc['kind']=='ConfigMap' and doc['metadata']['name']==self.helper:
                doc['data']['delayed_phase.py']=(ROOT/'scripts/m12/phase.py').read_text()
        return super().create(docs)

    execution_profile = PROFILE
    experiment_id = EXPERIMENT
    support_score = staticmethod(lambda events: score(events, experiment_id=EXPERIMENT))

    def campaign_event(self, action, **data):
        module = load('m2_supervisor_control', ROOT / 'scripts/m2/supervisor.py')
        ledger = module.Ledger(self.args.batch, self.args.candidate, self.owner)
        try:
            ledger.append(action, **data)
        finally:
            ledger.close()
        if action == 'reset':
            cost = M2Ledger(self.args.task_ledger)
            try:
                closed = {e['attempt'] for e in cost.events if e['event'] == 'shared_episode_closed'}
                prior = [e for e in cost.events if e['event'] == 'shared_local_cleanup' and e['attempt'] not in closed]
                base.require(len(prior) == 1, 'M2 predecessor accounting ambiguous')
                cost.close_episode(prior[0]['attempt'], disposition='valid', reset_complete=True,
                                   evidence=digest((self.root / 'pre-injection-reset.json').read_bytes()))
            finally:
                cost.close()


if __name__ == '__main__':
    import json, os
    from trusted_env import check_running, check_exec_config
    from m2_plan import validate
    plan = json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes()); validate(plan)
    check_running(plan); check_exec_config(plan['kubeconfig'], plan)
    p4.main(Cycle)
