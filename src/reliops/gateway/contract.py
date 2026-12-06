"""Public syntax is separate from authorization; repairs have no target enums."""
import hashlib
import json
import math
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

VERSION = "p3-1"
INPUT_LIMIT = 16 * 1024
OUTPUT_LIMIT = 64 * 1024
RAW_LIMIT = 256 * 1024
PAYLOAD_LIMIT = 40 * 1024
REQUEST_LIMIT = 128
JOURNAL_LIMIT = 32 * 1024 * 1024
SESSION_SECONDS = 1800
TOOL_SECONDS = 30
TCP_SECONDS = 5
Text = Annotated[str, StringConstraints(max_length=256)]
Identity = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else encode(value)).hexdigest()


def decode(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    def number(value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("nonfinite JSON")
        return result
    try:
        result = json.loads(raw, object_pairs_hook=pairs, parse_float=number,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    except RecursionError:
        raise ValueError("JSON nesting limit") from None
    stack = [(result, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > 64:
            raise ValueError("JSON nesting limit")
        if isinstance(item, dict):
            stack.extend((value, depth + 1) for value in item.values())
        elif isinstance(item, list):
            stack.extend((value, depth + 1) for value in item)
    return result


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


class Empty(Strict):
    pass


class Target(Strict):
    target: Text


class Logs(Target):
    container: Text


class Diagnostic(Target):
    profile: Text
    port_ref: Text


class Lookup(Strict):
    observation_id: Identity


class Repair(Target):
    precondition: Text


class Port(Repair):
    port_ref: Text
    target_port: int


class Selector(Repair):
    selector: dict[Text, Text]


ARGS = {"list_workloads": Empty, "inspect_service": Target, "inspect_endpoints": Target,
        "inspect_workload": Target, "read_logs": Logs, "read_events": Empty,
        "run_diagnostic": Diagnostic, "read_observation": Lookup,
        "set_service_target_port": Port, "set_service_selector": Selector}
MUTATIONS = {"set_service_target_port", "set_service_selector"}


class Request(Strict):
    kind: Literal["request"]
    request_id: Identity
    capability: Annotated[str, StringConstraints(min_length=32, max_length=128)]
    tool: Text
    arguments: dict

    @model_validator(mode="after")
    def shape(self):
        if self.tool not in ARGS:
            raise ValueError("unknown tool")
        ARGS[self.tool].model_validate(self.arguments)
        return self


class Receipt(Strict):
    kind: Literal["receipt"]
    capability: Annotated[str, StringConstraints(min_length=32, max_length=128)]
    observation_id: Identity
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    occurrence: Identity


class Resource(Strict):
    kind: Literal["Service", "Deployment", "Pod"]
    name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,252}$")]
    uid: Text
    role: Literal["stateless", "database"]
    labels: dict[str, str]
    ports: dict[str, int]
    containers: list[str] = []
    address: str | None = None
    mutable: bool = False


class Binding(Strict):
    experiment_id: Identity
    session_id: Identity
    initialization_id: Identity
    episode_id: Identity
    namespace: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
    actor: Literal["deterministic_client", "model_actor"]
    execution_profile: Literal["p6-openrouter-a-v2", "p6-openai-a-v3", "p6-openai-a-p5-v1", "p7-no-memory-v1", "m2-six-condition-v1", "m2-doc-six-condition-v1"] | None = Field(default=None, exclude_if=lambda v: v is None)
    request_limit: Literal[32] | None = Field(default=None, exclude_if=lambda v: v is None)
    observation_contract: Literal["p5-common-v1"] | None = Field(default=None, exclude_if=lambda v: v is None)
    phase: Literal["healthy_preflight", "fault_activation", "agent_diagnostic", "final_grade", "p3_validation"]
    time_floor: str
    expires_at: str
    capability_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    precondition_key: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    resources: dict[Identity, Resource]
    public_label_keys: list[str]
    prohibited_labels: list[dict[str, str]]
    helper_namespace: str
    helper_name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]

    @model_validator(mode="after")
    def safety(self):
        from datetime import datetime
        shared = self.execution_profile == "p6-openai-a-p5-v1"
        p7 = self.execution_profile == 'p7-no-memory-v1'
        m2 = self.execution_profile in ('m2-six-condition-v1','m2-doc-six-condition-v1')
        expected_m2 = {'m2-six-condition-v1':'m2-development-v1', 'm2-doc-six-condition-v1':'m2-doc-development-v1'}
        if (m2 and self.experiment_id != expected_m2[self.execution_profile]) or (not m2 and self.experiment_id in expected_m2.values()):
            raise ValueError('M2 experiment/profile mismatch')
        if p7 != (self.experiment_id == 'p7-development-v1'):
            raise ValueError('P7 experiment/profile mismatch')
        if shared != (self.experiment_id == "shared-a-development-v1"):
            raise ValueError("shared-A experiment/profile mismatch")
        if (self.experiment_id in ("p5-development-v1", "p5-development-v2", "shared-a-development-v1", "p7-development-v1", "m2-development-v1", "m2-doc-development-v1")) != (self.observation_contract == "p5-common-v1"):
            raise ValueError("P5 experiment/observation contract mismatch")
        if self.observation_contract and self.actor != "deterministic_client" and not (shared or p7 or m2):
            raise ValueError("P5 model profile mismatch")
        if (self.actor == "model_actor") != (self.execution_profile is not None):
            raise ValueError("actor/profile mismatch")
        if not (shared or p7 or m2) and (self.execution_profile is not None) != (self.experiment_id == "p6-development-v1"):
            raise ValueError("P6 experiment/profile mismatch")
        if datetime.fromisoformat(self.time_floor).tzinfo is None or datetime.fromisoformat(self.expires_at).tzinfo is None:
            raise ValueError("timezone required")
        if len(self.resources) > 200 or not 1 <= len(self.public_label_keys) <= 4:
            raise ValueError("binding bounds")
        if len({(r.kind, r.name) for r in self.resources.values()}) != len(self.resources):
            raise ValueError("duplicate resource")
        if any(r.mutable and (r.kind != "Service" or r.role != "stateless") for r in self.resources.values()):
            raise ValueError("only stateless Services mutable")
        return self

    def public(self):
        return {"episode_id": self.episode_id, "tools": list(ARGS),
                "resources": {k: {"kind": v.kind, "name": v.name, "role": v.role,
                                   "ports": v.ports, "containers": v.containers}
                              for k, v in self.resources.items()},
                "public_label_keys": self.public_label_keys}
