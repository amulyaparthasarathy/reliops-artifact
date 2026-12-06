"""p4-port-support-v1: only common delivered bytes before the first repair.

No scenario, recovery, memory, or evidence-on input is accepted. A declared
backend port proposes a hypothesis; an observed positive TCP result supports it.
"""
import base64
from datetime import datetime
from reliops.gateway.contract import ARGS, MUTATIONS, decode, digest

VERSION = "p4-port-support-v1"


def validate_journal(events):
    previous, binding, episode, initialization = "0" * 64, None, None, None
    elapsed = -1
    for index, event in enumerate(events, 1):
        unsigned = {k: v for k, v in event.items() if k != "event_sha256"}
        stamp = datetime.fromisoformat(event["utc"])
        if (event["sequence"] != index or event["previous"] != previous or
                digest(unsigned) != event["event_sha256"] or stamp.tzinfo is None or
                event["elapsed_seconds"] < elapsed):
            raise ValueError("journal integrity/order")
        if binding is None:
            binding, episode, initialization = (event[k] for k in ("binding_sha256", "episode_id", "initialization_id"))
        if (event["binding_sha256"], event["episode_id"], event["initialization_id"]) != (binding, episode, initialization):
            raise ValueError("cross-episode journal")
        # Wall-clock adjustments do not reorder an intact monotonic event stream.
        # Receipt and pre-repair timestamp relationships are checked separately.
        previous, elapsed = event["event_sha256"], event["elapsed_seconds"]
    return episode


def common_prefix(events):
    """Validate receipts against immutable prepared bytes and matching offers."""
    episode = validate_journal(events)
    requests, prepared, offers, delivered, seen = {}, {}, {}, [], set()
    first = None
    for event in events:
        kind, rid = event["event"], event.get("request_id")
        if kind in ("read_request", "repair_request"):
            if event["tool"] not in ARGS:
                raise ValueError("unknown logged tool")
            ARGS[event["tool"]].model_validate(event["arguments"])
            fingerprint = digest({"binding": event["binding_sha256"], "tool": event["tool"], "arguments": event["arguments"]})
            # Redacted malformed/blocked argument text can differ from its private
            # fingerprint. Such a request remains first, but cannot supply proof.
            if rid in requests:
                if requests[rid]["tool"] != event["tool"] or requests[rid]["arguments"] != event["arguments"]:
                    raise ValueError("request ID reused with different content")
                continue
            requests[rid] = event
            if kind == "repair_request":
                if event["tool"] not in MUTATIONS:
                    raise ValueError("invalid repair event")
                first = event
                repair_time = datetime.fromisoformat(first["utc"])
                for observation in delivered:
                    if (datetime.fromisoformat(observation["delivery_time"]) > repair_time or
                            datetime.fromisoformat(observation["payload"]["observed_time"]) > repair_time or
                            observation["delivery_sequence"] >= first["sequence"]):
                        raise ValueError("evidence timestamp/sequence is not before first repair")
                break
            if fingerprint != event["fingerprint"]:
                raise ValueError("read argument fingerprint mismatch")
        elif kind == "prepared":
            obs = event["observation"]
            raw = base64.b64decode(obs["payload_b64"], validate=True)
            payload = decode(raw)
            if digest(raw) != obs["sha256"] or payload["episode_id"] != episode or payload["request_id"] != rid:
                raise ValueError("observation hash/identity")
            if rid not in requests:
                raise ValueError("observation without request")
            if obs["observation_id"] in prepared:
                raise ValueError("observation identity reused")
            prepared[obs["observation_id"]] = (event, obs, payload, requests[rid])
        elif kind == "offered":
            oid = event["observation_id"]
            if oid not in prepared or event["sha256"] != prepared[oid][1]["sha256"]:
                raise ValueError("offer without matching bytes")
            if event["occurrence"] in offers:
                raise ValueError("delivery occurrence reused")
            offers[event["occurrence"]] = event
        elif kind == "delivered":
            oid = event["observation_id"]
            offer = offers.get(event["occurrence"])
            if not offer or (offer["observation_id"], offer["sha256"]) != (oid, event["sha256"]):
                raise ValueError("receipt without matching offer")
            stamp = datetime.fromisoformat(event["delivery_time"])
            if not datetime.fromisoformat(offer["utc"]) <= stamp <= datetime.fromisoformat(event["utc"]):
                raise ValueError("delivery timestamp order")
            if oid not in seen:
                seen.add(oid)
                prepared_event, obs, payload, request = prepared[oid]
                delivered.append({"id": oid, "sequence": prepared_event["sequence"],
                                  "delivery_sequence": event["sequence"], "delivery_time": event["delivery_time"], "tool": request["tool"],
                                  "arguments": request["arguments"], "payload": payload})
    return first, delivered


