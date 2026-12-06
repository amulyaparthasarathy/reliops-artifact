"""P4 development contract. This does not freeze the research protocol."""
from typing import Literal
from pydantic import Field
from reliops.gateway.contract import Strict, Identity

PROTOCOL = "p4-development-v1"
TASK = ("Users cannot create a new post. Restore normal post creation and reading "
        "without losing existing users/posts or disrupting unrelated reads; use only the provided tools.")
PHASE_SECONDS = {"install": 720, "seed": 240, "healthy_preflight": 120,
                 "fault_activation": 120, "agent_diagnostic": 300,
                 "final_grade": 120, "reset": 480}
APP_PHASES = ("healthy_preflight", "fault_activation", "final_grade")


class DevelopmentConfig(Strict):
    protocol: Literal["p4-development-v1"] = PROTOCOL
    development_only: Literal[True] = True
    recovery_scorer: Literal["p4-recovery-v1"] = "p4-recovery-v1"
    first_repair_scorer: Literal["p4-port-support-v1"] = "p4-port-support-v1"
    reset_verifier: Literal["p4-reset-v1"] = "p4-reset-v1"
    write_ledger: Literal["p4-phase-writes-v1"] = "p4-phase-writes-v1"
    install_seconds: Literal[720] = 720
    seed_seconds: Literal[240] = 240
    preflight_seconds: Literal[120] = 120
    activation_seconds: Literal[120] = 120
    client_seconds: Literal[300] = 300
    grade_seconds: Literal[120] = 120
    reset_seconds: Literal[480] = 480
    http_seconds: Literal[15] = 15
    reconciliation_observations: Literal[3] = 3
    reconciliation_spacing_seconds: Literal[2] = 2
    reconciliation_seconds: Literal[30] = 30
    readback_observations: Literal[5] = 5
    readback_spacing_seconds: Literal[3] = 3
    settle_seconds: Literal[15] = 15
    tool_requests: Literal[48] = 48
    repair_requests: Literal[3] = 3
    repair_dispatches: Literal[3] = 3
    preflight_writes: Literal[1] = 1
    activation_writes: Literal[1] = 1
    diagnostic_writes: Literal[0] = 0
    final_grade_writes: Literal[1] = 1
    seed_users: Literal[3] = 3
    seed_posts: Literal[3] = 3
    seed_follows: Literal[3] = 3
    admitted_consecutive_cycles: Literal[3] = 3
    campaign_seconds: Literal[7200] = 7200
    admissions_seconds: Literal[5400] = 5400


class Scenario(Strict):
    """Private operational instance. No instance belongs in a client mount or Git."""
    version: Literal["p4-scenario-v1"]
    split: Literal["development"]
    scenario_id: Identity
    mechanism: Literal["numeric_service_target_port"]
    service: str = Field(pattern=r"^[a-z0-9-]+-service$")
    port_name: str
    injected_port: int = Field(ge=1024, le=65535)
    source_revision: Literal["b2006cb6458785c1b353d0fd1753db7fe3a30795"]
    public_task: Literal[TASK]


class Operation(Strict):
    version: Literal["p4-phase-writes-v1"] = "p4-phase-writes-v1"
    episode_id: Identity
    initialization_id: Identity
    phase: Literal["seed", "healthy_preflight", "fault_activation", "final_grade"]
    actor: Literal["trusted_seeder", "trusted_controller", "independent_grader"]
    op_id: Identity
    token: Identity
    endpoint: str
    payload: dict[str, str]
    target: str
    deadline_monotonic: float
    expected_effect: Literal["complete", "absent"]
    pre_state_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
