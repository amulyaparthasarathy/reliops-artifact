"""Allowlisted projections plus conservative bounded free-text redaction."""
import re
from typing import Literal
from .contract import Strict, Text

REDACT = re.compile(r"(?i)(bearer\s|password|passwd|secret|token|api[_-]?key|credential|"
                    r"private[_ -]?key|client[_-]?key|authorization|eyJ[A-Za-z0-9_-]+\.|"
                    r"fault[_ -]?(id|label|answer|marker)|treatment|held.?out|rollback|"
                    r"baseline|fixture-probe|p2-fixture|/home/|/workspace/|/state/)")


def text(value, limit=1024, forbidden=()):
    value = str(value)
    redactions = 0
    lines = []
    for line in value.splitlines()[:200]:
        if REDACT.search(line) or any(name and name in line for name in forbidden):
            lines.append("[redacted]")
            redactions += 1
        else:
            lines.append("".join(c for c in line if c.isprintable() or c == "\t"))
    result = "\n".join(lines)
    return result[:limit], {"redacted_lines": redactions, "truncated": len(result) > limit or len(value.splitlines()) > 200}


class PortView(Strict):
    name: str
    port: int
    target_port: int | str
    protocol: Literal["TCP", "UDP", "SCTP"]


class ServiceView(Strict):
    kind: Literal["Service"] = "Service"
    name: str
    uid: str
    selector: dict[str, str]
    ports: list[PortView]
    precondition: str


class ContainerView(Strict):
    name: str
    ports: list[int]
    ready: bool
    restart_count: int
    state: str
    reason: str


class WorkloadView(Strict):
    kind: Literal["Pod", "Deployment"]
    name: str
    uid: str
    labels: dict[str, str]
    desired_replicas: int | None = None
    ready_replicas: int | None = None
    phase: str | None = None
    containers: list[ContainerView]


def labels(raw, binding):
    return {k: text(v, 63, (binding.helper_name,))[0] for k, v in (raw or {}).items() if k in binding.public_label_keys}


def service(raw, binding, precondition):
    return ServiceView(name=raw["metadata"]["name"], uid=raw["metadata"]["uid"],
        selector=labels(raw["spec"].get("selector", {}), binding),
        ports=[PortView(name=p.get("name", ""), port=p["port"],
                        target_port=p.get("targetPort", p["port"]), protocol=p.get("protocol", "TCP"))
               for p in raw["spec"]["ports"]], precondition=precondition).model_dump()


def workload(raw, binding):
    pod = raw["kind"] == "Pod"
    spec = raw["spec"] if pod else raw["spec"]["template"]["spec"]
    meta = raw["metadata"]
    status = raw.get("status", {})
    statuses = {c["name"]: c for c in status.get("containerStatuses", [])} if pod else {}
    containers = []
    for container in spec.get("containers", []):
        s = statuses.get(container["name"], {})
        state = s.get("state", {})
        state_name = next(iter(state), "unknown")
        containers.append(ContainerView(name=container["name"],
            ports=[p["containerPort"] for p in container.get("ports", [])], ready=s.get("ready", False),
            restart_count=s.get("restartCount", 0), state=state_name,
            reason=text(state.get(state_name, {}).get("reason", ""), 256, (binding.helper_name,))[0]))
    return WorkloadView(kind=raw["kind"], name=meta["name"], uid=meta["uid"],
        labels=labels(meta.get("labels", {}), binding), containers=containers,
        desired_replicas=None if pod else raw["spec"].get("replicas", 1),
        ready_replicas=None if pod else status.get("readyReplicas", 0),
        phase=text(status.get("phase", "Unknown"), 64)[0] if pod else None).model_dump()

class EndpointReference(Strict):
    name: str
    uid: str


class EndpointPort(Strict):
    name: str | None
    port: int | None
    protocol: Literal["TCP", "UDP", "SCTP"] | None


class Endpoint(Strict):
    addresses: list[str]
    ready: bool | None
    target: EndpointReference
    ports: list[EndpointPort]


class Endpoints(Strict):
    items: list[Endpoint]
    incomplete: bool


class Event(Strict):
    resource_uid: str
    observed_time: str
    reason: str
    message: str
    redacted_lines: int
    truncated: bool


class Events(Strict):
    items: list[Event]
    incomplete: bool


class Logs(Strict):
    text: str
    empty: bool
    window_start: str
    incomplete: bool
    limit_note: str
    redacted_lines: int
    truncated: bool


class Diagnostic(Strict):
    profile: Literal["tcp"]
    target: str
    port_ref: str
    uid: str
    address: str
    result: Literal["reachable", "refused", "unreachable"]
    meaning: Literal["TCP reachability only"]
