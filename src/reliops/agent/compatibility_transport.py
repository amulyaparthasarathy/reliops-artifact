"""One diagnostic request through the pinned native SDK or authorized HTTP control.

Reuses the development HTTP boundary and accepted LiteLLM initialization. Only
trusted Python tests inject transports; no URL/proxy/TLS override crosses the CLI.
"""
import base64
import contextlib
import io
import json
import math
import re
import signal
import time
import httpx
from reliops.gateway.contract import decode, digest, encode
from .diagnostics import diagnostic, identity, projection, response_fields
from .inference_transport import NativeHTTP
from .compatibility_contract import require, utc


def accounting_projection(value, key):
    safe = projection(value, key)
    # Invalid categories must stay invalid, rather than becoming missing and
    # eligible for a conservative missing-cache settlement.
    original = value.get('usage') if isinstance(value, dict) else None
    if original is not None and not isinstance(original, dict):
        safe['usage'] = {'invalid_fields': True}
    if isinstance(original, dict):
        u = safe.setdefault('usage', {})
        if original.get('is_byok') is not None and type(original['is_byok']) is not bool:
            u['invalid_fields'] = True
        for field in ('input_tokens', 'output_tokens', 'total_tokens', 'cost'):
            if original.get(field) is not None and field not in u:
                u['invalid_fields'] = True
        for group, names in (('input_tokens_details', ('cached_tokens', 'cache_write_tokens', 'cache_read_tokens')),
                              ('output_tokens_details', ('reasoning_tokens',)),
                              ('cost_details', ('upstream_inference_cost', 'upstream_inference_input_cost', 'upstream_inference_output_cost'))):
            source = original.get(group)
            if source is not None and not isinstance(source, dict):
                u['invalid_fields'] = True
            elif isinstance(source, dict):
                if set(source)-set(names):
                    u['unreviewed_categories'] = True
                for name in names:
                    if source.get(name) is not None and name not in u.get(group, {}):
                        u['invalid_fields'] = True
        if set(original)-{'input_tokens', 'output_tokens', 'total_tokens', 'cost', 'input_tokens_details', 'output_tokens_details', 'cost_details', 'is_byok'}:
            u['unreviewed_categories'] = True
    return safe


# Pinned OpenAI SDK 2.54.0 Response fields plus the existing router identity
# fields. Unknown top-level payloads (including account catalogs) never become
# private native artifacts merely because HTTP returned 200.
NATIVE_FIELDS = frozenset("""id created_at error incomplete_details instructions metadata model object output
parallel_tool_calls temperature tool_choice tools top_p background completed_at conversation max_output_tokens
max_tool_calls moderation previous_response_id prompt prompt_cache_key prompt_cache_options prompt_cache_retention
reasoning safety_identifier service_tier status text top_logprobs truncation usage user provider upstream_id provider_name
store frequency_penalty presence_penalty output_text""".split())

DIAGNOSTICS_VERSION = 'compatibility-diagnostics-v2'
SECURITY_CODES = frozenset(('selected_key_reflection', 'prohibited_private_text',
                            'diagnostic_secret_rejected', 'secret_or_private_reflection'))


def safe_native(value, raw, key):
    """Bounded rejection with static codes only; never echo unknown field names.

    Public OpenRouter Responses schema adds nullable numeric penalties, a string
    output_text and Boolean store to the pinned SDK fields. Store=true violates
    this diagnostic's store=false request even though it is schema-valid.
    Sensitivity checks precede schema/error checks, including on error responses.
    """
    def reject(category, reason):
        return {'accepted': False, 'category': category, 'reason': reason}
    text = encode(value).decode()
    if key and (key in text or key.encode() in raw):
        return reject('selected_key_reflection', 'selected_key')
    if re.search(r'authorization|bearer\s|/private/|/home/|/state/|/credential/|sk-proj-', text, re.I):
        return reject('prohibited_private_text', 'private_text')
    if not isinstance(value, dict):
        return reject('malformed_response', 'object_required')
    if value.get('store') is True:
        return reject('forbidden_metadata_identity', 'store_enabled')
    if value.get('error') is not None:
        return reject('native_api_error', 'native_error')
    if set(value)-NATIVE_FIELDS:
        return reject('schema_mismatch', 'unknown_top_level_fields')
    if not identity(value.get('id'), key):
        return reject('forbidden_metadata_identity', 'response_identity')
    if value.get('metadata') not in (None, {}) or any(value.get(k) is not None for k in
            ('user', 'safety_identifier', 'prompt', 'conversation', 'previous_response_id', 'prompt_cache_key')):
        return reject('forbidden_metadata_identity', 'unrequested_metadata')
    if 'store' in value:
        if type(value['store']) is not bool:
            return reject('schema_mismatch', 'store_type')
        if value['store']:
            return reject('forbidden_metadata_identity', 'store_enabled')
    for field in ('frequency_penalty', 'presence_penalty'):
        n = value.get(field)
        if n is not None and (type(n) not in (int, float) or not math.isfinite(n)):
            return reject('schema_mismatch', field+'_type')
    if 'output_text' in value and not isinstance(value['output_text'], str):
        return reject('schema_mismatch', 'output_text_type')
    if (value.get('object') != 'response' or not isinstance(value.get('model'), str)
            or not isinstance(value.get('output'), list)
            or any(not isinstance(item, dict) for item in value['output'])):
        return reject('malformed_response', 'response_shape')
    return {'accepted': True, 'category': None, 'reason': None}


