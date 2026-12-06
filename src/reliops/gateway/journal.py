"""One exclusive append-only journal; damaged tails are preserved and fatal."""
import fcntl
import os
import pathlib
import time
from datetime import datetime, timezone
from .contract import VERSION, JOURNAL_LIMIT, decode, digest, encode


def utc():
    return datetime.now(timezone.utc).isoformat()


class AuditFailure(RuntimeError):
    pass


class Journal:
    def __init__(self, directory, binding):
        self.binding = binding
        self.started = time.monotonic()
        self.failed = False
        path = pathlib.Path(directory) / "events.jsonl"
        self.fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.size = os.fstat(self.fd).st_size
            if self.size > JOURNAL_LIMIT:
                raise AuditFailure("journal exceeds cap")
            data = os.read(self.fd, self.size)
            self.events = []
            self.previous = "0" * 64
            self.binding_hash = digest(binding.model_dump())
            for line in data.splitlines(keepends=True):
                if not line.endswith(b"\n"):
                    raise AuditFailure("damaged journal tail preserved")
                item = decode(line)
                checksum = item.pop("event_sha256")
                if (digest(item) != checksum or item["previous"] != self.previous or
                    item["sequence"] != len(self.events) + 1 or item["binding_sha256"] != self.binding_hash):
                    raise AuditFailure("journal validation failed")
                item["event_sha256"] = checksum
                self.events.append(item)
                self.previous = checksum
            # Ensure the newly created directory entry is durable too.
            directory_fd = os.open(directory, os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except BaseException:
            os.close(self.fd)
            raise

    def reserve(self, amount=512 * 1024):
        space = os.fstatvfs(self.fd)
        if self.failed or self.size + amount > JOURNAL_LIMIT or space.f_bavail * space.f_frsize < amount + 1024*1024:
            raise AuditFailure("audit capacity unavailable")

    def append(self, event, request_id=None, **fields):
        if self.failed:
            raise AuditFailure("audit unavailable")
        item = {"schema_version": VERSION, "policy_version": VERSION, "sanitizer_version": VERSION,
                "sequence": len(self.events) + 1, "previous": self.previous,
                "binding_sha256": self.binding_hash, "event": event, "utc": utc(),
                "elapsed_seconds": time.monotonic() - self.started,
                "experiment_id": self.binding.experiment_id, "session_id": self.binding.session_id,
                "initialization_id": self.binding.initialization_id, "episode_id": self.binding.episode_id,
                "actor": self.binding.actor, "phase": self.binding.phase,
                "request_id": request_id, **fields}
        if self.binding.observation_contract == 'p5-common-v1':
            item['sanitizer_version'] = 'p5-common-v1'
            item['policy_version'] = self.binding.experiment_id
        item["event_sha256"] = digest(item)
        data = encode(item) + b"\n"
        try:
            self.reserve(len(data))
            remaining = data
            while remaining:
                remaining = remaining[os.write(self.fd, remaining):]
            os.fsync(self.fd)
        except (OSError, AuditFailure) as exc:
            self.failed = True
            raise AuditFailure("audit append failed; preserve prior intent") from exc
        self.events.append(item)
        self.size += len(data)
        self.previous = item["event_sha256"]
        return item

    def close(self):
        os.close(self.fd)

    def summaries(self):
        return {"repairs": [e for e in self.events if e["event"] == "repair_request"],
                "state_changes": [e for e in self.events if e["event"] == "outcome" and e["result"]["outcome"] == "applied"],
                "deliveries": [e for e in self.events if e["event"] == "delivered"]}
