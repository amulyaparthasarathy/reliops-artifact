#!/usr/bin/env python3
"""Trusted inventory-to-binding builder. Takes current API captures, no answer key."""
import argparse
import json
import pathlib
import secrets
from datetime import datetime, timedelta, timezone
from reliops.gateway.contract import Binding, digest, encode

parser = argparse.ArgumentParser()
parser.add_argument("inventory", type=pathlib.Path, help="kubectl get deployments,services,pods -o json")
parser.add_argument("output", type=pathlib.Path)
parser.add_argument("--namespace", required=True)
parser.add_argument("--helper-namespace", required=True)
parser.add_argument("--helper-name", required=True)
parser.add_argument("--time-floor", required=True)
parser.add_argument("--mutable", action="store_true", help="disposable P3 namespace only")
args = parser.parse_args()
if args.mutable and not args.namespace.startswith("p3-"):
    raise SystemExit("mutation credential restricted to disposable P3 namespace")
args.output.mkdir(mode=0o700)
rows = json.loads(args.inventory.read_text())["items"]
resources, prohibited = {}, []
# Public application conventions, not healthy desired values or incident answers.
def stateless(name):
    return name.endswith("-service") or name in ("nginx-thrift", "media-frontend", "canary", "canary-equivalent")
for row in rows:
    meta, kind = row["metadata"], row["kind"]
    if meta.get("namespace") != args.namespace:
        raise SystemExit("namespace mismatch")
    name = meta["name"]
    labels = meta.get("labels", {})
    if kind == "Pod":
        owner = labels.get("app.kubernetes.io/name", labels.get("app", name))
    else:
        owner = name
    if name == "fixture-probe" or labels.get("reliops-role") == "diagnostic":
        prohibited.append({k: v for k, v in labels.items() if k in ("service", "app", "app.kubernetes.io/name")})
        continue
    role = "stateless" if stateless(owner) else "database"
    if kind == "Pod" and role == "database":
        prohibited.append({k: v for k, v in labels.items() if k in ("service", "app", "app.kubernetes.io/name")})
    spec = row["spec"]
    ports, containers = {}, []
    if kind == "Service":
        ports = {p.get("name", str(p["port"])): p["port"] for p in spec["ports"]}
    else:
        podspec = spec if kind == "Pod" else spec["template"]["spec"]
        containers = [c["name"] for c in podspec["containers"]]
        for c in podspec["containers"]:
            for p in c.get("ports", []):
                ports[p.get("name", str(p["containerPort"]))] = p["containerPort"]
    reference = kind.lower() + "_" + str(len(resources))
    resources[reference] = {"kind": kind, "name": name, "uid": meta["uid"], "role": role,
        "labels": {k: v for k, v in labels.items() if k in ("service", "app", "app.kubernetes.io/name")}, "ports": ports, "containers": containers,
        "address": row.get("status", {}).get("podIP") if kind == "Pod" else None,
        "mutable": args.mutable and kind == "Service" and role == "stateless"}
cap = secrets.token_urlsafe(32)
now = datetime.now(timezone.utc)
binding = Binding.model_validate({"experiment_id": "p3_validation", "session_id": "session_"+secrets.token_hex(8),
    "initialization_id": "init_"+secrets.token_hex(8), "episode_id": "episode_"+secrets.token_hex(8),
    "namespace": args.namespace, "actor": "deterministic_client", "phase": "p3_validation",
    "time_floor": args.time_floor, "expires_at": (now+timedelta(minutes=30)).isoformat(),
    "capability_sha256": digest(cap.encode()), "precondition_key": secrets.token_hex(32),
    "resources": resources, "public_label_keys": ["service", "app", "app.kubernetes.io/name"],
    "prohibited_labels": prohibited, "helper_namespace": args.helper_namespace, "helper_name": args.helper_name})
(args.output/"binding.json").write_bytes(encode(binding.model_dump()))
(args.output/"public.json").write_bytes(encode(binding.public()))
(args.output/"capability").write_text(cap)
helper = {ref: {"uid": r.uid, "address": r.address, "ports": r.ports} for ref, r in binding.resources.items()
          if r.kind == "Pod" and r.role == "stateless" and r.address and r.ports}
(args.output/"helper-bindings.json").write_bytes(encode(helper))
