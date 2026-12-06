"""Bounded trusted diagnostics. No free text, traceback, headers or model content.

Provider data is projected BEFORE crossing the worker boundary. Diagnostics never
enter the actor conversation or gateway observation journal.
"""
import re
from decimal import Decimal, InvalidOperation
from reliops.gateway.contract import encode

LIMIT = 8192
ERROR_TYPES = frozenset('context_length_exceeded max_tokens_exceeded token_limit_exceeded string_too_long authentication permission_denied payment_required rate_limit_exceeded provider_overloaded provider_unavailable invalid_request invalid_prompt not_found precondition_failed payload_too_large unprocessable content_policy_violation refusal server timeout unmapped'.split())
CODES = ERROR_TYPES | {'server_error', 'invalid_api_key', 'insufficient_quota', 'invalid_value', 'unsupported_parameter', 'image_content_policy_violation'}
PARAMETERS = frozenset('model input tools tools.parameters tools.strict reasoning reasoning.effort include max_output_tokens service_tier store stream truncation parallel_tool_calls provider provider.only provider.order provider.require_parameters provider.max_price'.split())
LOCAL_CODES = frozenset('provider_configuration provider_wire_contract provider_response_limit provider_secret_reflection provider_http_failure provider_native_error provider_request_not_frozen provider_timer_already_active provider_total_timeout native_dispatch_not_established workload_estimate_exceeded model_input_frame_limit reasoning_origin_missing request_not_frozen direct_identity_or_usage_incomplete direct_request_not_frozen direct_readiness_required'.split())
CLASSES = frozenset('ValueError TypeError KeyError RuntimeError ImportError ModuleNotFoundError AttributeError TimeoutError EOFError BrokenPipeError OSError JSONDecodeError ValidationError ConnectError ConnectTimeout ReadTimeout WriteTimeout PoolTimeout RemoteProtocolError LocalProtocolError SSLError SSLCertVerificationError APIConnectionError APITimeoutError APIError BadRequestError AuthenticationError PermissionDeniedError RateLimitError InternalServerError ServiceUnavailableError UnsupportedParamsError APIResponseValidationError Blocked'.split())
MODULES = frozenset({'builtins', 'json.decoder', 'ssl', 'httpx', 'httpx._exceptions', 'httpcore', 'httpcore._exceptions', 'litellm.exceptions', 'openai', 'openai._exceptions', 'pydantic_core._pydantic_core', 'reliops.agent.accounting'})


def identity(value, key='', *, request_id=False):
    if not isinstance(value, str) or not value or len(value) > 160:
        return None
    pattern = r'(?:gen-|resp_|req_|request-)[A-Za-z0-9_-]+' if not request_id else r'(?:(?:gen-|resp_|req_|request-)[A-Za-z0-9_-]+|[0-9a-fA-F-]{16,64})'
    if (not re.fullmatch(pattern, value) or (key and key in value) or
            re.search(r'secret|canary|bearer|authorization|token|private', value, re.I)):
        return None
    return value


