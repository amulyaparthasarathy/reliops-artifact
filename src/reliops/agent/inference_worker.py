"""Network-disabled synthetic worker. Cannot dispatch real inference or read keys.

The launcher creates a single fake credential. It never accepts a credential path
from the CLI. This worker does not implement a future live credential readiness gate.
"""
import os
import time
from pathlib import Path
from reliops.gateway.contract import decode, encode
from reliops.gateway.wire import receive, send
from .protocol import CONTROL_FRAME
from .inference_profiles import Profile, Resolved


def fake_key(host):
    return 'SYNTHETIC_TEST_ONLY_' + host + '_credential_canary'


def fake_response(resolved, turn):
    p = resolved.profile
    if p.protocol == 'messages':
        blocks = [{'type': 'thinking', 'thinking': 'synthetic opaque block', 'signature': ''}]
        blocks += ([{'type': 'tool_use', 'id': 'call_synthetic', 'name': 'inspect_service', 'input': {'target': 'svc'}}]
                   if turn == 0 else [{'type': 'text', 'text': 'Finished.'}])
        return {'id': 'msg_synthetic', 'type': 'message', 'role': 'assistant', 'model': p.model.wire_id,
                'content': blocks, 'stop_reason': 'tool_use' if turn == 0 else 'end_turn',
                'usage': {'input_tokens': 50, 'output_tokens': 10, 'cache_creation_input_tokens': None, 'cache_read_input_tokens': None}}
    output = [{'type': 'reasoning', 'id': 'rs_synthetic', 'summary': [], 'encrypted_content': 'opaque-synthetic-state'}]
    output += ([{'type': 'function_call', 'id': 'fc_synthetic', 'call_id': 'call_synthetic', 'name': 'inspect_service',
                 'arguments': '{"target": "svc"}', 'status': 'completed'}] if turn == 0 else
               [{'type': 'message', 'id': 'msg_synthetic', 'role': 'assistant', 'status': 'completed',
                 'content': [{'type': 'output_text', 'text': 'Finished.', 'annotations': []}]}])
    return {'id': 'resp_synthetic', 'object': 'response', 'created_at': 1, 'status': 'completed',
            'model': p.model.wire_id, 'service_tier': 'default', 'provider': 'OpenAI', 'output': output,
            'usage': {'input_tokens': 50, 'output_tokens': 10, 'total_tokens': 60}}


def serve(read, write):
    import httpx
    from .inference_transport import invoke_offline
    init = read()
    if set(init) != {'kind', 'profile', 'sha256'} or init['kind'] != 'synthetic_initialize':
        raise ValueError('offline_only')
    profile = Profile.model_validate(init['profile'])
    resolved = Resolved(encode(profile.model_dump()))
    resolved.require_offline()
    if init['sha256'] != resolved.sha256:
        raise ValueError('profile_hash_mismatch')
    # Only generated fake bytes are accepted. No dotenv, shell or env discovery.
    key = fake_key(profile.provider.host)
    if Path('/credential/selected.env').read_bytes() != (profile.provider.credential_ref + '=' + key + '\n').encode():
        raise ValueError('synthetic_credential_required')
    write({'status': 'initialized', 'profile_sha256': resolved.sha256})
    for turn in range(2):
        message = read()
        if set(message) != {'kind', 'body', 'profile_sha256'} or message['kind'] != 'synthetic_generate' or message['profile_sha256'] != resolved.sha256:
            raise ValueError('worker_operation_forbidden')
        def fake(request):
            p = profile.provider
            expected = {'host': __import__('urllib.parse', fromlist=['urlsplit']).urlsplit(p.endpoint).netloc,
                        'content-type': 'application/json', 'content-length': str(len(request.content))}
            expected.update({'authorization': 'Bearer '+key} if p.auth == 'bearer' else
                            {'x-api-key': key, 'anthropic-version': '2023-06-01'})
            # HTTPX adds benign defaults, but no other provider credential.
            if str(request.url) != p.endpoint or request.method != 'POST':
                raise ValueError('synthetic_destination_mismatch')
            if any(request.headers.get(k) != v for k, v in expected.items()):
                raise ValueError('synthetic_auth_mismatch')
            if any(k in os.environ for k in ('OPENAI_API_KEY','OPENROUTER_API_KEY','TINKER_API_KEY','AWS_PROFILE','GEMINI_API_KEY')):
                raise ValueError('inherited_credential')
            return httpx.Response(200, json=fake_response(resolved, turn))
        result = invoke_offline(resolved, message['body'], key=key, transport=httpx.MockTransport(fake))
        write({'status': 'ok', 'result': result})


def main():
    # No SDK stderr or exception text crosses this boundary.
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 2)
    os.close(null)
    read = lambda: receive(0, CONTROL_FRAME, time.monotonic()+60)
    write = lambda value: send(1, value, CONTROL_FRAME, time.monotonic()+5)
    try:
        serve(read, write)
    except Exception:
        write({'status': 'blocked', 'reason': 'synthetic_worker_failed'})


if __name__ == '__main__':
    main()
