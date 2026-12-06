"""Observation-driven development client. Contains no scenario or repair answer."""
import sys
import time
from .client import Receiver
from .contract import INPUT_LIMIT, OUTPUT_LIMIT, decode, encode
from .wire import receive, send


class StopDiagnosis(RuntimeError):
    pass


class Channel:
    def __init__(self, config):
        self.config = config
        self.receiver = Receiver(config["episode_id"], config["capability"])
        self.stop = time.monotonic() + 300
        self.requests = 0

    def call(self, tool, arguments):
        if self.requests >= 48 or time.monotonic() >= self.stop:
            raise StopDiagnosis("development request/time limit")
        self.requests += 1
        rid = "p4_request_" + str(self.requests)
        send(1, {"kind": "request", "request_id": rid, "capability": self.config["capability"],
                 "tool": tool, "arguments": arguments}, INPUT_LIMIT, min(self.stop, time.monotonic()+30))
        response = receive(0, OUTPUT_LIMIT, min(self.stop, time.monotonic()+35))
        receipt = self.receiver.accept(response)
        payload = decode(self.receiver.history[receipt["observation_id"]])
        if payload["request_id"] != rid:
            raise StopDiagnosis("unexpected response identity")
        send(1, receipt, INPUT_LIMIT, min(self.stop, time.monotonic()+5))
        print(encode({"observation_id": receipt["observation_id"], "payload": payload}).decode(),
              file=sys.stderr, flush=True)
        result = payload["result"]
        if result.get("outcome") not in ("read", "applied", "noop") or result.get("incomplete"):
            raise StopDiagnosis("unavailable/incomplete observation or unconfirmed repair")
        return result.get("data", result)


def diagnose(catalog, call):
    """Use declarations only to choose a probe; positive TCP is required to repair."""
    workloads = call("list_workloads", {})
    if workloads.get("incomplete") is not False:
        raise StopDiagnosis("incomplete inventory")
    candidates = []
    for ref, resource in sorted(catalog.items()):
        if resource["kind"] != "Service" or resource["role"] != "stateless":
            continue
        service = call("inspect_service", {"target": ref})
        selector = service["selector"]
        matching = [w for w in workloads["items"] if w["role"] == "stateless" and selector and
                    all(w["labels"].get(k) == v for k, v in selector.items())]
        if len(matching) != 1 or len(service["ports"]) != 1:
            continue
        deployment = matching[0]
        declared = {p for c in deployment["containers"] for p in c["ports"]}
        port = service["ports"][0]
        if (len(declared) == 1 and type(port["target_port"]) is int and
                port["protocol"] == "TCP" and port["target_port"] not in declared):
            candidates.append((ref, service, port, next(iter(declared))))
    # Declarations choose probes, not the repair. A chart can contain an
    # unrelated declaration mismatch; require exactly one demonstrated listener.
    supported = []
    for candidate in candidates:
        if probe_candidate(candidate, catalog, call):
            supported.append(candidate)
    if len(supported) != 1:
        raise StopDiagnosis("no unique positively verified routing anomaly")
    ref, service, port, proposed = supported[0]
    # A second inspection supplies a fresh CAS handle and rejects changing evidence.
    current = call("inspect_service", {"target": ref})
    if any(current[k] != service[k] for k in ("uid", "selector", "ports")):
        raise StopDiagnosis("Service changed during diagnosis")
    port_ref = port["name"] or str(port["port"])
    return call("set_service_target_port", {"target": ref, "port_ref": port_ref,
                "target_port": proposed, "precondition": current["precondition"]})


def probe_candidate(candidate, catalog, call):
    ref, service, port, proposed = candidate
    endpoints = call("inspect_endpoints", {"target": ref})
    if endpoints.get("incomplete") is not False or len(endpoints["items"]) != 1:
        raise StopDiagnosis("endpoint evidence incomplete or not unique")
    endpoint = endpoints["items"][0]
    destinations = [p["port"] for p in endpoint["ports"] if p["protocol"] == "TCP" and
                    (p["name"] or "") == port["name"]]
    if endpoint["ready"] is not True or destinations != [port["target_port"]]:
        raise StopDiagnosis("endpoint destination/ready evidence conflicts")
    pods = [(r, p) for r, p in catalog.items() if p["kind"] == "Pod" and
            p["role"] == "stateless" and p["name"] == endpoint["target"]["name"]]
    if len(pods) != 1:
        raise StopDiagnosis("backend identity unavailable")
    pod_ref, public_pod = pods[0]
    pod = call("inspect_workload", {"target": pod_ref})
    if (pod["uid"] != endpoint["target"]["uid"] or pod["phase"] != "Running" or
            not pod["containers"] or not all(c["ready"] for c in pod["containers"]) or
            not all(pod["labels"].get(k) == v for k, v in service["selector"].items()) or
            proposed not in {p for c in pod["containers"] for p in c["ports"]}):
        raise StopDiagnosis("backend readiness/port/selector conflicts")
    references = [r for r, p in public_pod["ports"].items() if p == proposed]
    if len(references) != 1:
        raise StopDiagnosis("ambiguous diagnostic port reference")
    tcp = call("run_diagnostic", {"target": pod_ref, "profile": "tcp", "port_ref": references[0]})
    if (tcp.get("port") != proposed or tcp["uid"] != pod["uid"] or
            endpoint["addresses"] != [tcp["address"]]):
        raise StopDiagnosis("TCP proof identity conflicts")
    if tcp["result"] == "refused":
        return False
    if tcp["result"] != "reachable":
        raise StopDiagnosis("TCP proof unavailable")
    return True


def run(config):
    if set(config) != {"mode", "episode_id", "capability", "task", "resources"} or config["mode"] != "p4":
        raise ValueError("invalid public P4 session")
    channel = Channel(config)
    diagnose(config["resources"], channel.call)
