"""Trusted three-child anonymous-pipe launcher; no cloud lifecycle authority."""
import os
from pathlib import Path
import subprocess
import time
from datetime import datetime, timezone
from reliops.gateway.contract import Binding, INPUT_LIMIT, OUTPUT_LIMIT, decode
from reliops.gateway.wire import receive, send
from .accounting import Ledger, workload_estimate
from .protocol import CONTROL_FRAME
from .relay import run
from .sandbox import command
from .transcript import Transcript
from .diagnostics import exchange, worker_result


def launch(actor_runtime, gateway_runtime, provider_runtime, config, public, audit,
           credential, trace, task_ledger, *, attempt, price_hash, candidate, readiness, inventory):
    config, public, audit = Path(config), Path(public), Path(audit)
    if {p.name for p in config.iterdir()} != {"binding.json", "connection.json", "ca.crt", "token"}:
        raise ValueError("scoped_gateway_directory")
    binding = Binding.model_validate(decode((config/"binding.json").read_bytes()))
    session = decode((public/"session.json").read_bytes())
    if (binding.actor != "model_actor" or binding.execution_profile not in ("p6-openai-a-v3", "p6-openai-a-p5-v1", "p7-no-memory-v1", "m2-six-condition-v1", "m2-doc-six-condition-v1") or
            session["episode_id"] != binding.episode_id or
            (datetime.fromisoformat(binding.expires_at)-datetime.now(timezone.utc)).total_seconds() < 660):
        raise ValueError("fresh_P6_binding_required")
    from .authorization import read, DIRECT_CREDENTIAL as CREDENTIAL
    from .direct_pricing import verify
    from .direct_accounting import DirectLedger
    from reliops.gateway.contract import digest
    shared = binding.execution_profile == "p6-openai-a-p5-v1"
    p7 = binding.execution_profile == 'p7-no-memory-v1'
    m2 = binding.execution_profile in ('m2-six-condition-v1','m2-doc-six-condition-v1')
    if shared:
        from .shared_a_accounting import SharedLedger as DirectLedger
        from .shared_a_policy import price as verify
        from .p5_transcript import SharedATranscript
    if p7:
        from .p7_accounting import P7Ledger as DirectLedger
        from .p7_policy import price as verify
        from .p7_protocol import P7Transcript
    if m2:
        from .m2_accounting import M2Ledger as DirectLedger
        from .m2_policy import price as verify, treatment
        from .m2_profiles import transcript as transcript_class
        M2Transcript = transcript_class(binding.execution_profile)
    authorization = read(readiness, candidate, price_hash)
    if authorization['profile'] != binding.execution_profile:
        raise ValueError("launcher_authorization_profile")
    if str(Path(credential).absolute()) != CREDENTIAL or digest(verify(inventory)) != price_hash:
        raise ValueError("provider_authorization_mismatch")
    processes = []
    outcome = None
    gateway = None
    journal, accounting = Ledger(trace), DirectLedger(task_ledger)
    stop = time.monotonic()+600
    def spawn(args):
        child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, close_fds=True, env={"PATH": "/usr/bin:/bin"})
        processes.append(child)
        return child
    try:
        if (shared or p7 or m2) and accounting.policy()['approval'] != authorization:
            raise ValueError('shared_ledger_authorization_changed')
        provider = spawn(command(provider_runtime, "provider", credential=credential,profile=binding.execution_profile))
        initialization={"kind": "initialize_m2" if m2 else "initialize_p7" if p7 else "initialize_shared_a" if shared else "initialize_direct", "authorization": authorization, "inventory": inventory}
        if p7 or m2:
            cell=authorization['cells'][attempt-1]
            if cell['namespace']!=binding.namespace:raise ValueError('p7_launcher_cell_binding')
            initialization.update(slot=attempt,campaign=accounting.active_campaign())
        send(provider.stdin.fileno(), initialization,
             CONTROL_FRAME, min(stop, time.monotonic()+5))
        if receive(provider.stdout.fileno(), CONTROL_FRAME, min(stop, time.monotonic()+10)) != {"status": "initialized", "profile": binding.execution_profile}:
            raise ValueError("provider_initialization_failed")
        gateway = spawn(command(gateway_runtime, "gateway", mounts=[(config, "/config", False), (audit, "/audit", True)]))
        stop = time.monotonic()+600
        accounting.start_actor(attempt,candidate,stop)
        actor = spawn(command(actor_runtime, "actor"))
        def actor_send(value):
            send(actor.stdin.fileno(), value, CONTROL_FRAME, min(stop, time.monotonic()+5))
        def actor_receive():
            return receive(actor.stdout.fileno(), CONTROL_FRAME, stop)
        def gateway_call(value):
            send(gateway.stdin.fileno(), value, INPUT_LIMIT, min(stop, time.monotonic()+5))
            return receive(gateway.stdout.fileno(), OUTPUT_LIMIT, min(stop, time.monotonic()+35))
        def provider_call(body, seconds, invocation):
            result = exchange(provider, {"kind": "generate", "body": body, "seconds": seconds,
                              "originating_caps": transcript.originating_caps,'invocation':invocation,'compatibility':False}, seconds, deadline=stop)
            return worker_result(result)
        transcript = (M2Transcript(binding.episode_id,binding.public()["resources"],journal,*treatment(authorization,attempt)) if m2 else
                      P7Transcript(binding.episode_id,binding.public()['resources'],journal,cell['condition']) if p7 else
                      SharedATranscript(binding.episode_id, binding.public()["resources"], journal) if shared else
                      Transcript(binding.episode_id, binding.public()["resources"], journal,direct=True))
        outcome = run(actor_receive, actor_send, gateway_call, provider_call, transcript, accounting,
                   session["capability"], attempt=attempt, price_hash=price_hash,
                   seconds=max(0.001, stop-time.monotonic()),candidate=candidate,prices=inventory)
        outcome["revocation_deadline_monotonic"] = time.monotonic()+60
        return outcome
    finally:
        # No new tools/calls during grace. EOF lets gateway durably revoke before
        # its process exits. Scoped Kubernetes revocation belongs to controller.
        grace = outcome["revocation_deadline_monotonic"] if outcome else time.monotonic()+60
        for child in processes:
            if child.stdin:
                child.stdin.close()
        for child in reversed(processes):
            try:
                child.wait(timeout=max(0.001, grace-time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
            child.stdout.close()
        for pending in accounting.pending():
            accounting.close_dispatch(pending['invocation'],worker_exited=True,status='worker_terminated_uncertain')
        if outcome is not None:
            outcome["gateway_exit"] = gateway.returncode if gateway else None
        journal.close()
        accounting.close()