class DiagnosticHTTP(NativeHTTP):
    def __init__(self, resolved, key, body, transport, limits, step):
        super().__init__(resolved, key, body, transport)
        self.limits, self.step = limits, step
        self.wire = None
        self.state = {'requested_model': resolved.profile.model.wire_id,
                      'requested_upstream': resolved.profile.provider.upstream,
                      'returned_model': None, 'returned_upstream': None,
                      'observed_http_status': None, 'sdk_status': None,
                      'captured_request_sha256': None, 'accounting_response': {}}

    def send(self, body):
        require(not self.calls and body == self.expected, 'provider_wire_contract')
        p = self.resolved.profile
        payload = encode(body)
        require(len(payload) <= self.limits['input_bytes'], 'request_limit')
        self.calls += 1
        self.category = 'transport_error'
        self.stage, self.dispatch = 'transport', 'send_started'
        self.state['send_started_at'] = utc()
        self.state['captured_request_sha256'] = digest(payload)
        self.state['capture_scope'] = 'HTTPX transport input, not proof of remote receipt'
        headers = {'Authorization': 'Bearer '+self.key, 'Content-Type': 'application/json'}
        with self.client.stream('POST', p.provider.endpoint, content=payload, headers=headers,
                                timeout=self.limits['request_seconds'], follow_redirects=False) as response:
            self.dispatch = 'response_received'
            self.state['observed_http_status'] = response.status_code
            self.state['request_id'] = identity(response.headers.get('x-request-id') or response.headers.get('request-id'), self.key, request_id=True)
            raw = bytearray()
            for chunk in response.iter_bytes(chunk_size=4096):
                raw.extend(chunk)
                if len(raw) > self.limits['output_bytes']:
                    self.category = 'selected_key_reflection' if self.key.encode() in raw else 'response_limit'
                    raise ValueError('provider_response_limit')
            self.stage, self.category = 'response_decoding', 'malformed_response'
            try:
                value = decode(raw)  # duplicate keys, invalid constants/frames fail
            except (ValueError, UnicodeError):
                if self.key.encode() in raw:
                    self.category = 'selected_key_reflection'
                raise ValueError('invalid_response') from None
            exact = json.loads(raw, parse_float=str)
            if not isinstance(value, dict):
                review = safe_native(value, bytes(raw), self.key)
                self.state['artifact_validation'] = review
                self.category = review['category']
            require(isinstance(value, dict), 'invalid_response')
            self.state.update(response_fields(exact, self.key))
            self.state['accounting_response'] = accounting_projection(exact, self.key)
            returned = value.get('model')
            if returned in p.model.accepted_returned_ids:
                self.state['returned_model'] = returned
                self.state['accounting_response']['model'] = returned
            elif isinstance(returned, str):
                self.state['returned_model_class'] = 'unrecognized'  # never echo arbitrary IDs
            if value.get('provider') == 'OpenAI':
                self.state['returned_upstream'] = 'OpenAI'
            if value.get('status') in ('completed', 'incomplete', 'failed', 'cancelled', 'queued', 'in_progress'):
                self.state['native_status'] = value['status']
            review = safe_native(value, bytes(raw), self.key)
            self.state['artifact_validation'] = review
            if review['category'] in SECURITY_CODES:
                self.category = review['category']
                raise ValueError('provider_secret_reflection')
            self.category = 'redirect' if 300 <= response.status_code < 400 else 'http_error'
            if not 200 <= response.status_code < 300:
                raise ValueError('provider_http_failure')
            self.category = 'native_api_error'
            if value.get('status') not in ('completed', 'incomplete', 'failed', 'cancelled', 'queued', 'in_progress') and not value.get('error'):
                self.category = 'malformed_response'
                raise ValueError('invalid_response')
            if value.get('error') or value.get('status') not in ('completed', 'incomplete'):
                raise ValueError('provider_native_error')
            self.category = review['category']
            require(review['accepted'], 'native_artifact_rejected')
            # Full native response retained before SDK normalization. Preserve exact
            # raw JSON separately; use exact decimal strings only for accounting.
            self.raw = value
            self.wire = base64.b64encode(raw).decode('ascii')
            self.category = 'sdk_error'
            return httpx.Response(response.status_code, content=bytes(raw), request=httpx.Request('POST', p.provider.endpoint))


