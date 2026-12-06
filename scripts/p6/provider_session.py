#!/usr/bin/env python3
"""Bounded private metadata/smoke session; requires the completed owner handoff."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import time
import uuid
from reliops.agent.accounting import Ledger, charge_bound, workload_estimate
from reliops.agent.authorization import read, CREDENTIAL
from reliops.agent.pricing import verify
from reliops.agent.protocol import CONTROL_FRAME, TASK, decision, request
from reliops.agent.sandbox import command
from reliops.gateway.contract import decode, digest
from reliops.gateway.wire import receive, send
from reliops.agent.diagnostics import ProviderFailure, diagnostic, projection, record_failure, worker_result, exchange as pipe_exchange


def session(runtime, readiness, candidate, inventory_path, ledger_path, operation):
    inventory=decode(inventory_path.read_bytes())
    price=verify(inventory)
    authorization=read(readiness,candidate,digest(price))
    ledger=Ledger(ledger_path)
    child=None
    try:
        child=subprocess.Popen(command(runtime,'provider',credential=CREDENTIAL),stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True,
                               env={'PATH':'/usr/bin:/bin'})
        def exchange(value, seconds):
            return pipe_exchange(child,value,seconds)
        initialized=exchange({'kind':'initialize','authorization':authorization,'inventory':inventory},10)
        if initialized.get('status')!='initialized':
            raise ValueError('provider_initialization_failed')
        if operation=='key':
            ledger.metadata_reserve('key')
            result=exchange({'kind':'metadata','operation':'key','generation_id':None},10)
            if result.get('status')!='ok':
                raise ValueError('key_access_check_failed')
            safe=result['result']
            remaining=safe.get('limit_remaining')
            # Null key limits do not prove available account credit. This gate
            # cannot infer a shared grant balance from an unrestricted key.
            access=remaining is not None and Decimal(str(remaining)) >= Decimal('0.30')
            expiry=safe.get('expires_at')
            if expiry is not None:
                access=access and datetime.fromisoformat(expiry.replace('Z','+00:00'))>datetime.now(timezone.utc)
            ledger.append('key_access',metadata=safe,available_reservation_proven=access)
            return {'access_ready':access,'safe_metadata':safe}
        if operation!='smoke' or not any(e['event']=='key_access' and e['available_reservation_proven'] for e in ledger.events):
            raise ValueError('key_access_required')
        body=request([{'role':'user','content':TASK+'\nSynthetic public service reference: svc. Please call inspect_service for svc.'}])
        estimate=workload_estimate(body)
        invocation='smoke_'+uuid.uuid4().hex
        ledger.reserve(invocation,0,digest(body),charge_bound(),digest(price),smoke=True)
        ledger.append('smoke_input',invocation=invocation,body=body,local_workload_estimate=estimate,candidate=candidate)
        try:
            value=worker_result(exchange({'kind':'generate','body':body,'seconds':45,'originating_caps':[]},45))
        except ProviderFailure as exc:
            detail=record_failure(ledger,invocation,exc.detail,candidate=candidate)
            ledger.append('smoke_outcome',passed=False,candidate=candidate,invocation=invocation)
            return {'smoke_passed':False,'invocation':invocation,'candidate':candidate,
                    'diagnostic':detail,'gross_committed_usd':str(ledger.committed())}
        ledger.append('provider_result',invocation=invocation,result=value)
        response=value['response']
        stage='accounting'
        try:
            settled=ledger.settle(invocation,response)
            stage='output_validation'
            selected=decision(response)
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            detail=diagnostic(exc,stage=stage,dispatch='response_received',
                              state={'accounting_response':projection(response)})
            ledger.append('provider_failure',invocation=invocation,candidate=candidate,diagnostic=detail)
            ledger.append('smoke_outcome',passed=False,candidate=candidate,invocation=invocation)
            return {'smoke_passed':False,'invocation':invocation,'candidate':candidate,
                    'diagnostic':detail,'gross_committed_usd':str(ledger.committed())}
        generation=response.get('id')
        ledger.metadata_reserve('generation',generation)
        try:
            metadata=exchange({'kind':'metadata','operation':'generation','generation_id':generation},10)
        except ProviderFailure as exc:
            ledger.append('provider_failure',invocation=invocation,candidate=candidate,diagnostic=exc.detail)
            metadata={'status':'unavailable'}
        metadata_ok=metadata.get('status')=='ok'
        safe=metadata.get('result',{})
        ledger.append('generation_metadata',invocation=invocation,generation_id=generation,status=metadata.get('status'),metadata=safe)
        passed=(settled and value.get('native_dispatches')==1 and selected['kind']=='tool' and
                response.get('model')=='openai/gpt-6-luna' and response.get('service_tier')=='default' and
                response['usage']['input_tokens']<=32768 and metadata_ok and safe.get('provider_name')=='OpenAI' and
                any(i['type']=='reasoning' and i.get('encrypted_content') for i in response['output']))
        ledger.append('smoke_outcome',passed=passed,candidate=candidate,invocation=invocation)
        return {'smoke_passed':passed,'invocation':invocation,'candidate':candidate,'gross_committed_usd':str(ledger.committed())}
    finally:
        if child:
            child.stdin.close()
            try: child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill();child.wait(timeout=5)
            child.stdout.close()
            ledger.append('provider_worker_exit',operation=operation,exit_code=child.returncode)
        ledger.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('runtime','readiness','inventory','ledger'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--candidate',required=True)
    p.add_argument('operation',choices=('key','smoke','direct-roundtrip'))
    p.add_argument('--correction-deadline',type=float)
    a=p.parse_args()
    if a.operation=='direct-roundtrip':
        from reliops.agent.direct_session import roundtrip
        outcome=roundtrip(a.runtime,a.readiness,a.candidate,a.inventory,a.ledger,correction_deadline=a.correction_deadline)
    else:outcome=session(a.runtime,a.readiness,a.candidate,a.inventory,a.ledger,a.operation)
    print(json.dumps(outcome,sort_keys=True))
    raise SystemExit(0 if outcome.get('provider_ready',outcome.get('smoke_passed', outcome.get('access_ready', False))) else 2)
