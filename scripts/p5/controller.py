#!/usr/bin/env python3
"""Trusted P5 lifecycle on the P4 substrate. Live use needs separate authority."""
import importlib.util
import pathlib
from reliops.environment.p4_protocol import Scenario as NumericScenario
from reliops.environment.p5_protocol import Scenario, DevelopmentConfig
from reliops.environment.p5_binding import build
from reliops.environment.p5_injection import inject, patched_spec
from reliops.evaluation.p5_recovery import grade
from reliops.evaluation.p5_support import score

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('p5_p4_controller', ROOT/'scripts/p4/controller.py')
p4 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p4)


class RoutingScenario:
    @staticmethod
    def model_validate(value):
        return (Scenario if value.get('version') == 'p5-scenario-v1' else NumericScenario).model_validate(value)


class Cycle(p4.Cycle):
    scenario_model = RoutingScenario
    config_model = DevelopmentConfig
    config_path = 'configs/p5/development-v1.json'
    build_binding = staticmethod(build)
    recovery_grade = staticmethod(grade)
    support_score = staticmethod(score)

    @staticmethod
    def configure_parser(parser):
        parser.add_argument('--campaign-deadline', type=float, required=True)

    def transition(self, state, seconds):
        now = p4.campaign_clock.now()
        end = self.args.campaign_deadline
        p4.require(0 < end-self.args.admission_deadline <= 1800, 'invalid campaign cutoff interval')
        p4.require(now < end, 'campaign ceiling reached')
        if state == 'fault_activation' or (state == 'agent_diagnostic' and not getattr(self.args, 'reset_only', False)):
            p4.require(now < self.args.admission_deadline, 'new incident/diagnosis cutoff reached')
        if state == 'fault_activation':
            # Activation, diagnosis, grading, complete reset and final witness
            # cleanup. Conservative reservation is checked before dispatch.
            p4.require(end-now >= 120+300+15+120+480+480, 'full remaining lifecycle cannot fit')
        self.deadline = p4.time.monotonic()+min(seconds, end-now)
        self.machine.advance(state, self.deadline)

    def command(self, *args, **kwargs):
        # Also bounds inherited cleanup without restarting the reset clock.
        remaining = self.args.campaign_deadline-p4.campaign_clock.now()
        p4.require(remaining > 0, 'campaign ceiling reached; quarantine')
        self.deadline = min(self.deadline, p4.time.monotonic()+remaining)
        result = super().command(*args, **kwargs)
        if args[0] == 'fixture-state-export':
            p4.require(result.returncode == 0, 'state export failed; quarantine before deletion')
        return result

    def finalize(self):
        # Called while the active exception still exists, after cleanup and before
        # the one terminal inventory. Never edit an already finalized manifest.
        exc = p4.sys.exc_info()[1]
        if exc is not None:
            p4.save(self.root/'QUARANTINE.json', {'candidate': self.args.candidate,
                    'reason': type(exc).__name__, 'resume_allowed': False,
                    'cause':p4.exception_record(exc)})
        super().finalize()

    def create(self, docs):
        docs = p4.copy.deepcopy(docs)
        for doc in docs:
            if doc['kind'] == 'ConfigMap' and doc['metadata']['name'] == self.helper:
                doc['data']['common_phase.py'] = (ROOT/'scripts/p6/phase.py').read_text()
                doc['data']['phase.py'] = (ROOT/'scripts/p5/phase.py').read_text()
        return super().create(docs)

    def worker(self, mode, operation):
        response = super().worker(mode, operation)
        if mode == 'phase' and (response.get('write_uncertain') is not False or
                                response.get('write_attempted') is not True):
            p4.save(self.root/(operation['phase']+'-unconfirmed-response.json'), response)
            raise ValueError('phase write absent or uncertain')
        return response

    def inject(self, before):
        if isinstance(self.scenario, Scenario):
            return inject(self, before)
        return super().inject(before)

    def injected_spec(self, obj):
        if isinstance(self.scenario, Scenario):
            if obj['metadata']['name'] == self.scenario.service:
                return patched_spec(obj['spec'], self.scenario)
            return p4.copy.deepcopy(obj['spec'])
        return super().injected_spec(obj)


if __name__ == '__main__':
    p4.main(Cycle)
