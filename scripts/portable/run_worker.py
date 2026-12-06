"""Fresh one-run admission adapter around the original direct provider worker transport."""
import re
import time

from reliops.agent.accounting import workload_estimate
from reliops.agent.diagnostics import ProviderFailure, diagnostic
from reliops.agent.m2_doc_protocol import PROFILE, validate_request
from reliops.agent.protocol import CONTROL_FRAME
from reliops.gateway.wire import receive, send


def serve(read, write, infer):
    init = read()
    if (set(init) != {'profile', 'purpose', 'calls', 'expires_at', 'candidate'} or init['profile'] != PROFILE or
            not re.fullmatch('[a-f0-9]{40}', init['candidate']) or
            init['purpose'] not in ('readiness', 'episode') or type(init['calls']) is not int or
            not 1 <= init['calls'] <= (1 if init['purpose'] == 'readiness' else 32) or
            not time.time() < init['expires_at'] <= time.time() + 3600):
        raise ValueError('invalid fresh worker contract')
    write({'status': 'ready'})
    seen = set()
    for _ in range(init['calls']):
        try:
            message = read()
        except EOFError:
            return
        started = time.monotonic()
        compatibility = init['purpose'] == 'readiness'
        try:
            if (set(message) != {'kind', 'body', 'seconds', 'invocation', 'originating_caps', 'compatibility'} or
                    message['kind'] != 'generate' or message['compatibility'] is not compatibility or
                    not re.fullmatch(r'p6_[a-f0-9]{32}', message['invocation']) or message['invocation'] in seen or
                    type(message['seconds']) not in (int,float) or not 0 < message['seconds'] <= 45):
                raise ValueError('worker request differs')
            validate_request(message['body'], True, b'', compatibility=compatibility)
            workload_estimate(message['body'], message['originating_caps'], direct=True, compatibility=compatibility,
                              m2_treatment=(True, b''), m2_profile=PROFILE, m2_estimate_ceiling=65536)
            seen.add(message['invocation'])
            seconds = min(message['seconds'] - (time.monotonic()-started), init['expires_at'] - time.time())
            if seconds <= 0:
                raise TimeoutError('worker deadline')
            result = infer(message['body'], seconds, invocation=message['invocation'], compatibility=compatibility,
                           m2_treatment=(True, b''), m2_profile=PROFILE)
            write({'status': 'ok', 'result': result})
        except Exception as exc:
            detail = exc.detail if isinstance(exc, ProviderFailure) else diagnostic(exc, dispatch='unknown', elapsed=time.monotonic()-started)
            write({'status': 'error', 'diagnostic': dict(detail, candidate=init['candidate'], profile=PROFILE)})
            return


if __name__ == '__main__':
    from functools import partial
    from reliops.agent.credentials import read_key
    from reliops.agent.direct_provider import invoke
    serve(lambda: receive(0, CONTROL_FRAME, time.monotonic()+610),
          lambda value: send(1, value, CONTROL_FRAME, time.monotonic()+5),
          partial(invoke, read_key('/credential/openai.env', assignment='OPENAI_API_KEY')))
