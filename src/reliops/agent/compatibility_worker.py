"""One selected-file diagnostic worker. No actor, gateway, metadata or discovery."""
import copy
import os
from pathlib import Path
import signal
import time
from reliops.gateway.contract import digest, encode
from reliops.gateway.wire import receive, send
from .compatibility_contract import (FRAME, HISTORY, RESULT, Resolved, body_for, require,
                                      validate_authorization)
from .inference_adapters import normalize
from .credentials import read_key


def validated_body(plan, step, body, context, *, raw_http=False):
    host, variant = step.split('.')
    r = Resolved(encode(plan['profiles'][host]))
    if raw_http:
        require(step == 'openrouter.raw-control', 'raw_scope')
        require(body == body_for(r, 'initial'), 'raw_body_changed')
    elif variant == 'continuation':
        require(isinstance(context, dict) and set(context) == {'prior_response', 'delivered_result_utf8'}, 'continuation_context')
        native = context['prior_response']
        selected = normalize(r, native)['selected']
        require(selected.get('kind') == 'tool' and selected.get('tool') == 'inspect_service' and
                selected.get('arguments') == {'target': 'svc'} and context['delivered_result_utf8'] == RESULT,
                'undeclared_tool_fixture')
        history = copy.deepcopy(HISTORY)+copy.deepcopy(native['output'])
        history.append({'type': 'function_call_output', 'call_id': selected['call_id'], 'output': RESULT})
        require(body == body_for(r, variant, history), 'native_history_changed')
    else:
        require(context is None and body == body_for(r, variant), 'request_changed')
    return r


def fake_transport(resolved, step):
    import httpx
    from .inference_worker import fake_response, fake_key
    def respond(req):
        require(str(req.url) == resolved.profile.provider.endpoint and req.method == 'POST', 'test_destination')
        require(req.headers.get('authorization') == 'Bearer '+fake_key(resolved.profile.provider.host), 'test_selected_key')
        value = fake_response(resolved, 0 if step.endswith('.initial') else 1)
        value['usage'].update(input_tokens_details={'cached_tokens': 5, 'cache_write_tokens': 10},
                              output_tokens_details={'reasoning_tokens': 2})
        if resolved.profile.provider.host == 'openrouter':
            value['usage']['cost'] = '0.0001'
        if not step.endswith('.initial'):
            value['output'][-1]['content'][0]['text'] = 'The synthetic service is healthy.'
        return httpx.Response(200, json=value, headers={'x-request-id': 'req_synthetic'})
    return httpx.MockTransport(respond)


def serve(read, write, *, transport_factory=None):
    """Test injection is trusted Python, never serialized input or a CLI option."""
    init = read()
    require(isinstance(init, dict) and set(init) == {'plan', 'authorization', 'prices', 'step', 'body', 'context', 'deadline'}, 'worker_init_schema')
    p, a, prices, step = [init[k] for k in ('plan', 'authorization', 'prices', 'step')]
    validate_authorization(a, p, prices, a.get('mode'))
    require(a['mode'] in ('simulate', 'execute') and step in a['permitted_steps'], 'worker_authority')
    raw = a['control'] is not None
    r = validated_body(p, step, init['body'], init['context'], raw_http=raw)
    require(len(encode(init['body'])) <= a['limits']['input_bytes'] and
            init['body']['max_output_tokens'] <= a['limits']['output_tokens'], 'worker_request_limit')
    if raw:
        require(digest(init['body']) == a['control']['body_sha256'], 'control_hash_mismatch')
    host = r.profile.provider.host
    require(time.monotonic() < init['deadline'], 'worker_deadline')
    write({'status': 'prepared', 'body_sha256': digest(init['body']), 'profile_sha256': r.sha256})
    go = read()
    require(go == {'kind': 'dispatch', 'body_sha256': digest(init['body'])}, 'worker_dispatch_gate')
    # Recheck expiry immediately before credential access, after controller fsync.
    validate_authorization(a, p, prices, a['mode'])
    seconds = min(a['limits']['request_seconds'], init['deadline']-time.monotonic())
    require(seconds > 0, 'worker_deadline')
    key = read_key('/credential/selected.env', assignment=r.profile.provider.credential_ref)
    if a['mode'] == 'simulate':
        from .inference_worker import fake_key
        require(key == fake_key(host), 'simulation_requires_fake_key')
    else:
        require(not key.startswith('SYNTHETIC'), 'synthetic_key_not_live')
    from .compatibility_transport import invoke
    transport = (transport_factory(r, step) if transport_factory else
                 fake_transport(r, step) if a['mode'] == 'simulate' else None)
    signal.setitimer(signal.ITIMER_REAL, 0)  # transfer lifetime timer to bounded request timer
    result = invoke(r, init['body'], key=key, limits={**a['limits'], 'request_seconds': seconds},
                    step=step, raw_http=raw, transport=transport)
    write({'status': 'result', 'result': result})


def main():
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 2)
    os.close(null)
    # Parent also enforces a deadline and kills/waits; this bounds orphan lifetime.
    signal.signal(signal.SIGALRM, lambda *_: os._exit(124))
    signal.alarm(60)
    try:
        serve(lambda: receive(0, FRAME, time.monotonic()+50),
              lambda value: send(1, value, FRAME, time.monotonic()+5))
    except Exception:
        send(1, {'status': 'blocked', 'reason': 'worker_gate_or_transport_failure'}, FRAME, time.monotonic()+2)
    finally:
        signal.alarm(0)


if __name__ == '__main__':
    main()
