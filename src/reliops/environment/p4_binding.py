"""Trusted JIT inventory binding, separate from the deliberately P3-only builder."""
import re
import secrets
from datetime import datetime, timedelta, timezone
from reliops.gateway.contract import Binding, digest
from .p4_protocol import PROTOCOL, TASK

PUBLIC_KEYS = ["service", "app", "app.kubernetes.io/name"]


def owned_namespace(namespace, owner, session, uid=None):
    meta = namespace["metadata"]
    if (not re.fullmatch(r"reliops-p4-[a-f0-9]{20}", meta["name"]) or
            meta.get("labels", {}).get("reliops-owner") != owner or
            meta.get("labels", {}).get("reliops-session") != session or
            meta.get("labels", {}).get("reliops-task") != "p4" or
            meta.get("annotations", {}).get("reliops-protocol") != PROTOCOL or
            (uid is not None and meta.get("uid") != uid) or meta.get("deletionTimestamp")):
        raise ValueError("namespace ownership/identity not established")
    return meta["name"]


def build(namespace, rows, *, owner, session, initialization, episode, floor, helper):
    name = owned_namespace(namespace, owner, session)
    now = datetime.now(timezone.utc)
    start = datetime.fromisoformat(floor)
    if start.tzinfo is None or not 0 <= (now-start).total_seconds() <= 1800:
        raise ValueError("inventory floor stale")
    resources, prohibited, versions = {}, [], {}
    for row in sorted(rows, key=lambda r: (r["kind"], r["metadata"]["name"])):
        kind, meta, spec = row["kind"], row["metadata"], row["spec"]
        if kind not in ("Service", "Deployment", "Pod") or meta.get("namespace") != name:
            raise ValueError("inventory scope mismatch")
        if not meta.get("uid") or not meta.get("resourceVersion") or meta.get("deletionTimestamp"):
            raise ValueError("inventory missing current identity")
        labels = {k: v for k, v in meta.get("labels", {}).items() if k in PUBLIC_KEYS}
        if meta.get("labels", {}).get("reliops-role") in ("diagnostic", "fixture"):
            if labels:
                prohibited.append(labels)
            continue
        workload_name = labels.get("app.kubernetes.io/name", labels.get("app", meta["name"])) if kind == "Pod" else meta["name"]
        stateless = workload_name.endswith("-service") or workload_name in ("nginx-thrift", "media-frontend")
        if kind == "Pod":
            status = row.get("status", {})
            if (status.get("phase") != "Running" or not status.get("podIP") or
                    not status.get("containerStatuses") or not all(c.get("ready") is True for c in status["containerStatuses"])):
                raise ValueError("inventory contains unready Pod")
            if not stateless:
                if not labels:
                    raise ValueError("protected backend without public exclusion labels")
                prohibited.append(labels)
        if kind == "Deployment" and row.get("status", {}).get("readyReplicas", 0) != spec.get("replicas", 1):
            raise ValueError("inventory contains unready Deployment")
        containers, ports = [], {}
        if kind == "Service":
            if spec.get("type", "ClusterIP") != "ClusterIP" or spec.get("externalIPs"):
                raise ValueError("unexpected Service exposure")
            ports = {p.get("name", str(p["port"])): p["port"] for p in spec["ports"]}
        else:
            ps = spec if kind == "Pod" else spec["template"]["spec"]
            containers = [c["name"] for c in ps["containers"]]
            for c in ps["containers"]:
                for p in c.get("ports", []):
                    key = p.get("name", str(p["containerPort"]))
                    if key in ports and ports[key] != p["containerPort"]:
                        raise ValueError("ambiguous port reference")
                    ports[key] = p["containerPort"]
        ref = kind.lower()+"_"+str(len(resources))
        resources[ref] = {"kind": kind, "name": meta["name"], "uid": meta["uid"],
                          "role": "stateless" if stateless else "database", "labels": labels,
                          "ports": ports, "containers": containers,
                          "address": row.get("status", {}).get("podIP") if kind == "Pod" else None,
                          "mutable": stateless and kind == "Service"}
        versions[ref] = {"uid": meta["uid"], "resourceVersion": meta["resourceVersion"]}
    if not any(r["mutable"] for r in resources.values()) or not prohibited:
        raise ValueError("incomplete eligibility/protection inventory")
    capability = secrets.token_urlsafe(32)
    binding = Binding(experiment_id=PROTOCOL, session_id=session, initialization_id=initialization,
                      episode_id=episode, namespace=name, actor="deterministic_client", phase="agent_diagnostic",
                      time_floor=floor, expires_at=(now+timedelta(minutes=10)).isoformat(),
                      capability_sha256=digest(capability.encode()), precondition_key=secrets.token_hex(32),
                      resources=resources, public_label_keys=PUBLIC_KEYS, prohibited_labels=prohibited,
                      helper_namespace=name, helper_name=helper)
    public = {"mode": "p4", "episode_id": episode, "capability": capability,
              "task": TASK, "resources": binding.public()["resources"]}
    return binding, public, versions
