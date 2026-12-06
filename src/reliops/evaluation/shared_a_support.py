"""Same support rules and delivery boundary, explicitly bound to shared A."""
from .p5_support_v2 import score as common_score

def score(events):
    return common_score(events,experiment_id='shared-a-development-v1')
