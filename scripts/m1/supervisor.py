"""Six deterministic target cycles using the existing P5 supervisor."""
import importlib.util
import json
import os
import pathlib
import sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/p5'))
from m12_plan import load, m1_initial, m1_initial_v2
from reliops.experiments.m12_stage import Stage
base = load('m1_base_supervisor', ROOT / 'scripts/p5/supervisor.py')
from campaign_audit import advance


class Ledger(base.Ledger):
    @staticmethod
    def initial(candidate, owner, audit=False):
        plan = json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes())
        from campaign_audit import for_plan
        initialize,_=for_plan(plan)
        return initialize(candidate,owner,audit)
    advance = staticmethod(advance)

    def append(self, action, *, clock=None, **data):
        if action == 'attempt':
            plan = json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes())
            # Validate reducer eligibility before reserving; reserve before dispatch.
            self.advance(self.state, action, clock=clock or base.clock_module.sample(), **data)
            stage = Stage(plan['m12']['stage_ledger'])
            try:
                stage.allocate_cycle(self.state['candidate'], data['root'], json.loads(pathlib.Path(plan[data['mechanism']+'_scenario']).read_bytes())['scenario_id'])
            finally:
                stage.close()
        return super().append(action, clock=clock, **data)


verify_closure = base.verify_closure
controller_command = base.controller_command
shutdown_evidence = base.shutdown_evidence
Supervisor = base.Supervisor
if __name__ == '__main__':
    base.main(Ledger)