def money(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    text = str(value)
    if len(text) > 40 or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?', text):
        return None
    try:
        amount = Decimal(text)
        return text if amount.is_finite() and amount >= 0 else None
    except InvalidOperation:
        return None


def projection(value, key=''):
    """Only genuine returned identities and numeric usage; no replacement IDs."""
    result = {}
    if not isinstance(value, dict):
        return result
    for field in ('id', 'upstream_id'):
        safe = identity(value.get(field), key)
        if safe:
            result[field] = safe
    for field, allowed in (('status', {'completed', 'failed', 'incomplete', 'cancelled', 'in_progress', 'queued'}),
                           ('model', {'openai/gpt-6-luna'}), ('service_tier', {'default', 'flex', 'priority'}),
                           ('provider', {'OpenAI'})):
        if isinstance(value.get(field), str) and value[field] in allowed:
            result[field] = value[field]
    usage = value.get('usage')
    if isinstance(usage, dict):
        safe = {}
        for field in ('input_tokens', 'output_tokens', 'total_tokens'):
            n = usage.get(field)
            if type(n) is int and 0 <= n <= 10**12:
                safe[field] = n
        for field, names in (('input_tokens_details', ('cached_tokens', 'cache_write_tokens', 'cache_read_tokens')),
                             ('output_tokens_details', ('reasoning_tokens',))):
            details = usage.get(field)
            if isinstance(details, dict):
                safe[field] = {k: details[k] for k in names if type(details.get(k)) is int and 0 <= details[k] <= 10**12}
        if money(usage.get('cost')) is not None:
            safe['cost'] = money(usage['cost'])
        details = usage.get('cost_details')
        if isinstance(details, dict):
            safe['cost_details'] = {k: money(details[k]) for k in ('upstream_inference_cost', 'upstream_inference_input_cost', 'upstream_inference_output_cost') if money(details.get(k)) is not None}
        result['usage'] = safe
    return result


def response_fields(value, key=''):
    result = {'accounting_response': projection(value, key)}
    if not isinstance(value, dict):
        return result
    error = value.get('error') if isinstance(value.get('error'), dict) else {}
    for field, source, name, allowed in (('error_type', value, 'error_type', ERROR_TYPES),
                                       ('error_code', error, 'code', CODES),
                                       ('error_parameter', error, 'param', PARAMETERS)):
        v = source.get(name)
        if isinstance(v, str) and v in allowed and (not key or key not in v):
            result[field] = v
    if type(error.get('code')) is int and 100 <= error['code'] <= 599:
        result['error_code'] = error['code']
    metadata = error.get('metadata') if isinstance(error.get('metadata'), dict) else {}
    if isinstance(metadata.get('limit_source'), str) and metadata['limit_source'] in {'openrouter_guardrail_budget', 'openrouter_workspace_budget', 'openrouter_key_limit', 'openrouter_in_flight_budget'}:
        result['limit_source'] = metadata['limit_source']
    # Exact reviewed phrases classify restrictions without echoing the message.
    message = error.get('message')
    if isinstance(message, str) and len(message) <= 4096:
        if re.search(r'no endpoints found.*data policy', message, re.I):
            result['restriction'] = 'account_data_policy_restriction'
    return result


def diagnostic(exc=None, *, stage='local_setup', dispatch='not_started', elapsed=0,
               state=None, key='', category=None):
    state = state or {}
    result = {'version': 'p6-provider-diagnostic-v1', 'stage': stage, 'dispatch': dispatch,
              'elapsed_seconds': round(max(0, min(float(elapsed), 660)), 6),
              'retry_count': 0, 'redacted': True, 'truncated': False,
              'message': category or 'provider_failure', 'exception_chain': []}
    # State is built by trusted instrumentation, never copied from a response.
    result.update(state)
    seen = set()
    current = exc
    while current is not None and id(current) not in seen and len(result['exception_chain']) < 4:
        seen.add(id(current)); cls = type(current)
        result['exception_chain'].append({'module': cls.__module__ if cls.__module__ in MODULES else 'unreviewed',
                                          'class': cls.__name__ if cls.__name__ in CLASSES else 'unreviewed'})
        code = getattr(current, 'status_code', None)
        if type(code) is int and 100 <= code <= 599:
            result.setdefault('sdk_status', code)  # never observed HTTP status
        if len(current.args) == 1 and isinstance(current.args[0], str) and current.args[0] in LOCAL_CODES:
            result.setdefault('local_code', current.args[0])
        current = current.__cause__ or current.__context__
    result['truncated'] = current is not None
    result['usage_available'] = bool(result.get('accounting_response', {}).get('usage'))
    result['cost_available'] = 'cost' in result.get('accounting_response', {}).get('usage', {})
    if key and key.encode() in encode(result):
        result = {'version': 'p6-provider-diagnostic-v1', 'stage': stage, 'dispatch': dispatch,
                  'message': 'diagnostic_secret_rejected', 'redacted': True, 'truncated': True}
    if len(encode(result)) > LIMIT:
        raise ValueError('diagnostic_limit')
    return result


class ProviderFailure(ValueError):
    def __init__(self, detail):
        if not isinstance(detail, dict) or len(encode(detail)) > LIMIT:
            raise ValueError('diagnostic_limit')
        self.detail = detail
        super().__init__('provider_failure')


def worker_result(message):
    if message.get('status') != 'ok':
        raise ProviderFailure(message.get('diagnostic') or diagnostic(stage='local_setup', dispatch='unknown', category='worker_result_unavailable'))
    return message['result']


def exchange(child, value, seconds, *, deadline=None):
    """Trusted pipe boundary; a dead worker proves no provider dispatch status."""
    import time
    from .protocol import CONTROL_FRAME
    from reliops.gateway.wire import send, receive
    end = min(time.monotonic()+seconds, deadline) if deadline is not None else time.monotonic()+seconds
    try:
        send(child.stdin.fileno(), value, CONTROL_FRAME, end)
        return receive(child.stdout.fileno(), CONTROL_FRAME, end)
    except (EOFError, OSError, TimeoutError, ValueError) as exc:
        raise ProviderFailure(diagnostic(exc, dispatch='unknown', category='worker_result_unavailable',
            state={'worker_exit': child.poll()})) from None


def record_failure(ledger, invocation, detail, **identity_fields):
    """Preserve accounting before any later validation/reporting can fail."""
    ledger.append('provider_failure', invocation=invocation, diagnostic=detail, **identity_fields)
    ledger.append('provider_uncertain', invocation=invocation, status='provider_error')
    response = detail.get('accounting_response', {})
    if response.get('id') and response.get('usage'):
        from .accounting import Blocked
        try:
            ledger.settle(invocation, response)
        except Blocked as exc:
            detail = diagnostic(exc, stage='accounting', dispatch=detail['dispatch'],
                                state={'accounting_response':response}, category='accounting_rejected')
            ledger.append('provider_failure', invocation=invocation, diagnostic=detail, **identity_fields)
    return detail
