"""Relay-owned canonical model history; never consumes session.json wholesale."""
import base64
import copy
from reliops.gateway.contract import decode, digest, encode
from .protocol import TASK, request, decision


class Transcript:
    def __init__(self, episode_id, catalog, ledger, *, direct=False):
        # Trusted caller supplies Binding.public()['resources'], never the binding
        # or session envelope. Rebuild each item using a field allowlist.
        resources = {}
        for reference, resource in catalog.items():
            fields = {k: resource[k] for k in ("kind", "name", "role", "ports", "containers")}
            if set(fields) != set(resource):
                raise ValueError("nonpublic_catalog_field")
            resources[reference] = fields
        self.episode_id, self.ledger = episode_id, ledger
        self.direct=direct
        self.history = [{"role": "user", "content": TASK + "\nResource catalog:\n" + encode(resources).decode()}]
        self.pending = None
        self.deliveries = []
        self.occurrences = set()
        self.observations = {}
        self.originating_caps = []

    def input(self):
        if self.pending is not None:
            raise ValueError("tool_result_pending")
        if self.direct:
            from .direct_profile import request as direct_request
            return direct_request(self.history)
        return request(self.history)

    def output(self, invocation, response):
        # Durable output and usage MUST precede a derived gateway request,
        # including invalid outputs and over-budget proposals.
        self.ledger.append("model_output", invocation=invocation, response=response)
        selected = decision(response,direct=self.direct)
        self.history.extend(copy.deepcopy(response["output"]))
        self.originating_caps.extend(4096 for i in response['output'] if i['type']=='reasoning')
        self.pending = selected if selected["kind"] == "tool" else None
        return selected

    def match_tool(self, selected):
        if self.pending is None or selected != self.pending:
            raise ValueError("actor_changed_model_semantics")

    def delivered(self, envelope, receipt, ack, request_id, invocation):
        if self.pending is None:
            raise ValueError("unsolicited_observation")
        expected = {k: envelope[k] for k in ("observation_id", "occurrence", "sha256")}
        if receipt != {"kind": "receipt", **expected}:
            raise ValueError("receipt_mismatch")
        if (set(ack) != {"kind", "episode_id", "observation_id", "occurrence", "sha256", "delivery_sequence", "delivery_sha256"} or
                ack["kind"] != "p6_delivery_ack" or ack["episode_id"] != self.episode_id or
                any(ack[k] != v for k, v in expected.items()) or
                type(ack["delivery_sequence"]) is not int or ack["delivery_sequence"] < 1 or
                not isinstance(ack["delivery_sha256"], str) or len(ack["delivery_sha256"]) != 64 or
                any(c not in "0123456789abcdef" for c in ack["delivery_sha256"])):
            raise ValueError("delivery_ack_mismatch")
        if expected["occurrence"] in self.occurrences:
            raise ValueError("duplicate_delivery_occurrence")
        if self.deliveries and ack["delivery_sequence"] <= self.deliveries[-1]["delivery_sequence"]:
            raise ValueError("delivery_sequence_regressed")
        raw = base64.b64decode(envelope["payload_b64"], validate=True)
        payload = decode(raw)
        if digest(raw) != expected["sha256"] or payload["episode_id"] != self.episode_id:
            raise ValueError("observation_hash_or_episode")
        oid = expected["observation_id"]
        if oid in self.observations and self.observations[oid] != raw:
            raise ValueError("immutable_observation_changed")
        if self.pending["tool"] != "read_observation" and payload["request_id"] != request_id:
            raise ValueError("observation_request_mismatch")
        if self.pending["tool"] == "read_observation" and self.pending["arguments"]["observation_id"] != oid:
            # A blocked lookup has its own error observation and request ID.
            if payload["request_id"] != request_id or payload["result"]["outcome"] == "read":
                raise ValueError("lookup_identity_mismatch")
        self.ledger.append("delivered", invocation=invocation, request_id=request_id,
                           envelope=envelope, acknowledgement=ack)
        self.observations[oid] = raw
        self.occurrences.add(expected["occurrence"])
        self.deliveries.append(copy.deepcopy(ack))
        self.history.append({"type": "function_call_output", "call_id": self.pending["call_id"],
                             "output": raw.decode("utf-8")})
        self.pending = None
