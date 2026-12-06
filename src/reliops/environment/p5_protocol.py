"""Explicit offline development candidate. Not a study or live admission."""
from typing import Literal
from pydantic import Field
from reliops.gateway.contract import Strict, Identity
from .p4_protocol import DevelopmentConfig as P4Config, TASK

PROTOCOL = 'p5-development-v1'


class DevelopmentConfig(P4Config):
    protocol: Literal['p5-development-v1'] = PROTOCOL
    first_repair_scorer: Literal['p5-routing-support-v1'] = 'p5-routing-support-v1'
    recovery_scorer: Literal['p5-recovery-v1'] = 'p5-recovery-v1'
    observation_contract: Literal['p5-common-v1'] = 'p5-common-v1'
    playbook: Literal['p5-playbook-v1'] = 'p5-playbook-v1'
    playbook_repairs: Literal[1] = 1


class DevelopmentConfigV2(DevelopmentConfig):
    protocol: Literal['p5-development-v2'] = 'p5-development-v2'
    first_repair_scorer: Literal['p5-routing-support-v2'] = 'p5-routing-support-v2'
    playbook: Literal['p5-playbook-v2'] = 'p5-playbook-v2'


class Scenario(Strict):
    version: Literal['p5-scenario-v1'] = 'p5-scenario-v1'
    split: Literal['development'] = 'development'
    scenario_id: Identity
    mechanism: Literal['service_selector_no_match'] = 'service_selector_no_match'
    service: str = Field(pattern=r'^[a-z0-9-]+-service$')
    selector_key: Literal['service', 'app', 'app.kubernetes.io/name']
    injected_value: str = Field(pattern=r'^[a-z0-9][a-z0-9-]{0,61}[a-z0-9]$')
    source_revision: Literal['b2006cb6458785c1b353d0fd1753db7fe3a30795']
    public_task: Literal[TASK]


def development_scenario():
    """Trusted preparation only. Never put this definition in a runtime mount."""
    return Scenario(scenario_id='p5-dev-selector-001', service='compose-post-service',
                    selector_key='service', injected_value='routing-unmatched',
                    source_revision='b2006cb6458785c1b353d0fd1753db7fe3a30795', public_task=TASK)
