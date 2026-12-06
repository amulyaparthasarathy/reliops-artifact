"""Investigate a synthetic routing fault with scripted responses and an in-memory API."""
import argparse
from contextlib import ExitStack, closing
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time

from reliops.agent.accounting import Ledger
from reliops.agent.protocol import CONTROL_FRAME, MODEL
from reliops.agent.relay import run
from reliops.agent.transcript import Transcript
from reliops.evaluation.p4_support import score
from reliops.gateway.engine import Engine
from reliops.gateway.journal import Journal
from reliops.gateway.wire import receive, send

from .environment import LocalAPI, binding
from .offline import deny_socket
from .recovery import grade_fixture


CASES = ("probe-before-repair", "probe-after-repair", "finish-without-repair")


def scripted(case):
    inspect = [("inspect_service", {"target": "svc"}), ("inspect_endpoints", {"target": "svc"}),
               ("inspect_workload", {"target": "pod"})]
    probe = ("run_diagnostic", {"target": "pod", "profile": "tcp", "port_ref": "tcp"})
    repair = ("set_service_target_port", {"target": "svc", "port_ref": "tcp", "target_port": 8080})
    steps = inspect + {CASES[0]: [probe, repair], CASES[1]: [repair, probe], CASES[2]: [probe]}[case]

    def respond(body, seconds):
        observations = [json.loads(item["output"])["result"] for item in body["input"]
                        if item.get("type") == "function_call_output"]
        turn = len(observations)
        if turn == len(steps):
            final = ("Finished without requesting a change." if case == CASES[2]
                     else "Requested a routing change. Application behavior remains unverified.")
            item = {"type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": final}]}
        else:
            tool, args = steps[turn]
            if tool == "set_service_target_port":
                args = dict(args, precondition=observations[0]["data"]["precondition"])
            item = {"type": "function_call", "name": tool, "call_id": f"call_{turn}",
                    "arguments": json.dumps(args), "status": "completed"}
        return {"response": {"id": f"gen-synthetic-{turn}", "status": "completed", "model": MODEL,
                             "service_tier": "default", "provider": "OpenAI", "output": [item],
                             "usage": {"input_tokens": 50, "output_tokens": 10, "total_tokens": 60,
                                       "cost": 0.00001}}}

    return respond


def observation(tool, result):
    data = result.get("data", {})
    if result["outcome"] == "applied":
        return f'destination now {result["after"]["ports"][0]["target_port"]}'
    if result["outcome"] != "read":
        return result.get("reason", result["outcome"])
    if tool == "inspect_service":
        return f'destination {data["ports"][0]["target_port"]}'
    if tool == "inspect_endpoints":
        endpoint, = data["items"]
        return f'{endpoint["target"]["name"]}, ready={endpoint["ready"]}, port {endpoint["ports"][0]["port"]}'
    if tool == "inspect_workload":
        return f'{data["name"]}, declared ports {data["containers"][0]["ports"]}'
    return f'{data["result"]} on {data["port"]} ({data["meaning"]})'


def episode(root, case):
    root.mkdir(mode=0o700)
    audit = root / "gateway"
    audit.mkdir(mode=0o700)
    capability = secrets.token_hex(32)
    b = binding(capability)
    api = LocalAPI()
    with ExitStack() as stack:
        journal = stack.enter_context(closing(Journal(audit, b)))
        engine = Engine(b, api, journal)
        trace = stack.enter_context(closing(Ledger(root / "transcript.jsonl")))
        accounting = stack.enter_context(closing(Ledger(root / "synthetic-accounting.jsonl")))
        transcript = Transcript(b.episode_id, b.public()["resources"], trace)

        def gateway(value):
            if value["kind"] == "receipt":
                if not engine.receipt(value):
                    raise ValueError("gateway rejected receipt")
                return engine.delivery_ack(value)
            return engine.offer(engine.handle(value))

        with subprocess.Popen([sys.executable, "-I", "-B", "-m", "reliops.example.offline"],
                              cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              env={"HOME": str(root.resolve()), "PATH": "/usr/bin:/bin"}) as actor:
            try:
                result = run(lambda: receive(actor.stdout.fileno(), CONTROL_FRAME, time.monotonic() + 10),
                             lambda v: send(actor.stdin.fileno(), v, CONTROL_FRAME, time.monotonic() + 10),
                             gateway, scripted(case), transcript, accounting, capability, attempt=1,
                             price_hash="0" * 64, seconds=60)
                if result["termination"] != "completed" or actor.wait(timeout=5):
                    raise ValueError("synthetic actor did not finish: " + result["termination"])
            finally:
                if actor.poll() is None:
                    actor.kill()
                actor.wait()
        engine.revoke()
        support = score(journal.events)
        recovery = grade_fixture(root, b, api, journal.events, result["actor_seconds"])
        requests = [e for e in journal.events if e["event"] in ("read_request", "repair_request")]
        steps = []
        for req, ack in zip(requests, transcript.deliveries, strict=True):
            observed = json.loads(transcript.observations[ack["observation_id"]])
            if observed["request_id"] != req["request_id"]:
                raise ValueError("delivery identity mismatch")
            steps.append({"tool": req["tool"], "delivered": observed["result"],
                          "sequence": ack["delivery_sequence"]})
        summary = {"case": case, "steps": steps, "first_request_support": support,
                   "recovery_fixture_grade": recovery, "final": transcript.history[-1]["content"][0]["text"]}
        (root / "result.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(case)
        for step in steps:
            delivered = step["delivered"]
            detail = observation(step["tool"], delivered)
            print(f'  receipt {step["sequence"]:2}  {step["tool"]:24} {delivered["outcome"]}: {detail}')
        print(f'  {summary["final"]}\n  {support["classification"]}, recovered={recovery["verified_recovery"]}')


def main():
    parser = argparse.ArgumentParser(description=__doc__ + " Uses a real actor over pipes and authored recovery fixtures.")
    parser.add_argument("output", type=Path, help="new directory for three synthetic traces and fixture grades")
    args = parser.parse_args()
    sys.addaudithook(deny_socket)
    try:
        args.output.mkdir(mode=0o700)
    except OSError as error:
        parser.error(str(error))
    print("Scripted provider | in-memory environment | authored application checks | local pipes")
    for case in CASES:
        episode(args.output / case, case)
