"""Deterministic receiver: verify full payload, append history, THEN acknowledge."""
import base64
import json
import sys
import time
from .contract import INPUT_LIMIT, OUTPUT_LIMIT, decode, digest
from .wire import receive, send


class Receiver:
    def __init__(self, episode_id, capability):
        self.episode_id, self.capability = episode_id, capability
        self.history = {}

    def accept(self, envelope):
        if set(envelope) != {"kind", "observation_id", "sha256", "payload_b64", "occurrence"} or envelope["kind"] != "observation":
            raise ValueError("invalid observation")
        raw = base64.b64decode(envelope["payload_b64"], validate=True)
        if digest(raw) != envelope["sha256"]:
            raise ValueError("hash mismatch")
        payload = decode(raw)
        if payload["episode_id"] != self.episode_id:
            raise ValueError("cross-episode response")
        oid = envelope["observation_id"]
        if oid in self.history and self.history[oid] != raw:
            raise ValueError("immutable observation changed")
        self.history[oid] = raw  # must precede receipt construction and pipe write
        return {"kind": "receipt", "capability": self.capability, "observation_id": oid,
                "sha256": envelope["sha256"], "occurrence": envelope["occurrence"]}


def main():
    with open("/public/session.json") as f:
        config = json.load(f)
    if config.get("mode") == "p5-v2":
        from .p5_client_v2 import run
        return run(config)
    if config.get("mode") == "p5":
        from .p5_client import run
        run(config)
        return
    if config.get("mode") == "p4":
        from .p4_client import run
        run(config)
        return
    receiver = Receiver(config["episode_id"], config["capability"])
    last_precondition = {}
    last_observation = None
    for step in config["steps"]:
        args = dict(step.get("arguments", {}))
        if args.get("precondition") == "$last":
            args["precondition"] = last_precondition[args["target"]]
        if args.get("observation_id") == "$last":
            args["observation_id"] = last_observation
        request = {"kind": "request", "request_id": step["request_id"], "capability": config["capability"],
                   "tool": step["tool"], "arguments": args}
        send(1, request, INPUT_LIMIT, time.monotonic() + 30)
        response = receive(0, OUTPUT_LIMIT, time.monotonic() + 35)
        if response.get("kind") != "observation":
            print(json.dumps(response), file=sys.stderr, flush=True)
            continue
        receipt = receiver.accept(response)
        payload = decode(receiver.history[receipt["observation_id"]])
        result = payload["result"]
        if step["tool"] == "inspect_service" and "precondition" in result.get("data", {}):
            last_precondition[args["target"]] = result["data"]["precondition"]
        last_observation = receipt["observation_id"]
        send(1, receipt, INPUT_LIMIT, time.monotonic() + 5)
        print(json.dumps({"observation_id": last_observation, "payload": payload}), file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
