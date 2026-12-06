#!/usr/bin/env python3
"""Retain synthetic raw/projection pairs; not live or held-out scenario evidence.
Run from the candidate with its test fixtures. Outputs private evidence only.
"""
import argparse
import base64
import copy
import json
import pathlib
import sys

parser = argparse.ArgumentParser()
parser.add_argument("output", type=pathlib.Path)
args = parser.parse_args()
args.output.mkdir(mode=0o700)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tests/p3"))
from support import CAP, FakeAPI, binding
from reliops.gateway.contract import decode, digest, encode
from reliops.gateway.engine import Engine
from reliops.gateway.journal import Journal
from reliops.gateway.client import Receiver

for condition in ("synthetic_healthy", "synthetic_faultlike"):
    directory = args.output / condition
    directory.mkdir(mode=0o700)
    b = binding()
    api = FakeAPI()
    if condition == "synthetic_faultlike":
        api.service["spec"]["ports"][0]["targetPort"] = 9191
        api.pod["status"]["phase"] = "Pending"
        api.log_text += "\nconnection refused port 9191"
    j = Journal(directory, b)
    try:
        engine = Engine(b, api, j)
        receiver = Receiver(b.episode_id, CAP)
        tools = [("list_workloads", {}), ("inspect_service", {"target": "svc"}),
                 ("inspect_endpoints", {"target": "svc"}), ("inspect_workload", {"target": "pod"}),
                 ("read_logs", {"target": "pod", "container": "app"}), ("read_events", {}),
                 ("run_diagnostic", {"target": "pod", "profile": "tcp", "port_ref": "tcp"})]
        records = []
        for index, (tool, arguments) in enumerate(tools):
            raw = {"service": copy.deepcopy(api.service), "pod": copy.deepcopy(api.pod),
                   "deployment": copy.deepcopy(api.deployment), "logs": api.log_text,
                   "events": api.listing("Event")[0], "endpoints": api.listing("EndpointSlice")[0],
                   "diagnostic": api.diagnostic("pod", "tcp")}
            obs = engine.handle({"kind": "request", "request_id": str(index), "capability": CAP, "tool": tool, "arguments": arguments})
            offered = engine.offer(obs)
            assert engine.receipt(receiver.accept(offered))
            delivered = base64.b64decode(obs["payload_b64"])
            assert decode(delivered)["result"]["outcome"] == "read"
            assert b"CANARY" not in delivered
            records.append({"tool": tool, "synthetic_raw": raw, "observation": obs, "delivered_sha256": digest(delivered)})
        replay = engine.handle({"kind": "request", "request_id": "replay", "capability": CAP,
            "tool": "read_observation", "arguments": {"observation_id": obs["observation_id"]}})
        assert replay == obs
        assert engine.receipt(receiver.accept(engine.offer(replay)))
        records.append({"tool": "read_observation", "original": obs, "replayed": replay})
        (directory/"pairs.json").write_bytes(encode(records))
        engine.revoke("synthetic_audit_complete")
    finally:
        j.close()
print("16 synthetic tool/projection pairs audited; 0 live captures")
