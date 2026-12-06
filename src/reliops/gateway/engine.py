"""Serial policy, dispatch, immutable observations and durable receipt accounting."""
import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from . import sanitize
from .contract import (MUTATIONS, PAYLOAD_LIMIT, REQUEST_LIMIT, SESSION_SECONDS, TOOL_SECONDS,
                       Binding, Receipt, Request, decode, digest, encode)
from .journal import AuditFailure, utc
from .kube import APIError, RawLimit, P5_WORKLOAD_RAW_LIMIT, endpoint_slice


class Denied(RuntimeError):
    pass


class Engine:
    def __init__(self, binding: Binding, api, journal):
        self.b, self.api, self.j = binding, api, journal
        self.lock = threading.Lock()
        self.requests, self.observations, self.offers = {}, {}, {}
        self.delivered, self.receipts = set(), set()
        self.pending = set()
        self.revoked = False
        self.halted = False
        self.started = time.monotonic()
        self.attempts = 0
        self.p6 = binding.execution_profile in ("p6-openrouter-a-v2", "p6-openai-a-v3", "p6-openai-a-p5-v1", "p7-no-memory-v1", "m2-six-condition-v1", "m2-doc-six-condition-v1")
        self.p5 = binding.experiment_id in ("p5-development-v1", "p5-development-v2", "shared-a-development-v1", "p7-development-v1", "m2-development-v1", "m2-doc-development-v1")
        self.p4 = binding.experiment_id == "p4-development-v1" or self.p6 or self.p5
        self.session_seconds = 600 if self.p6 else (300 if self.p4 else SESSION_SECONDS)
        self.request_limit = min(binding.request_limit or REQUEST_LIMIT, 32 if self.p6 else (48 if self.p4 else REQUEST_LIMIT))
        for e in journal.events:
            self.fold(e)
        # Only read-only reconciliation; never dispatch saved intentions again.
        for rid, state in list(self.requests.items()):
            if "result" not in state:
                result = {"outcome": "unknown" if state.get("intent") else "error",
                          "reason": "restart_unfinished_dispatch" if state.get("intent") else "restart_before_dispatch",
                          "observed_effect": "unknown" if state.get("intent") else "absent"}
                self.event("outcome", rid, result=result)
                if state.get("intent"):
                    self.reconcile(rid, state)
            if "observation" not in state:
                self.prepare(rid, state["result"])

    def event(self, kind, rid=None, **fields):
        e = self.j.append(kind, rid, **fields)
        self.fold(e)
        return e

    def fold(self, e):
        kind, rid = e["event"], e.get("request_id")
        if kind in ("repair_request", "read_request"):
            self.requests[rid] = {"fingerprint": e["fingerprint"], "tool": e["tool"],
                                  "arguments": e["arguments"]}
        elif kind == "dispatch_intent":
            self.requests[rid]["intent"] = e
        elif kind == "outcome":
            self.requests[rid]["result"] = e["result"]
        elif kind == "prepared":
            obs = e["observation"]
            self.observations[obs["observation_id"]] = obs
            self.requests[rid]["observation"] = obs["observation_id"]
            self.pending.add(obs["observation_id"])
        elif kind == "lookup":
            self.requests[rid]["observation"] = e["observation_id"]
        elif kind == "offered":
            self.offers[e["occurrence"]] = (e["observation_id"], e["sha256"])
            self.pending.add(e["observation_id"])
        elif kind == "delivered":
            self.delivered.add(e["observation_id"])
            self.pending.discard(e["observation_id"])
            self.receipts.add(e["occurrence"])
        elif kind == "revoked":
            self.revoked = True
        if kind in ("repair_request", "read_request", "malformed", "id_misuse", "denied_capability") or (self.p4 and kind == "duplicate"):
            self.attempts += 1

    def authorize(self, capability):
        if (self.revoked or self.halted or datetime.now(timezone.utc) >= datetime.fromisoformat(self.b.expires_at)
            or time.monotonic() - self.started > self.session_seconds
            or not hmac.compare_digest(digest(capability.encode()), self.b.capability_sha256)):
            raise Denied("capability unavailable")

    def precondition(self, raw):
        meta = raw["metadata"]
        value = encode([self.b.episode_id, self.b.initialization_id, self.b.namespace,
                        meta["name"], meta["uid"], meta["resourceVersion"]])
        return hmac.new(bytes.fromhex(self.b.precondition_key), value, hashlib.sha256).hexdigest()

    def resource(self, reference, kinds=None):
        r = self.b.resources.get(reference)
        if r is None or (kinds and r.kind not in kinds):
            raise Denied("target outside binding")
        return r

    def current(self, r):
        raw = self.api.get(r)
        if raw["metadata"]["uid"] != r.uid:
            raise Denied("stale resource binding")
        return raw

    def handle(self, value):
        if not self.lock.acquire(blocking=False):
            raise Denied("request already in flight")
        try:
            self.j.reserve()
            if self.attempts >= self.request_limit:
                self.revoke("request_limit")
                raise Denied("request cap")
            try:
                req = Request.model_validate(value)
            except Exception:
                self.event("malformed", diagnostic="invalid envelope or arguments")
                return {"error": "malformed"}
            try:
                self.authorize(req.capability)
            except Denied:
                self.event("denied_capability", diagnostic="capability unavailable")
                return {"error": "capability unavailable"}
            rid = req.request_id
            fingerprint = digest({"binding": self.j.binding_hash, "tool": req.tool, "arguments": req.arguments})
            if rid in self.requests:
                prior = self.requests[rid]
                if prior["fingerprint"] != fingerprint:
                    self.event("id_misuse", rid, diagnostic="request ID content differs")
                    return {"error": "request_id_misuse"}
                self.event("duplicate", rid)
                return self.observations[prior["observation"]]
            # Persist schema-valid repairs BEFORE even target/value/phase policy.
            # Text args are bounded syntax; redact hostile secret-shaped text in the journal.
            safe_args = self.safe_arguments(req.arguments)
            self.event("repair_request" if req.tool in MUTATIONS else "read_request", rid,
                       tool=req.tool, arguments=safe_args, fingerprint=fingerprint,
                       operation_id=rid, deadline_seconds=TOOL_SECONDS,
                       expected_effect="configuration_change" if req.tool in MUTATIONS else "read_only")
            if self.p4 and req.tool in MUTATIONS and sum(e["event"] == "repair_request" for e in self.j.events) > 3:
                self.revoke("p4_repair_request_limit")
                return {"error": "repair request cap"}
            raw_options = ({'raw_limit': P5_WORKLOAD_RAW_LIMIT}
                           if self.b.experiment_id in ('p5-development-v2', 'shared-a-development-v1','p7-development-v1','m2-development-v1','m2-doc-development-v1') and req.tool == 'list_workloads' else {})
            self.api.begin(time.monotonic() + TOOL_SECONDS, **raw_options)
            self.event("execution_start", rid, deadline_seconds=TOOL_SECONDS)
            started = time.monotonic()
            if req.tool in MUTATIONS:
                result = self.mutate(req)
            else:
                try:
                    if req.tool == "read_observation":
                        oid = req.arguments["observation_id"]
                        if oid not in self.delivered:
                            raise Denied("observation unavailable")
                        self.event("outcome", rid, result={"outcome": "read", "observed_effect": "absent"})
                        self.event("lookup", rid, observation_id=oid)
                        return self.observations[oid]
                    result = {"outcome": "read", "data": self.observe(req.tool, req.arguments), "observed_effect": "absent"}
                except Denied as exc:
                    result = {"outcome": "blocked", "reason": str(exc), "observed_effect": "absent"}
                except RawLimit:
                    result = {"outcome": "error", "reason": "raw_limit", "incomplete": True, "observed_effect": "absent"}
                except Exception:
                    result = {"outcome": "error", "reason": "read_unavailable", "observed_effect": "absent"}
            result["elapsed_seconds"] = round(time.monotonic() - started, 6)
            result["retries"] = self.api.retries
            self.event("outcome", rid, result=result)
            if result["outcome"] == "unknown":
                self.reconcile(rid, self.requests[rid], deadline=self.api.deadline)
            return self.prepare(rid, result)
        except AuditFailure:
            self.halted = True
            raise
        finally:
            self.lock.release()

    def safe_arguments(self, args):
        def clean(v):
            if isinstance(v, str):
                return sanitize.text(v, 256)[0]
            if isinstance(v, dict):
                return {sanitize.text(k, 256)[0]: clean(value) for k, value in v.items()}
            return v
        return clean(args)

    def mutate(self, req):
        a, rid = req.arguments, req.request_id
        try:
            if self.pending:
                raise Denied("required receipt unresolved")
            if self.b.phase not in ("agent_diagnostic", "p3_validation"):
                raise Denied("phase is read-only")
            r = self.resource(a["target"], {"Service"})
            if not r.mutable or r.role != "stateless":
                raise Denied("target is read-only")
            if req.tool == "set_service_target_port":
                if not 1024 <= a["target_port"] <= 65535 or a["port_ref"] not in r.ports:
                    raise Denied("targetPort safety policy")
            else:
                selection = a["selector"]
                if not 1 <= len(selection) <= 4 or not set(selection) <= set(self.b.public_label_keys):
                    raise Denied("selector safety policy")
                if any(not re.fullmatch(r"([A-Za-z0-9]([A-Za-z0-9_.-]{0,61}[A-Za-z0-9])?)?", v) for v in selection.values()):
                    raise Denied("selector value syntax")
                if any(all(labels.get(k) == v for k, v in selection.items()) for labels in self.b.prohibited_labels):
                    raise Denied("selection of protected workload")
            raw = self.current(r)
            if raw["spec"].get("type", "ClusterIP") != "ClusterIP" or raw["spec"].get("externalIPs"):
                raise Denied("Service exposure policy")
            if not hmac.compare_digest(a["precondition"], self.precondition(raw)):
                self.event("policy", rid, decision="conflict", reason="stale_precondition")
                return {"outcome": "conflict", "reason": "stale_precondition", "observed_effect": "absent"}
            if req.tool == "set_service_selector":
                path, old, new = "/spec/selector", raw["spec"].get("selector", {}), a["selector"]
            else:
                indexes = [i for i, port in enumerate(raw["spec"]["ports"]) if port.get("name", str(port["port"])) == a["port_ref"]]
                if len(indexes) != 1:
                    raise Denied("port binding stale")
                i = indexes[0]
                path, old, new = f"/spec/ports/{i}/targetPort", raw["spec"]["ports"][i].get("targetPort"), a["target_port"]
            before = sanitize.service(raw, self.b, self.precondition(raw))
            self.event("policy", rid, decision="allowed", reason="routing_policy",
                       resource={"kind": r.kind, "name": r.name, "uid": r.uid}, precondition=a["precondition"])
            # Staleness has already been checked even when desired value is identical.
            if old == new:
                return {"outcome": "noop", "before": before, "observed_effect": "absent"}
            patch = [{"op": "test", "path": "/metadata/uid", "value": r.uid},
                     {"op": "test", "path": "/metadata/resourceVersion", "value": raw["metadata"]["resourceVersion"]},
                     {"op": "add", "path": path, "value": new}]
            self.j.reserve()
            if self.p4 and sum(e["event"] == "dispatch_intent" for e in self.j.events) >= 3:
                raise Denied("P4 dispatch cap")
            self.event("dispatch_intent", rid, target=a["target"], before=before, patch=patch,
                       expected_effect="configuration_change", attempts=1)
        except Denied as exc:
            self.event("policy", rid, decision="blocked", reason=str(exc))
            return {"outcome": "blocked", "reason": str(exc), "observed_effect": "absent"}
        except AuditFailure:
            raise
        except Exception:
            self.event("policy", rid, decision="blocked", reason="preflight_read_unavailable")
            return {"outcome": "error", "reason": "preflight_read_unavailable", "observed_effect": "absent"}
        try:
            after = self.api.patch(r, patch)  # exactly once; all transport retries disabled
            if after["metadata"]["uid"] != r.uid or after["metadata"]["resourceVersion"] == raw["metadata"]["resourceVersion"]:
                raise APIError(0)
            value = after
            for component in path.strip("/").split("/"):
                value = value[int(component)] if isinstance(value, list) else value[component]
            if value != new:
                raise APIError(0)
            return {"outcome": "applied", "before": before,
                    "after": sanitize.service(after, self.b, self.precondition(after)), "observed_effect": "complete"}
        except APIError as exc:
            if exc.status in (409, 422):
                return {"outcome": "conflict", "reason": "atomic_precondition_or_validation", "observed_effect": "absent"}
            if exc.status in (400, 401, 403, 404, 405):
                return {"outcome": "error", "reason": "api_rejected", "observed_effect": "absent"}
            return {"outcome": "unknown", "reason": "dispatch_unconfirmed", "observed_effect": "unknown"}
        except Exception:
            return {"outcome": "unknown", "reason": "dispatch_unconfirmed", "observed_effect": "unknown"}

    def reconcile(self, rid, state, deadline=None):
        try:
            self.api.begin(deadline if deadline is not None else time.monotonic() + TOOL_SECONDS)
            r = self.resource(state["intent"]["target"], {"Service"})
            raw = self.current(r)
            evidence = sanitize.service(raw, self.b, self.precondition(raw))
            self.event("reconciliation", rid, evidence=evidence, outcome="unknown", attribution="not_established")
        except AuditFailure:
            raise
        except Exception:
            self.event("reconciliation", rid, outcome="unknown", reason="readback_unavailable")

    def observe(self, tool, a):
        if self.p5 and tool in ("list_workloads", "inspect_workload", "inspect_service"):
            from .p5_observations import observe
            return observe(self, tool, a)
        if tool == "list_workloads":
            results = []
            for ref, r in self.b.resources.items():
                if r.kind == "Deployment":
                    results.append({"target": ref, "role": r.role, **sanitize.workload(self.current(r), self.b)})
            return {"items": results, "incomplete": False}
        if tool == "read_events":
            rows, incomplete = self.api.listing("Event")
            uids = {r.uid for r in self.b.resources.values()}
            result = []
            for row in rows:
                ref = row.get("involvedObject", {})
                stamp = row.get("eventTime") or row.get("lastTimestamp") or row.get("metadata", {}).get("creationTimestamp")
                if ref.get("uid") not in uids or not stamp or datetime.fromisoformat(stamp) < datetime.fromisoformat(self.b.time_floor):
                    continue
                message, details = sanitize.text(row.get("message", ""), forbidden=(self.b.helper_name,))
                result.append({"resource_uid": ref["uid"], "observed_time": stamp,
                               "reason": sanitize.text(row.get("reason", ""), 128, (self.b.helper_name,))[0], "message": message, **details})
            return sanitize.Events.model_validate({"items": result[:100], "incomplete": incomplete or len(result) > 100}).model_dump()
        r = self.resource(a["target"])
        raw = self.current(r)
        if tool == "inspect_service":
            if r.kind != "Service":
                raise Denied("expected Service")
            return sanitize.service(raw, self.b, self.precondition(raw))
        if tool == "inspect_workload":
            if r.kind not in ("Pod", "Deployment"):
                raise Denied("expected workload")
            return sanitize.workload(raw, self.b)
        if tool == "inspect_endpoints":
            if r.kind != "Service":
                raise Denied("expected Service")
            rows, incomplete = self.api.listing("EndpointSlice", {"labelSelector": "kubernetes.io/service-name=" + r.name})
            pods = {p.uid: p for p in self.b.resources.values() if p.kind == "Pod"}
            result = []
            seen_slices = set()
            for row in rows:
                if self.b.experiment_id in ('p5-development-v2', 'shared-a-development-v1','p7-development-v1','m2-development-v1','m2-doc-development-v1'):
                    row = endpoint_slice(row, self.b, r)
                    identity = (row['metadata']['name'], row['metadata']['uid'])
                    if any(identity[0] == name or identity[1] == uid for name, uid in seen_slices):
                        raise ValueError('duplicate native EndpointSlice identity')
                    seen_slices.add(identity)
                if not any(x.get("uid") == r.uid for x in row.get("metadata", {}).get("ownerReferences", [])):
                    incomplete = True
                    continue
                for ep in row.get("endpoints", []):
                    ref = ep.get("targetRef", {})
                    pod = pods.get(ref.get("uid"))
                    if pod is None or ref.get("name") != pod.name or ep.get("addresses") != [pod.address]:
                        incomplete = True
                        continue
                    result.append({"addresses": ep["addresses"], "ready": ep.get("conditions", {}).get("ready"),
                                   "target": {"name": pod.name, "uid": pod.uid},
                                   "ports": [{"name": p.get("name"), "port": p.get("port"), "protocol": p.get("protocol")}
                                             for p in row.get("ports", [])]})
            return sanitize.Endpoints.model_validate({"items": result, "incomplete": incomplete}).model_dump()
        if tool == "read_logs":
            if r.kind != "Pod" or a["container"] not in r.containers:
                raise Denied("current bound Pod/container required")
            floor = max(datetime.fromisoformat(self.b.time_floor), datetime.now(timezone.utc) - timedelta(minutes=10))
            logs = self.api.logs(r, a["container"], floor.isoformat())
            # Detect deletion/replacement across the non-atomic log endpoint.
            self.current(r)
            value, details = sanitize.text(logs, 24000, (self.b.helper_name,))
            return sanitize.Logs.model_validate({"text": value, "empty": not bool(value), "window_start": floor.isoformat(),
                    "incomplete": True, "limit_note": "bounded tail; completeness not asserted", **details}).model_dump()
        if tool == "run_diagnostic":
            if r.kind != "Pod" or r.role != "stateless" or a["profile"] != "tcp" or a["port_ref"] not in r.ports:
                raise Denied("read-only TCP profile/target required")
            if raw.get("status", {}).get("podIP") != r.address:
                raise Denied("stale diagnostic address")
            result = self.api.diagnostic(a["target"], a["port_ref"])
            self.current(r)
            if (result.get("uid") != r.uid or result.get("address") != r.address or
                result.get("profile") != "tcp" or result.get("target") != a["target"] or
                result.get("port_ref") != a["port_ref"] or result.get("result") not in ("reachable", "refused", "unreachable")):
                raise Denied("helper binding mismatch")
            projected = sanitize.Diagnostic.model_validate({k: result[k] for k in ("profile", "target", "port_ref", "uid", "address", "result")} | {"meaning": "TCP reachability only"}).model_dump()
            if self.p4:
                projected["port"] = r.ports[a["port_ref"]]
            return projected
        raise Denied("tool unavailable")

    def prepare(self, rid, result):
        payload = {"episode_id": self.b.episode_id, "request_id": rid, "observed_time": utc(), "result": result}
        data = encode(payload)
        if len(data) > PAYLOAD_LIMIT:
            payload["result"] = {"outcome": result["outcome"], "observed_effect": result["observed_effect"],
                                 "incomplete": True, "reason": "delivered_payload_limit"}
            data = encode(payload)
        obs = {"kind": "observation", "observation_id": "obs_" + secrets.token_hex(16),
               "sha256": digest(data), "payload_b64": base64.b64encode(data).decode()}
        self.event("prepared", rid, observation=obs, delivery="unconfirmed", payload_bytes=len(data))
        return obs

    def offer(self, obs):
        occurrence = "delivery_" + secrets.token_hex(16)
        self.event("offered", observation_id=obs["observation_id"], sha256=obs["sha256"], occurrence=occurrence,
                   delivery="unconfirmed")
        return dict(obs, occurrence=occurrence)

    def receipt(self, value):
        try:
            receipt = Receipt.model_validate(value)
            self.authorize(receipt.capability)
            expected = self.offers.get(receipt.occurrence)
            if expected != (receipt.observation_id, receipt.sha256):
                raise Denied("invalid receipt")
            if receipt.occurrence not in self.receipts:
                self.event("delivered", observation_id=receipt.observation_id, sha256=receipt.sha256,
                           occurrence=receipt.occurrence, delivery="delivered", delivery_time=utc())
            return True
        except AuditFailure:
            self.halted = True
            raise
        except Exception:
            self.event("invalid_receipt", diagnostic="receipt rejected")
            return False

    def delivery_failed(self, obs, reason):
        self.event("delivery_unconfirmed", observation_id=obs["observation_id"], reason=reason)

    def delivery_ack(self, receipt):
        """P6 only: identify the already-fsynced common-log delivery event."""
        if not self.p6:
            raise ValueError("P6 acknowledgement unavailable")
        matches = [e for e in self.j.events if e["event"] == "delivered" and
                   all(e[k] == receipt[k] for k in ("observation_id", "occurrence", "sha256"))]
        if len(matches) != 1:
            raise ValueError("durable delivery not established")
        event = matches[0]
        return {"kind": "p6_delivery_ack", "episode_id": self.b.episode_id,
                **{k: event[k] for k in ("observation_id", "occurrence", "sha256")},
                "delivery_sequence": event["sequence"], "delivery_sha256": event["event_sha256"]}

    def revoke(self, reason="session_close"):
        self.event("revoked", reason=reason)
