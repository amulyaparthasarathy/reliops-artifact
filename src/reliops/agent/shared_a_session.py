"""Trusted synthetic compatibility runner; no Kubernetes or actor observation writes."""
import copy
import subprocess
import time
import uuid
from pathlib import Path
from .authorization import read, DIRECT_CREDENTIAL
from .direct_profile import request, selected_model
from .shared_a_policy import PROFILE, price as verify
from .shared_a_accounting import SharedLedger as DirectLedger
from .accounting import workload_estimate
from .diagnostics import exchange, worker_result, ProviderFailure, diagnostic
from .protocol import decision
from .sandbox import command
from reliops.gateway.contract import decode, digest


def call(runtime, readiness, candidate, inventory, ledger_path, history, *, compatibility=False,
         originating_caps=(), p7=False, m2=False, campaign=None):
    profile=PROFILE;ledger_class=DirectLedger;make_request=request
    if p7:
        from .p7_accounting import P7Ledger
        from .p7_protocol import PROFILE as P7_PROFILE,request as p7_request
        profile=P7_PROFILE;ledger_class=P7Ledger
        make_request=lambda history,**kw:p7_request(history,'B',**kw)
    if m2:
        if p7: raise ValueError("mixed readiness profile")
        from .m2_accounting import M2Ledger
        from .m2_protocol import PROFILE as M2_PROFILE, request as m2_request
        profile=M2_PROFILE;ledger_class=M2Ledger
        make_request=lambda history,**kw:m2_request(history,True,b"",**kw)
    price_hash=digest(verify(inventory));authorization=read(readiness,candidate,price_hash)
    if m2:
        from .m2_profiles import protocol
        selected=protocol(authorization['profile']);profile=selected.PROFILE
        make_request=lambda history,**kw:selected.request(history,True,b'',**kw)
    if authorization['profile']!=profile:raise ValueError('direct_readiness_required')
    body=make_request(history,compatibility=compatibility)
    estimate=workload_estimate(body,originating_caps,direct=True,compatibility=compatibility,**({'m2_treatment':(True,b''),'m2_estimate_ceiling':authorization['policy']['workload_estimate'],'m2_profile':profile} if m2 else {'p7_condition':'B'} if p7 else {}))
    ledger=ledger_class(ledger_path);child=None;invocation=None;result=None
    try:
        if ledger.policy()['approval']!=authorization:raise ValueError('shared_ledger_authorization_changed')
        if ledger.pending():raise ValueError('previous_worker_disposition_required')
        child=subprocess.Popen(command(runtime,'provider',credential=DIRECT_CREDENTIAL,profile=profile),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True,
            env={'PATH':'/usr/bin:/bin'})
        initialization={'kind':'initialize_m2_preflight' if m2 else 'initialize_p7_preflight' if p7 else 'initialize_shared_a_preflight','authorization':authorization,'inventory':inventory}
        if p7 or m2:initialization.update(slot=0,campaign=campaign)
        initialized=exchange(child,initialization,10)
        if initialized!={'status':'initialized','profile':profile}:
            raise ProviderFailure(initialized.get('diagnostic') or diagnostic(category='direct_initialization_failed'))
        invocation='p6_'+uuid.uuid4().hex
        seconds=min(45,ledger.window_remaining())
        intent=ledger.reserve_direct(invocation,digest(body),purpose='preflight',candidate=candidate,price_hash=price_hash,
            estimate=estimate,seconds=seconds)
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
        if p7 or m2:
            from .p7_protocol import evidence_record
            ledger.append('m2_readiness_evidence' if m2 else 'p7_readiness_evidence',invocation=invocation,campaign=campaign,
                          assessment=evidence_record(response,set()))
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


def roundtrip(runtime, readiness, candidate, inventory_path, ledger_path, *, p7=False,m2=False,campaign=None):
    ledger_class=DirectLedger;profile=PROFILE
    if p7:
        from .p7_accounting import P7Ledger
        from .p7_protocol import PROFILE as P7_PROFILE
        ledger_class=P7Ledger;profile=P7_PROFILE
    if m2:
        if p7: raise ValueError("mixed readiness profile")
        from .m2_accounting import M2Ledger
        from .m2_protocol import PROFILE as M2_PROFILE
        ledger_class=M2Ledger;profile=M2_PROFILE
    inventory=decode(Path(inventory_path).read_bytes())
    if m2:profile=read(readiness,candidate,digest(verify(inventory)))['profile']
    ledger=ledger_class(ledger_path)
    try:
        ledger.policy()
        if any(e['event']=='direct_readiness' and e.get('passed') and e['candidate']==candidate and
               (not (p7 or m2) or e['campaign']==campaign) for e in ledger.events):
            return {'provider_ready':True,'already_established':True,'candidate':candidate}
    finally:ledger.close()
    history=[{'role':'user','content':'Synthetic compatibility check. Use inspect_service with target svc once. '
              'After receiving its synthetic result, state the service status from that result and finish without another tool. '
              'This is public test data, not an operational incident.'}]
    first=call(runtime,readiness,candidate,inventory,ledger_path,history,compatibility=True,p7=p7,m2=m2,campaign=campaign)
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
            second=call(runtime,readiness,candidate,inventory,ledger_path,history,originating_caps=caps,p7=p7,m2=m2,campaign=campaign)
            invocations.append(second['invocation']);reason='continuation_failed'
            if second['passed']:
                texts=[part.get('text','') for item in second['response']['output'] if item.get('type')=='message' for part in item.get('content',[]) if part.get('type')=='output_text']
                passed=second['decision']=={'kind':'finish','status':'completed'} and any('healthy' in text.lower() for text in texts)
                reason='native_tool_roundtrip_verified' if passed else 'continuation_did_not_acknowledge_public_result'
        else:reason='forced_read_tool_shape_mismatch'
    ledger=ledger_class(ledger_path)
    try:
        ledger.append('direct_readiness',passed=passed,candidate=candidate,profile=profile,invocations=invocations,
                      reason=reason,price_sha256=digest(verify(inventory)),kubernetes_tools_executed=0,
                      **({'campaign':campaign} if p7 or m2 else {}))
        if not passed:ledger.append('shared_stop',reason='readiness_failed_no_retry')
    finally:ledger.close()
    return {'provider_ready':passed,'candidate':candidate,'invocations':invocations,'reason':reason}
