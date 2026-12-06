# Trusted environment and reset

This package records trusted episode phases, controls fault activation and checks the evidence required for a fresh successor. The [reset verifier](p4_reset.py) evaluates absence of the retired resources and access, protected shared state and a healthy new fixture. The actor receives bounded observations through the gateway.

The portable [fixture adapter](../../../scripts/portable/fixture_adapter.py) connects the installed application to these lifecycle operations. Its [interface](../../../scripts/portable/run_contract.py) defines healthy, activate, gateway, grade-input and closeout results. See the [fixture proof tests](../../../tests/portable/test_fixture_proof.py).
