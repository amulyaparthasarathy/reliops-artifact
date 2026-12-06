"""Trusted serial relay. Injectable I/O permits deterministic local transport tests.

Local workload estimates and versioned admission policies are separate.
No actor-controlled endpoint, history or model field.
"""
import time
import uuid
from reliops.gateway.contract import MUTATIONS, digest, encode
from .accounting import Blocked, charge_bound, workload_estimate
from .protocol import CONTROL_FRAME, MODEL_FRAME
from .diagnostics import ProviderFailure, diagnostic, projection, record_failure


def run(actor_receive, actor_send, gateway, provider, transcript, task_ledger,
        capability, *, attempt, price_hash, seconds=600, bounder=workload_estimate, metadata=None,
        candidate=None, prices=None):
    if not 0 < seconds <= 600:
        raise ValueError("actor_time_limit")
    started = time.monotonic()
    deadline = started+seconds
    shared = transcript.profile in ('p6-openai-a-p5-v1','p7-no-memory-v1','m2-six-condition-v1','m2-doc-six-condition-v1') if hasattr(transcript,'profile') else False
    if shared:
        starts=[e for e in task_ledger.events if e['event']=='direct_actor_start' and e['attempt']==attempt]
        if len(starts)!=1:raise ValueError('shared_actor_clock_missing')
        started=starts[0]['clock']['monotonic'];deadline=starts[0]['deadline']
    last_dispatch = None
    calls = tools = repairs = 0
    status = "not_started"
    actor_send({"episode_id": transcript.episode_id, **({'direct':True} if transcript.direct else {})})
    try:
        while True:
            if time.monotonic() >= deadline:
                raise Blocked("actor_time_limit")
            control = actor_receive()
            if control != {"kind": "next"}:
                raise ValueError("actor_control_sequence")
            if calls >= 32:
                raise Blocked("model_call_limit")
            body = transcript.input()
            if len(encode(body)) > CONTROL_FRAME-1024:
                raise Blocked("model_input_frame_limit")
            m2 = getattr(transcript,'profile',None) in ('m2-six-condition-v1','m2-doc-six-condition-v1')
            ceiling = task_ledger.policy()['policy']['workload_estimate'] if m2 else 32768
            input_bound = (bounder(body,transcript.originating_caps,direct=True,m2_treatment=(transcript.evidence_on,transcript.memory),m2_estimate_ceiling=ceiling,m2_profile=transcript.profile) if m2 else
                           bounder(body,transcript.originating_caps,direct=True,p7_condition=transcript.condition) if getattr(transcript,'profile',None)=='p7-no-memory-v1' else
                           bounder(body, transcript.originating_caps,direct=True) if transcript.direct else
                           bounder(body, transcript.originating_caps))
            if type(input_bound) is not int or not 0 <= input_bound <= ceiling:
                raise Blocked("workload_estimate_exceeded")
            invocation = ('p6_' if transcript.direct else 'inv_')+uuid.uuid4().hex
            remaining=deadline-time.monotonic()
            if remaining<=0:raise Blocked('actor_time_limit')
            call_seconds=min(45,remaining)
            if transcript.direct:
                intent=task_ledger.reserve_direct(invocation,digest(body),purpose='episode',candidate=candidate,
                    price_hash=price_hash,estimate=input_bound,seconds=call_seconds,attempt=attempt)
            else:task_ledger.reserve(invocation, attempt, digest(body), charge_bound(), price_hash)
            transcript.ledger.append("provider_input", invocation=invocation, body=body,
                                     input_sha256=digest(body), local_workload_estimate=input_bound, estimate_method="utf8-quarter-plus-framing-and-origin-caps-v1",
                                     deliveries=transcript.deliveries,
                                     reservation_sha256=task_ledger.previous)
            calls += 1
            remaining = min(deadline,intent['deadline_monotonic'])-time.monotonic() if transcript.direct else deadline-time.monotonic()
            if remaining <= 0:
                if time.monotonic() >= deadline:raise Blocked("actor_time_limit")
                raise TimeoutError('provider_total_timeout')
            # Provider exception is terminal. Its reservation remains uncertain.
            try:
                last_dispatch=time.monotonic()
                if last_dispatch>=deadline:raise TimeoutError('actor_deadline')
                result = provider(body,min(call_seconds,remaining),invocation) if transcript.direct else provider(body,min(45,remaining))
            except Exception as exc:
                status = "timeout" if isinstance(exc, TimeoutError) else "provider_error"
                detail = exc.detail if isinstance(exc, ProviderFailure) else diagnostic(exc, dispatch='unknown')
                if transcript.direct:
                    task_ledger.append('provider_failure',invocation=invocation,diagnostic=detail)
                    task_ledger.usage(invocation,detail.get('accounting_response',{}),prices)
                else:record_failure(task_ledger, invocation, detail)
                break
            if len(encode(result)) > MODEL_FRAME:
                raise ValueError("provider_response_limit")
            task_ledger.append("provider_result", invocation=invocation, result=result)
            if hasattr(task_ledger,'verify_result'):
                task_ledger.verify_result(invocation,result)
            response = result["response"]
            try:
                if transcript.direct:
                    task_ledger.usage(invocation,response,prices)
                    task_ledger.close_dispatch(invocation,response_recorded=True,status='response_recorded')
                else:task_ledger.settle(invocation, response)
            except (ValueError, ArithmeticError) as exc:
                task_ledger.append('provider_failure', invocation=invocation,
                    diagnostic=diagnostic(exc, stage='accounting', dispatch='response_received',
                                          state={'accounting_response': projection(response)}))
                raise
            usage=response.get('usage') if isinstance(response.get('usage'),dict) else {}
            actual_input = usage.get("input_tokens")
            if type(actual_input) is int and actual_input > 32768:
                if hasattr(transcript,'record_output'):transcript.record_output(invocation,response)
                else:transcript.ledger.append("model_output", invocation=invocation, response=response)
                raise Blocked("workload_budget_exceeded")
            from .direct_profile import selected_model
            model_ok=selected_model(response.get('model')) if transcript.direct else response.get('model')=='openai/gpt-6-luna'
            if not model_ok or response.get("service_tier") != "default":
                transcript.ledger.append("model_output", invocation=invocation, response=response)
                raise Blocked("returned_route_or_tier_mismatch")
            upstream = result.get('provider') if transcript.direct else response.get("provider")
            if upstream is None and metadata is not None:
                task_ledger.metadata_reserve("generation", response.get("id"))
                information = metadata(response["id"], min(10, max(0, deadline-time.monotonic())))
                task_ledger.append("generation_metadata", invocation=invocation, metadata=information)
                upstream = information.get("provider_name")
            if upstream != "OpenAI":
                transcript.ledger.append("model_output", invocation=invocation, response=response)
                raise Blocked("upstream_identity_unconfirmed")
            try:
                selected = transcript.output(invocation, response)
            except (ValueError, KeyError, TypeError) as exc:
                task_ledger.append('provider_failure', invocation=invocation,
                    diagnostic=diagnostic(exc, stage='output_validation', dispatch='response_received',
                                          state={'accounting_response': projection(response)}))
                raise
            actor_send(response)
            actual = actor_receive()
            if actual != selected:
                raise ValueError("actor_changed_model_decision")
            if selected["kind"] == "finish":
                status = selected["status"]
                break
            transcript.match_tool(actual)
            if tools >= 32 or (selected["tool"] in MUTATIONS and repairs >= 3):
                raise Blocked("tool_or_repair_limit")
            if time.monotonic() >= deadline:
                raise Blocked("actor_time_limit")
            tools += 1
            repairs += selected["tool"] in MUTATIONS
            rid = "req_"+uuid.uuid4().hex
            transcript.ledger.append("gateway_request", invocation=invocation, request_id=rid,
                                     tool=selected["tool"], arguments=selected["arguments"])
            last_dispatch=time.monotonic()
            if last_dispatch>=deadline:raise Blocked('actor_time_limit')
            envelope = gateway({"kind": "request", "request_id": rid, "capability": capability,
                                "tool": selected["tool"], "arguments": selected["arguments"]})
            if envelope.get("kind") != "observation":
                raise ValueError("gateway_transport_or_policy_envelope")
            actor_send(envelope)
            receipt = actor_receive()
            expected = {"kind": "receipt", **{k: envelope[k] for k in ("observation_id", "occurrence", "sha256")}}
            if receipt != expected:
                raise ValueError("actor_receipt_mismatch")
            ack = gateway({**receipt, "capability": capability})
            transcript.delivered(envelope, receipt, ack, rid, invocation)
            actor_send({"kind": "accepted"})
            # Unknown mutation effects stop even if the actor asks to continue.
            raw = transcript.observations[envelope["observation_id"]]
            from reliops.gateway.contract import decode
            if decode(raw)["result"].get("outcome") == "unknown":
                raise ValueError("unknown_mutation_effect")
    except Blocked as exc:
        status = str(exc)
    except TimeoutError:
        status = "timeout"
    except (ValueError, KeyError, TypeError, EOFError, BrokenPipeError):
        status = "format_or_transport_error"
    finally:
        # Launcher owns process termination/revocation. This result never grades
        # recovery or claims harness validity by itself.
        transcript.ledger.append("termination", status=status, calls=calls, tools=tools, repairs=repairs)
        try:
            actor_send({"kind": "stop", "status": status})
        except (OSError, TimeoutError):
            pass
    ended=time.monotonic()
    timing={}
    if shared:
        timing={'version':'shared-a-active-clock-v1','started':started,'deadline':deadline,'ended':ended,
                'last_dispatch':last_dispatch,'active_seconds':min(ended,deadline)-started,'wall_seconds':ended-started}
        transcript.ledger.append('actor_timing',timing=timing)
    return {**({'actor_timing':timing,'actor_wall_seconds':ended-started} if shared else {}),
            "termination": status, "calls": calls, "tools": tools, "repairs": repairs,
            "actor_seconds": timing['active_seconds'] if shared else ended-started}
