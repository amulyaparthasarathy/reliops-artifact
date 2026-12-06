"""Exclusive, durable lifecycle and write intents. Interrupted attempts stay spent."""
import fcntl
import os
import pathlib
import time
from reliops.gateway.contract import decode, digest, encode
from reliops.gateway.journal import utc
from .p4_protocol import Operation, APP_PHASES


def validate_chain(events):
    previous = "0" * 64
    for index, event in enumerate(events, 1):
        unsigned = {k: v for k, v in event.items() if k != "sha256"}
        if (event["sequence"] != index or event["previous"] != previous or
                digest(unsigned) != event["sha256"]):
            raise ValueError("damaged P4 ledger")
        previous = event["sha256"]
    return events


class Ledger:
    def __init__(self, path, episode_id, initialization_id):
        self.path = pathlib.Path(path)
        self.episode, self.initialization = episode_id, initialization_id
        self.fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            raw = os.read(self.fd, os.fstat(self.fd).st_size)
            if raw and not raw.endswith(b"\n"):
                raise ValueError("incomplete ledger tail; preserve and quarantine")
            self.events = validate_chain([decode(line) for line in raw.splitlines()])
            if any(e["episode_id"] != episode_id or e["initialization_id"] != initialization_id for e in self.events):
                raise ValueError("cross-episode ledger")
            parent = os.open(self.path.parent, os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        except BaseException:
            os.close(self.fd)
            raise

    def append(self, event, **fields):
        item = {"version": "p4-phase-writes-v1", "sequence": len(self.events)+1,
                "previous": self.events[-1]["sha256"] if self.events else "0"*64,
                "episode_id": self.episode, "initialization_id": self.initialization,
                "utc": utc(), "monotonic": time.monotonic(), "event": event, "data": fields}
        item["sha256"] = digest(item)
        raw = encode(item) + b"\n"
        while raw:
            raw = raw[os.write(self.fd, raw):]
        os.fsync(self.fd)
        self.events.append(item)
        return item

    def reserve(self, operation):
        op = Operation.model_validate(operation)
        if (op.episode_id != self.episode or op.initialization_id != self.initialization or
                op.deadline_monotonic <= time.monotonic()):
            raise ValueError("stale operation binding/deadline")
        prior = [e["data"]["operation"] for e in self.events if e["event"] == "app_intent"]
        if any(p["op_id"] == op.op_id or p["token"] == op.token for p in prior):
            raise ValueError("operation/token already spent; never retry")
        if op.phase in APP_PHASES and any(p["phase"] == op.phase for p in prior):
            raise ValueError("phase write attempt already spent")
        if op.phase == "seed" and sum(p["phase"] == "seed" for p in prior) >= 9:
            raise ValueError("seed write limit")
        if op.phase in APP_PHASES:
            if (op.endpoint != "http://nginx-thrift:8080/api/post/compose" or
                    op.target != "p2_alice" or op.payload != {"post_type": "0", "text": "ReliOps P4 " + op.token} or
                    op.actor != ("independent_grader" if op.phase == "final_grade" else "trusted_controller") or
                    op.expected_effect != ("absent" if op.phase == "fault_activation" else "complete")):
                raise ValueError("operation differs from frozen phase contract")
        return self.append("app_intent", operation=op.model_dump())

    def close(self):
        os.close(self.fd)
