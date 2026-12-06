"""Serial M2 allocations on the existing trusted supervisor and closeout."""
import json, os, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/p5'))
from m12_plan import load
from reliops.experiments.m12_stage import Stage
base = load('m2_common_supervisor', ROOT / 'scripts/shared_a/supervisor.py')
audit = load('m2_audit', ROOT / 'scripts/m2/campaign_audit.py')


class Ledger(base.Ledger):
    initial = staticmethod(audit.initial)
    advance = staticmethod(audit.advance)

    def __init__(self, root, candidate, owner, audit=None):
        plan_path = os.environ.get('P5_PLAN')
        plan = json.loads(pathlib.Path(plan_path).read_bytes()) if plan_path else {}
        self.initial = globals()['audit'].for_plan(plan)[0]
        super().__init__(root,candidate,owner,audit)

    def append(self, action, *, clock=None, **data):
        if action == 'attempt':
            plan = json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes())
            self.advance(self.state, action, clock=clock or base.clock_module.sample(), **data)
            target = json.loads(pathlib.Path(plan[data['mechanism'] + '_scenario']).read_bytes())['scenario_id']
            stage = Stage(plan['m12']['stage_ledger'])
            try:
                stage.allocate_cell(self.state['candidate'], data['root'], target, data['condition'])
            finally:
                stage.close()
        return super().append(action, clock=clock, **data)


Supervisor = base.Supervisor
controller_command = base.controller_command
verify_closure = base.verify_closure
if __name__ == '__main__':
    base.main()
