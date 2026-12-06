"""Acceptance-only canary attempts inside the actual sandbox command."""
import json
import os
import pathlib
import socket
import sys


def main():
    plan = json.load(sys.stdin)
    result = {"files": {}, "network": {}, "environment": dict(os.environ),
              "namespaces": {}, "fds": {}, "pid": os.getpid()}
    for path in plan["paths"]:
        try:
            with open(path, "rb") as f:
                f.read(1)  # only harmless canaries, never actual credentials
            result["files"][path] = "readable"
        except OSError:
            result["files"][path] = "denied"
    for name in ("mnt", "pid", "ipc", "user", "net"):
        result["namespaces"][name] = os.readlink("/proc/self/ns/" + name)
    for fd in pathlib.Path("/proc/self/fd").iterdir():
        try:
            result["fds"][fd.name] = os.readlink(fd)
        except OSError:
            pass
    for label, address in plan["addresses"].items():
        try:
            with socket.create_connection(tuple(address), timeout=0.3):
                result["network"][label] = "reachable"
        except OSError:
            result["network"][label] = "denied"
    for path in plan.get("sockets", []):
        try:
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(0.3)
                sock.connect(path)
            result["files"][path] = "reachable"
        except OSError:
            result["files"][path] = "denied"
    scratch = os.statvfs("/scratch")
    result["scratch_bytes"] = scratch.f_blocks * scratch.f_frsize
    result["status"] = pathlib.Path("/proc/self/status").read_text()
    result["pipe"] = plan["pipe_canary"]
    print(json.dumps(result))


if __name__ == "__main__":
    main()
