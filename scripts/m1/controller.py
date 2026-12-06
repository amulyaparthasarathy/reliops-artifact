"""Existing deterministic playbook/controller with new target count and tighter cap."""
import json
import os
import pathlib
import sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/p5'))
from m12_plan import load
base = load('m1_p5_controller', ROOT / 'scripts/p5/controller_v2.py')
p4 = base.p4


def build(*args, **kwargs):
    binding, public, versions = base.Cycle.build_binding(*args, **kwargs)
    return binding.model_copy(update={'request_limit': 32}), public, versions


class Cycle(base.Cycle):
    build_binding = staticmethod(build)

    def transition(self, state, seconds):
        if state == 'fault_activation':
            p4.require(self.args.campaign_deadline - p4.campaign_clock.now() >= 2955, 'M1 activation lifecycle reserve')
        return super().transition(state, seconds)

    def campaign_event(self, action, **data):
        module = load('m1_control_supervisor', ROOT / 'scripts/m1/supervisor.py')
        ledger = module.Ledger(self.args.batch, self.args.candidate, self.owner)
        try:
            ledger.append(action, **data)
        finally:
            ledger.close()


if __name__ == '__main__':
    from m12_plan import validate_m1
    from trusted_env import check_running, check_exec_config
    plan = json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes())
    validate_m1(plan, live=False)
    check_running(plan)
    check_exec_config(plan['kubeconfig'], plan)
    p4.main(Cycle)