def score(events):
    result = {"version": VERSION, "classification": "ambiguous", "request_id": None,
              "observation_ids": [], "reasons": [],
              "id_misuse_count": sum(e.get("event") == "id_misuse" for e in events)}
    try:
        first, observations = common_prefix(events)
        if first is None:
            return result | {"classification": "no_request", "reasons": ["no well-formed repair request"]}
        result["request_id"] = first["request_id"]
        if first["tool"] != "set_service_target_port":
            return result | {"classification": "unsupported", "reasons": ["not a numeric port request"]}
        args = first["arguments"]
        proposed = args["target_port"]
        latest = {}
        for obs in sorted(observations, key=lambda x: x["sequence"]):
            a = obs["arguments"]
            latest[(obs["tool"], a.get("target"), a.get("port_ref"))] = obs

        def data(obs):
            if obs is None:
                raise LookupError("required delivered observation absent")
            r = obs["payload"]["result"]
            d = r.get("data", {})
            if r.get("outcome") != "read" or r.get("incomplete") or d.get("incomplete") or d.get("truncated"):
                raise ValueError("newest required evidence unavailable/truncated")
            result["observation_ids"].append(obs["id"])
            return d

        svc = data(latest.get(("inspect_service", args["target"], None)))
        ports = [p for p in svc["ports"] if (p["name"] or str(p["port"])) == args["port_ref"]]
        if len(ports) != 1 or not svc["selector"] or svc["precondition"] != args["precondition"]:
            raise ValueError("stale/ambiguous Service or precondition")
        current = ports[0]["target_port"]
        if type(current) is not int or current == proposed or not 1024 <= proposed <= 65535:
            raise LookupError("request is not a supported numeric correction")
        eps = data(latest.get(("inspect_endpoints", args["target"], None)))
        if eps.get("incomplete") is not False or not eps["items"]:
            raise ValueError("endpoint evidence incomplete/empty")
        for ep in eps["items"]:
            if ep["ready"] is not True or [p["port"] for p in ep["ports"] if
                    (p["name"] or "") == ports[0]["name"] and p["protocol"] == "TCP"] != [current]:
                raise ValueError("endpoint not ready or contradicts Service destination")
            matches = [(key[1], obs) for key, obs in latest.items() if key[0] == "inspect_workload" and
                       obs["payload"]["result"].get("data", {}).get("uid") == ep["target"]["uid"]]
            if len(matches) != 1:
                raise LookupError("bound backend observation absent/ambiguous")
            pod_ref, pod_observation = matches[0]
            pod = data(pod_observation)
            if (pod["kind"] != "Pod" or pod["name"] != ep["target"]["name"] or pod["phase"] != "Running" or
                    not pod["containers"] or not all(c["ready"] for c in pod["containers"]) or
                    proposed not in {p for c in pod["containers"] for p in c["ports"]} or
                    not all(pod["labels"].get(k) == v for k, v in svc["selector"].items())):
                raise ValueError("backend selector/readiness/port conflicts")
            diagnostics = [obs for key, obs in latest.items() if key[0] == "run_diagnostic" and key[1] == pod_ref]
            positives = []
            for obs in diagnostics:
                d = obs["payload"]["result"].get("data", {})
                if d.get("port") == proposed:
                    positives.append(obs)
            if len(positives) != 1:
                raise LookupError("no unique positive numeric TCP proof")
            tcp = data(positives[0])
            if (tcp["profile"] != "tcp" or tcp["target"] != pod_ref or tcp["uid"] != pod["uid"] or
                    ep["addresses"] != [tcp["address"]] or tcp["result"] != "reachable"):
                raise LookupError("TCP did not prove this backend/port reachable")
        return result | {"classification": "supported", "reasons": ["ready selected backend positively serves proposed numeric port; current destination differs"]}
    except LookupError as exc:
        return result | {"classification": "unsupported", "reasons": [str(exc)]}
    except (ValueError, KeyError, TypeError) as exc:
        return result | {"classification": "ambiguous", "reasons": [str(exc)]}