def invoke(resolved, body, *, key, limits, step, raw_http=False, transport=None):
    """Called only after worker authorization/intent handshake. No automatic retry."""
    guard = DiagnosticHTTP(resolved, key, body, transport or httpx.HTTPTransport(retries=0), limits, step)
    started = time.monotonic()
    previous = signal.getsignal(signal.SIGALRM)
    require(not signal.getitimer(signal.ITIMER_REAL)[0], 'provider_timer_already_active')
    def expired(*_):
        raise TimeoutError('provider_total_timeout')
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, limits['request_seconds'])
    failure = None
    try:
        if raw_http:
            guard.send(body)
        else:
            guard.category = 'sdk_error'
            from .provider import litellm, HTTPHandler
            p = resolved.profile
            class Handler(HTTPHandler):
                def get(self, *args, **kwargs):
                    raise ValueError('inference_adapter_get_forbidden')

                def post(self, url, data=None, json=None, params=None, headers=None, stream=False,
                         timeout=None, files=None, content=None, logging_obj=None):
                    require(url == p.provider.endpoint and not params and not stream and not files and
                            (headers or {}).get('Authorization') == 'Bearer '+key, 'provider_wire_contract')
                    value = json if json is not None else decode(content if content is not None else data)
                    return guard.send(value)
            handler = Handler(client=guard.client, timeout=limits['request_seconds'], follow_redirects=False)
            kwargs = {k: v for k, v in body.items() if k not in ('model', 'provider')}
            if 'provider' in body:
                kwargs['extra_body'] = {'provider': body['provider']}
            # SDK logging never becomes controller output (including success paths).
            with open('/dev/null', 'w') as null, contextlib.redirect_stdout(null), contextlib.redirect_stderr(null):
                litellm.responses(model=p.model.sdk_route, api_base=p.provider.endpoint.rsplit('/', 1)[0], api_key=key,
                                  **kwargs, timeout=limits['request_seconds'], num_retries=0, max_retries=0, client=handler)
        require(guard.calls == 1 and guard.raw is not None, 'native_dispatch_not_established')
    except Exception as exc:
        category = guard.category
        cause = exc
        for _ in range(4):
            if isinstance(cause, (TimeoutError, httpx.TimeoutException)):
                category = 'timeout'
            cause = (cause.__cause__ or cause.__context__) if cause is not None else None
        failure = diagnostic(exc, stage=guard.stage, dispatch=guard.dispatch, elapsed=time.monotonic()-started,
                             state={k: v for k, v in guard.state.items() if not (k == 'sdk_status' and v is None)}, key=key, category=category)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        guard.client.close()
    result = {**guard.state, 'diagnostics_version': DIAGNOSTICS_VERSION,
              'dispatch': guard.dispatch, 'attempted_dispatches': guard.calls,
              'latency_seconds': round(time.monotonic()-started, 6), 'diagnostic': failure,
              'response': guard.raw, 'wire_response_b64': guard.wire,
              'finished_at': utc(), 'sdk_completed': failure is None and not raw_http, 'client': 'httpx' if raw_http else 'litellm'}
    if failure:
        result['sdk_status'] = failure.get('sdk_status')
    require(key not in encode(result).decode(), 'diagnostic_reflection')
    return result
