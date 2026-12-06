"""P4 reset substance with explicit zero-observation denial controls."""
from .p4_reset import verify_reset as prior_verify


def verify_reset(proof):
    count = proof.get('retired_observation_count')
    if type(count) is not int or count < 0:
        return {'passed': False, 'reasons': ['retired history count missing']}
    if count == 0:
        if proof.get('old_observation_denied') is not None or proof.get('trusted_guessed_denial') is not True:
            return {'passed': False, 'reasons': ['zero-history trusted denial missing']}
        # P4's boolean means an applicable history check passed. Normalize only
        # for that verifier; preserve actual zero-history evidence unmodified.
        normalized = dict(proof, old_observation_denied=True)
    else:
        normalized = proof
    result = prior_verify(normalized)
    return dict(result, version='p6-reset-v1', retired_observation_count=count,
                observation_check='retired_observation' if count else 'not_applicable_trusted_guessed_control')
