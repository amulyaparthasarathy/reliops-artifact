"""Trusted local owner: two mandatory sandboxes joined by anonymous pipes."""
import argparse
import fcntl
import os
import pathlib
import subprocess
import time
from .sandbox import command


def launch(client_runtime, gateway_runtime, public, config, audit, *, client_seconds=1800):
    if {p.name for p in pathlib.Path(config).iterdir()} != {"binding.json", "connection.json", "ca.crt", "token"}:
        raise ValueError("config directory must contain exactly four scoped files")
    if {p.name for p in pathlib.Path(public).iterdir()} != {"session.json"}:
        raise ValueError("public directory must contain only session.json")
    # One local gateway owner across bindings, in addition to each journal lock.
    lease_path = pathlib.Path.home() / ".local/state/reliops/azure/p3-gateway.lock"
    lease_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lease = os.open(lease_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        os.close(lease)
        raise
    # No token/config/audit descriptor is inherited by the client.
    c_read, g_write = os.pipe()
    g_read, c_write = os.pipe()
    descriptors = [c_read, g_write, g_read, c_write]
    processes = []
    try:
        gateway = subprocess.Popen(command(gateway_runtime, "gateway", "reliops.gateway.server",
            [(config, "/config", False), (audit, "/audit", True)]), stdin=g_read, stdout=g_write,
            stderr=subprocess.PIPE, close_fds=True, env={"PATH": "/usr/bin:/bin"})
        processes.append(gateway)
        client = subprocess.Popen(command(client_runtime, "client", "reliops.gateway.client",
            [(public, "/public", False)]), stdin=c_read, stdout=c_write,
            stderr=subprocess.PIPE, close_fds=True, env={"PATH": "/usr/bin:/bin"})
        processes.append(client)
        for fd in descriptors:
            os.close(fd)
        descriptors = []
        _, client_output = client.communicate(timeout=client_seconds)
        _, gateway_output = gateway.communicate(timeout=40)
        return {"client_exit": client.returncode, "gateway_exit": gateway.returncode,
                "client_output": client_output, "gateway_output": gateway_output}
    finally:
        for fd in descriptors:
            os.close(fd)
        for process in processes:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            if process.stderr:
                process.stderr.close()
        os.close(lease)


def main():
    parser = argparse.ArgumentParser()
    for name in ("client-runtime", "gateway-runtime", "public", "config", "audit"):
        parser.add_argument("--" + name, required=True, type=pathlib.Path)
    args = parser.parse_args()
    result = launch(args.client_runtime, args.gateway_runtime, args.public, args.config, args.audit)
    print(result["client_output"].decode())
    if result["gateway_exit"] or result["client_exit"]:
        raise SystemExit("sandbox process failed; retain private stderr")


if __name__ == "__main__":
    main()
