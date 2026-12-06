"""Isolated fixed-route worker. Only this role reads the designated credential."""
import os
import time
from reliops.gateway.contract import INPUT_LIMIT, digest, encode
from reliops.gateway.wire import receive, send
from .protocol import CONTROL_FRAME, MODEL_FRAME
from .accounting import workload_estimate, Blocked
from .authorization import validate
from .credentials import read_key
from .pricing import verify
from .diagnostics import ProviderFailure, diagnostic, LIMIT


def serve(receive_message, send_message, *, credential='/credential/course.env', inference=None, metadata=None, catalog_factory=None,
          direct_credential='/credential/openai.env', direct_inference=None):
    # Dependency injection is only a trusted Python test interface, not a wire flag.
    init = receive_message()
    if set(init) != {'kind', 'authorization', 'inventory'} or init['kind'] not in ('initialize', 'initialize_catalog', 'initialize_direct', 'initialize_direct_preflight','initialize_shared_a','initialize_shared_a_preflight'):
        raise Blocked('owner_credential_readiness_required')
    shared = init['kind'] in ('initialize_shared_a','initialize_shared_a_preflight')
    production_shared = shared and direct_inference is None
    if shared:
        from .shared_a_policy import authorization as validate_shared
        authorization = validate_shared(init['authorization'], live=direct_inference is None)
    else:
        authorization = validate(init['authorization'])
    is_direct=shared or init['kind'] in ('initialize_direct','initialize_direct_preflight')
    if shared != (authorization['profile']=='p6-openai-a-p5-v1'):
        raise Blocked('shared_worker_profile_mismatch')
    if is_direct != (authorization['profile'] in ('p6-openai-a-v3','p6-openai-a-p5-v1')):
        raise Blocked('provider_credential_route_mismatch')
    if is_direct:
        from .direct_pricing import verify as verify_direct
        if shared:
            from .shared_a_policy import price
            verified = price(init['inventory'],live=direct_inference is None)
        else:
            verified = verify_direct(init['inventory'])
        if authorization['price_sha256']!=digest(verified):
            raise Blocked('readiness_price_changed')
        key=read_key(direct_credential,assignment='OPENAI_API_KEY')
        if direct_inference is None:
            from .direct_provider import invoke
            direct_inference=invoke
        send_message({'status':'initialized','profile':authorization['profile']})
        while True:
            try:message=receive_message()
            except EOFError:return
            started=time.monotonic()
            try:
                if (set(message)!={'kind','body','seconds','originating_caps','invocation','compatibility'} or
                    message['kind']!='generate' or type(message['compatibility']) is not bool or
                    (message['compatibility'] and init['kind'] not in ('initialize_direct_preflight','initialize_shared_a_preflight'))):
                    raise Blocked('direct_worker_operation_forbidden')
                workload_estimate(message['body'],message['originating_caps'],direct=True,compatibility=message['compatibility'])
                if production_shared:
                    from .shared_a_policy import dispatch_seconds
                    dispatch_seconds(authorization,verified,
                        'preflight' if init['kind']=='initialize_shared_a_preflight' else 'episode',message['seconds'])
                result=direct_inference(key,message['body'],message['seconds'],invocation=message['invocation'],compatibility=message['compatibility'])
                send_message({'status':'ok','result':result})
            except Exception as exc:
                detail=exc.detail if isinstance(exc,ProviderFailure) else diagnostic(exc,key=key,elapsed=time.monotonic()-started)
                send_message({'status':'error','diagnostic':dict(detail,candidate=authorization['candidate'],profile=authorization['profile'])})
                return
            if init['kind'] in ('initialize_direct_preflight','initialize_shared_a_preflight'):return
    price = verify(init['inventory'])
    if authorization['price_sha256'] != digest(price):
        raise Blocked('readiness_price_changed')
    key = read_key(credential)
    if init['kind'] == 'initialize_catalog':
        from .catalog import CatalogReader
        reader = (catalog_factory or CatalogReader)(key)
        send_message({'status': 'initialized', 'profile': authorization['profile'], 'mode': 'catalog_only'})
        if receive_message() != {'kind': 'catalog'}:
            raise Blocked('catalog_only_operation_required')
        send_message({'status': 'ok', 'result': reader.fetch()})
        return  # no inference/key/generation operations in this worker session
    if inference is None:
        from .provider import invoke
        inference = invoke
    if metadata is None:
        from .provider import metadata_read
        metadata = metadata_read
    send_message({'status': 'initialized', 'profile': authorization['profile']})
    while True:
        try:
            message = receive_message()
        except EOFError:
            return
        try:
            started = time.monotonic()
            if message.get('kind') == 'generate' and set(message) == {'kind', 'body', 'seconds', 'originating_caps'}:
                workload_estimate(message['body'], message['originating_caps'])
                result = inference(key, message['body'], message['seconds'])
            elif message.get('kind') == 'metadata' and set(message) == {'kind', 'operation', 'generation_id'}:
                result = metadata(key, message['operation'], message['generation_id'])
            else:
                raise Blocked('worker_operation_unavailable')
            send_message({'status': 'ok', 'result': result})
        except Exception as exc:
            # No secret-bearing exception text, headers, or arbitrary bodies.
            detail = exc.detail if isinstance(exc, ProviderFailure) else diagnostic(exc,
                stage='local_setup', elapsed=time.monotonic()-started, key=key)
            detail = dict(detail, candidate=authorization['candidate'], profile=authorization['profile'])
            envelope = {'status': 'error', 'diagnostic': detail}
            if len(encode(envelope)) > LIMIT:
                envelope = {'status': 'error', 'diagnostic': diagnostic(category='diagnostic_limit')}
            send_message(envelope)


def main():
    fd = os.open(os.devnull, os.O_WRONLY)
    os.dup2(fd, 2)
    os.close(fd)
    try:
        serve(lambda: receive(0, CONTROL_FRAME, time.monotonic()+60),
              lambda value: send(1, value, CONTROL_FRAME, time.monotonic()+5))
    except Exception as exc:
        send(1, {'status': 'blocked', 'diagnostic': diagnostic(exc)}, INPUT_LIMIT, time.monotonic()+5)


if __name__ == '__main__':
    main()
