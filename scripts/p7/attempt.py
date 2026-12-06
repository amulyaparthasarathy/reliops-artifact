"""Independent P7 disposition using the same common recovery/support rules."""
import importlib.util,pathlib
from reliops.agent.p7_policy import PROFILE,EXPERIMENT
from reliops.evaluation.p5_support_v2 import score
ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('p7_common_attempt',ROOT/'scripts/shared_a/attempt.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)

def classify(root,exit_code,witness=False):
    return base.classify(root,exit_code,witness,profile=PROFILE,experiment_id=EXPERIMENT,
                         support_scorer=lambda events:score(events,experiment_id=EXPERIMENT))
