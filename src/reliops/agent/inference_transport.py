"""Offline-only transport seam. No default transport, keys, SDK discovery or live CLI.

An injected Python transport is trusted test code, never operator/model wire input.
A future paid runner must add its own isolated, budgeted authorization boundary.
"""
import signal
import json
import time
import httpx
from reliops.gateway.contract import decode, encode
from .diagnostics import ProviderFailure, diagnostic, identity, response_fields
from .inference_adapters import adapter, normalize


class NativeHTTP:
    def __init__(self, resolved, key, expected, transport):
        self.resolved, self.key, self.expected = resolved, key, expected
        self.calls = 0
        self.raw = None
        self.state = {}
        self.category = 'transport_error'
        self.stage, self.dispatch = 'request_transformation', 'not_started'
        self.client = httpx.Client(transport=transport, trust_env=False, follow_redirects=False,
                                   timeout=resolved.profile.limits.timeout_seconds)

    def send(self, body):
        p = self.resolved.profile
        if self.calls or body != self.expected:
            raise ValueError('provider_wire_contract')
        headers = {'Content-Type': 'application/json'}
        if p.provider.auth == 'bearer':
            headers['Authorization'] = 'Bearer ' + self.key
        else:
            headers.update({'x-api-key': self.key, 'anthropic-version': '2023-06-01'})
        self.calls += 1
        self.stage, self.dispatch = 'transport', 'send_started'
        with self.client.stream('POST', p.provider.endpoint, content=encode(body), headers=headers,
                                follow_redirects=False) as response:
            self.dispatch = 'response_received'
            self.state['observed_http_status'] = response.status_code
            rid = identity(response.headers.get('x-request-id') or response.headers.get('request-id'), self.key, request_id=True)
            if rid:
                self.state['request_id'] = rid
            self.stage = 'response_decoding'
            raw = bytearray()
            for part in response.iter_bytes(chunk_size=4096):
                raw.extend(part)
                if len(raw) > p.limits.output_bytes:
                    self.category = 'response_limit'
                    raise ValueError('provider_response_limit')
            self.category = 'redirect' if 300 <= response.status_code < 400 else 'http_error'
            try:
                value = decode(raw)
            except (ValueError, UnicodeError):
                if 200 <= response.status_code < 300:
                    self.category = 'malformed_response'
                raise ValueError('invalid_json') from None
            exact = json.loads(raw, parse_float=str)
            self.state.update(response_fields(exact, self.key))
            if isinstance(value, dict) and value.get('stop_reason') in ('end_turn', 'tool_use', 'max_tokens', 'stop_sequence', 'refusal', 'pause_turn'):
                self.state['native_stop_reason'] = value['stop_reason']
            if not 200 <= response.status_code < 300:
                raise ValueError('provider_http_failure')
            self.category = 'native_error'
            if not isinstance(value, dict):
                self.category = 'malformed_response'
                raise ValueError('invalid_response')
            if value.get('error') or value.get('type') == 'error':
                raise ValueError('provider_native_error')
            if self.key.encode() in raw or self.key.encode() in encode(value):
                self.category = 'secret_reflection'
                raise ValueError('provider_secret_reflection')
            if isinstance(exact.get('usage'), dict) and isinstance(value.get('usage'), dict):
                for name in ('cost', 'cost_details'):
                    if name in exact['usage']:
                        value['usage'][name] = exact['usage'][name]
            self.raw = value
            return httpx.Response(response.status_code, content=bytes(raw), request=httpx.Request('POST', p.provider.endpoint))


def invoke_offline(resolved, body, *, key, transport):
    """Test seam only. A missing explicit transport fails before any SDK import."""
    resolved.require_offline()
    from .inference_worker import fake_key
    p = resolved.profile
    if not isinstance(transport, httpx.MockTransport) or key != fake_key(p.provider.host):
        raise ValueError('explicit_test_transport_and_fake_key_required')
    history = body.get('input' if p.protocol == 'responses' else 'messages') if isinstance(body, dict) else None
    if not isinstance(history, list) or body != adapter(resolved).request(history):
        raise ValueError('provider_wire_contract')
    if len(encode(body)) > p.limits.input_bytes:
        raise ValueError('model_input_frame_limit')
    guard = NativeHTTP(resolved, key, body, transport)
    started = time.monotonic()
    previous = signal.getsignal(signal.SIGALRM)
    if signal.getitimer(signal.ITIMER_REAL)[0]:
        guard.client.close()
        raise ValueError('provider_timer_already_active')
    def expired(*_):
        raise TimeoutError('provider_total_timeout')
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, p.limits.timeout_seconds)
    try:
        if p.protocol == 'messages':
            guard.send(body)
        else:
            # Existing module sets production/offline flags BEFORE SDK import.
            from .provider import litellm, HTTPHandler
            class Handler(HTTPHandler):
                def get(self, *args, **kwargs):
                    raise ValueError('inference_adapter_get_forbidden')
                def post(self, url, data=None, json=None, params=None, headers=None, stream=False,
                         timeout=None, files=None, content=None, logging_obj=None):
                    if (url != p.provider.endpoint or params or stream or files or
                            (headers or {}).get('Authorization') != 'Bearer ' + key):
                        raise ValueError('provider_wire_contract')
                    value = json if json is not None else decode(content if content is not None else data)
                    return guard.send(value)
            handler = Handler(client=guard.client, timeout=p.limits.timeout_seconds, follow_redirects=False)
            kwargs = {k: v for k, v in body.items() if k not in ('model', 'provider')}
            if 'provider' in body:
                kwargs['extra_body'] = {'provider': body['provider']}
            litellm.responses(model=p.model.sdk_route, api_base=p.provider.endpoint.rsplit('/', 1)[0], api_key=key,
                              **kwargs, timeout=p.limits.timeout_seconds, num_retries=0, max_retries=0, client=handler)
        if guard.calls != 1 or guard.raw is None:
            raise ValueError('native_dispatch_not_established')
        guard.stage = 'output_validation'
        guard.category = 'malformed_response'
        # Classify before normalization, retaining native status independently.
        native = guard.raw.get('status') or guard.raw.get('stop_reason')
        if native in ('incomplete', 'max_tokens'):
            guard.category = 'incomplete'
        elif native in ('failed', 'cancelled'):
            guard.category = 'native_error'
        elif guard.raw.get('model') not in p.model.accepted_returned_ids:
            guard.category = 'identity_mismatch'
        result = normalize(resolved, guard.raw)
        return {'response': guard.raw, 'normalized': result, 'profile_sha256': resolved.sha256,
                'native_dispatches': guard.calls, 'latency_seconds': time.monotonic()-started}
    except Exception as exc:
        category = 'timeout' if isinstance(exc, (TimeoutError, httpx.TimeoutException)) else guard.category
        # SDK may wrap a timeout; observed state remains distinct from SDK status.
        cause = exc
        for _ in range(4):
            if isinstance(cause, (TimeoutError, httpx.TimeoutException)):
                category = 'timeout'
            cause = cause.__cause__ or cause.__context__ if cause is not None else None
        raise ProviderFailure(diagnostic(exc, stage=guard.stage, dispatch=guard.dispatch,
            elapsed=time.monotonic()-started, state=guard.state, key=key, category=category)) from None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        guard.client.close()
