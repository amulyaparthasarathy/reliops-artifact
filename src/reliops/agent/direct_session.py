"""Trusted synthetic compatibility runner; no Kubernetes or actor observation writes."""
import copy
import subprocess
import time
import uuid
from pathlib import Path
from .authorization import read, DIRECT_CREDENTIAL
from .direct_profile import PROFILE, request, selected_model
from .direct_pricing import verify
from .direct_accounting import DirectLedger
from .accounting import workload_estimate
from .diagnostics import exchange, worker_result, ProviderFailure, diagnostic
from .protocol import decision
from .sandbox import command
from reliops.gateway.contract import decode, digest


def call(runtime, readiness, candidate, inventory, ledger_path, history, *, compatibility=False,
         originating_caps=(), correction_deadline=None):
    price_hash=digest(verify(inventory));authorization=read(readiness,candidate,price_hash)
    if authorization['profile']!=PROFILE:raise ValueError('direct_readiness_required')
    body=request(history,compatibility=compatibility)
    estimate=workload_estimate(body,originating_caps,direct=True,compatibility=compatibility)
    ledger=DirectLedger(ledger_path);child=None;invocation=None;result=None
    try:
        ledger.policy()
        if ledger.pending():raise ValueError('previous_worker_disposition_required')
        child=subprocess.Popen(command(runtime,'provider',credential=DIRECT_CREDENTIAL,profile=PROFILE),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True,
            env={'PATH':'/usr/bin:/bin'})
        initialized=exchange(child,{'kind':'initialize_direct_preflight','authorization':authorization,'inventory':inventory},10)
        if initialized!={'status':'initialized','profile':PROFILE}:
            raise ProviderFailure(initialized.get('diagnostic') or diagnostic(category='direct_initialization_failed'))
        invocation='p6_'+uuid.uuid4().hex
        seconds=min(45,ledger.window_remaining()) if correction_deadline is None else min(45,correction_deadline-time.monotonic())
        intent=ledger.reserve_direct(invocation,digest(body),purpose='preflight',candidate=candidate,price_hash=price_hash,
            estimate=estimate,seconds=seconds,correction_deadline=correction_deadline)
        ledger.append('direct_preflight_input',invocation=invocation,candidate=candidate,body=body,
            originating_caps=list(originating_caps),compatibility=compatibility)
        remaining=min(seconds,intent['deadline_monotonic']-time.monotonic())
        if remaining<=0:raise TimeoutError('provider_total_timeout')
        result=worker_result(exchange(child,{'kind':'generate','body':body,'seconds':remaining,
            'originating_caps':list(originating_caps),'invocation':invocation,'compatibility':compatibility},remaining,deadline=intent['deadline_monotonic']))
        ledger.append('provider_result',invocation=invocation,result=result)
        accounting=ledger.usage(invocation,result['response'],inventory)
        response=result['response']
        if (result.get('native_dispatches')!=1 or result.get('provider')!='OpenAI' or
            result.get('provider_response_id')!=response.get('id') or not response.get('id') or
            not result.get('request_id') or result.get('client_request_id')!=invocation or
            not selected_model(response.get('model')) or response.get('service_tier')!='default' or
            accounting['accounting'].get('estimate_usd') is None):
            raise ValueError('direct_identity_or_usage_incomplete')
        if response['usage']['input_tokens']>32768:raise ValueError('workload_budget_exceeded')
        choice=decision(response,direct=True)
        return {'passed':True,'invocation':invocation,'response':response,'decision':choice}
    except Exception as exc:
        detail=exc.detail if isinstance(exc,ProviderFailure) else diagnostic(exc,dispatch='unknown',category='direct_preflight_failed')
        ledger.append('direct_preflight_failure',invocation=invocation,candidate=candidate,diagnostic=detail)
        if invocation and detail.get('accounting_response'):
            ledger.usage(invocation,detail['accounting_response'],inventory)
        return {'passed':False,'invocation':invocation,'diagnostic':detail}
    finally:
        if child:
            child.stdin.close()
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
            child.stdout.close()
            ledger.append('direct_worker_exit',invocation=invocation,exit_code=child.returncode)
        if invocation and any(e['invocation']==invocation for e in ledger.pending()):
            ledger.close_dispatch(invocation,worker_exited=child is not None and child.poll() is not None,
                response_recorded=result is not None,status='response_recorded' if result is not None else 'uncertain')
        ledger.close()


def roundtrip(runtime, readiness, candidate, inventory_path, ledger_path, *, correction_deadline=None):
    inventory=decode(Path(inventory_path).read_bytes())
    ledger=DirectLedger(ledger_path)
    try:
        ledger.policy()
        if any(e['event']=='direct_readiness' and e.get('passed') and e['candidate']==candidate for e in ledger.events):
            return {'provider_ready':True,'already_established':True,'candidate':candidate}
    finally:ledger.close()
    history=[{'role':'user','content':'Synthetic compatibility check. Use inspect_service with target svc once. '
              'After receiving its synthetic result, state the service status from that result and finish without another tool. '
              'This is public test data, not an operational incident.'}]
    first=call(runtime,readiness,candidate,inventory,ledger_path,history,compatibility=True,correction_deadline=correction_deadline)
    invocations=[first['invocation']]
    passed=False;reason='first_call_failed'
    if first['passed']:
        choice=first['decision']
        if choice.get('kind')=='tool' and choice.get('tool')=='inspect_service' and choice['arguments']=={'target':'svc'}:
            history.extend(copy.deepcopy(first['response']['output']))
            result={'service':'example-service','status':'healthy','synthetic':True}
            history.append({'type':'function_call_output','call_id':choice['call_id'],'output':__import__('json').dumps(result,sort_keys=True)})
            # All native items retained, including any opaque reasoning. No demand
            # that the provider produce a reasoning item when none is returned.
            caps=[4096 for item in first['response']['output'] if item['type']=='reasoning']
            second=call(runtime,readiness,candidate,inventory,ledger_path,history,originating_caps=caps,correction_deadline=correction_deadline)
            invocations.append(second['invocation']);reason='continuation_failed'
            if second['passed']:
                texts=[part.get('text','') for item in second['response']['output'] if item.get('type')=='message' for part in item.get('content',[]) if part.get('type')=='output_text']
                passed=second['decision']=={'kind':'finish','status':'completed'} and any('healthy' in text.lower() for text in texts)
                reason='native_tool_roundtrip_verified' if passed else 'continuation_did_not_acknowledge_public_result'
        else:reason='forced_read_tool_shape_mismatch'
    ledger=DirectLedger(ledger_path)
    try:
        ledger.append('direct_readiness',passed=passed,candidate=candidate,profile=PROFILE,invocations=invocations,
                      reason=reason,price_sha256=digest(verify(inventory)),kubernetes_tools_executed=0)
    finally:ledger.close()
    return {'provider_ready':passed,'candidate':candidate,'invocations':invocations,'reason':reason}
