"""Sandbox entry point. Only files explicitly mounted by the launcher are read."""
import pathlib
import signal
import time
from .contract import Binding, INPUT_LIMIT, OUTPUT_LIMIT, SESSION_SECONDS, TOOL_SECONDS, decode
from .engine import Engine
from .journal import AuditFailure, Journal
from .kube import Connection, Kubernetes
from .wire import receive, send
from .raw import RawStore


def deadline(*_):
    raise TimeoutError("overall tool deadline")


def main():
    binding = Binding.model_validate(decode(pathlib.Path("/config/binding.json").read_bytes()))
    connection = Connection.model_validate(decode(pathlib.Path("/config/connection.json").read_bytes()))
    journal = Journal("/audit", binding)
    api = Kubernetes(connection, binding, RawStore("/audit"))
    engine = Engine(binding, api, journal)
    signal.signal(signal.SIGALRM, deadline)
    stop = time.monotonic() + engine.session_seconds
    obs = None
    audit_failed = False
    try:
        while time.monotonic() < stop:
            try:
                value = receive(0, INPUT_LIMIT, min(stop, time.monotonic() + (75 if engine.p6 else 60)))
            except ValueError:
                engine.event("malformed", diagnostic="invalid bounded frame or JSON")
                raise
            if isinstance(value, dict) and value.get("kind") == "receipt":
                accepted = engine.receipt(value)
                if engine.p6:
                    if not accepted:
                        raise ValueError("P6 receipt rejected")
                    send(1, engine.delivery_ack(value), OUTPUT_LIMIT, time.monotonic() + 5)
                continue
            seconds = min(TOOL_SECONDS, max(0.001, stop-time.monotonic())) if engine.p4 else TOOL_SECONDS
            signal.setitimer(signal.ITIMER_REAL, seconds)
            try:
                obs = engine.handle(value)
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
            if obs.get("kind") == "observation":
                obs = engine.offer(obs)
            send(1, obs, OUTPUT_LIMIT, time.monotonic() + 5)
    except (EOFError, TimeoutError, BrokenPipeError, ValueError):
        if obs and obs.get("kind") == "observation" and obs["observation_id"] in engine.pending:
            engine.delivery_failed(obs, "channel_closed_or_incomplete")
        engine.revoke("channel_close")
    except AuditFailure:
        audit_failed = True
        # A prior durable dispatch intent remains unresolved. No clean completion.
        raise SystemExit(2) from None
    finally:
        if not audit_failed and not engine.revoked:
            engine.revoke("session_deadline")
        journal.close()


if __name__ == "__main__":
    main()
