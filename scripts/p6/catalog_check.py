#!/usr/bin/env python3
"""One explicitly authorized catalog GET; never calls a smoke/inference interface."""
import argparse
import json
from pathlib import Path
import subprocess
from reliops.agent.accounting import Ledger
from reliops.agent.authorization import read, CREDENTIAL
from reliops.agent.credentials import inspect_path
from reliops.agent.diagnostics import exchange, worker_result, ProviderFailure
from reliops.agent.pricing import verify
from reliops.agent.sandbox import command
from reliops.gateway.contract import decode, digest


def check(runtime, readiness, candidate, inventory, ledger_path):
    public = decode(inventory.read_bytes())
    authorization = read(readiness, candidate, digest(verify(public)))
    inspect_path(CREDENTIAL)  # metadata only; value read only inside the worker
    ledger = Ledger(ledger_path)
    child = None
    result = {'http_status': None, 'result': 'worker_unavailable', 'complete': False,
              'selected_model_present': None}
    try:
        intent = ledger.reserve_catalog('owner-p6-catalog-diagnostic-2026-11-03')
        try:
            child = subprocess.Popen(command(runtime, 'provider', credential=CREDENTIAL),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                close_fds=True, env={'PATH': '/usr/bin:/bin'})
            initialized = exchange(child, {'kind': 'initialize_catalog', 'authorization': authorization, 'inventory': public}, 10)
            if initialized != {'status': 'initialized', 'profile': authorization['profile'], 'mode': 'catalog_only'}:
                raise ValueError('catalog_initialization_failed')
            result = worker_result(exchange(child, {'kind': 'catalog'}, 15))
        except (ProviderFailure, ValueError, OSError):
            pass  # no stderr, arbitrary exceptions or response-body fallback
        ledger.append('catalog_result', intent_sequence=intent['sequence'], candidate=candidate, result=result)
        return result
    finally:
        if child:
            child.stdin.close()
            try: child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill();child.wait(timeout=5)
            child.stdout.close()
            ledger.append('catalog_worker_exit', exit_code=child.returncode)
        ledger.close()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('runtime','readiness','inventory','ledger'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--candidate',required=True)
    a=p.parse_args()
    print(json.dumps(check(a.runtime,a.readiness,a.candidate,a.inventory,a.ledger),sort_keys=True))
