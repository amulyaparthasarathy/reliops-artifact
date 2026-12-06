"""Trusted installation/fixture integration boundary (never staged to the actor).

fixture_adapter.Fixture(installation: dict, run_dir: Path, lane: str)
  lane is 'baseline' or 'episode'; create disjoint, opaque namespaces. The
  constructor is read-only and must support reattachment after interruption.
  installation['application']['chart'] identifies the verified chart.
  healthy() -> {'healthy': True, ...private evidence references...}
  activate() -> {'activated': True, ...}; numeric development fault only.
  gateway() -> {'config': Path, 'public': Path, 'audit': Path}. All three
    are private dirs strictly underneath run_dir. config contains only
    binding.json, connection.json, ca.crt and token (scoped gateway SA);
    public contains only session.json (binding.public() plus capability);
    audit is empty. Use p5-playbook-v2 for baseline and M2-DOC for episode.
  grade_inputs(outcome: dict) -> {'report': dict, 'phase_events': list}.
    Revoke access, settle, capture native evidence, perform writer retirement
    before returning delayed_write_recovery.grade inputs. Controller reads
    gateway events independently from audit/events.jsonl after gateway exit.
  closeout() -> {'cleanup_complete': True, 'reset_verified': True, 'old_access_denied': True,
    'protected_state_verified': True, ...private proof references...}. Restart
    from persisted fixture identities; no second activation or actor attempt.

Validation: retain the real Fixture, Roles, controller, actor/relay, worker and
    graders in integration. Inject only Azure, Kubernetes/application and
    provider transport at the external edges, not decisions or grades.
"""

from reliops.environment.p4_protocol import Scenario, TASK

PROFILE = 'm2-doc-six-condition-v1'
EXPERIMENT = 'm2-doc-development-v1'
CONDITION = 'B'
SCENARIO = 'numeric'


def scenario():
    return Scenario(version='p4-scenario-v1', split='development', scenario_id='p4-dev-routing-001',
                    mechanism='numeric_service_target_port', service='compose-post-service', port_name='9090',
                    injected_port=65000, source_revision='b2006cb6458785c1b353d0fd1753db7fe3a30795', public_task=TASK)
