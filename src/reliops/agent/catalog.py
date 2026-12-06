"""One fixed metadata GET. Full account catalog never leaves worker memory."""
import json
import signal
from urllib.parse import urlsplit, parse_qs
import httpx
from reliops.gateway.contract import decode, encode
from .protocol import MODEL
from .diagnostics import money, response_fields

URL = 'https://openrouter.ai/api/v1/models/user'
MAX_BYTES = 16 * 1024 * 1024
TOTAL_SECONDS = 15
CONNECT_SECONDS = 5
PARAMETERS = frozenset('temperature top_p top_k top_a min_p seed max_tokens max_completion_tokens max_output_tokens response_format structured_outputs tools tool_choice parallel_tool_calls verbosity reasoning reasoning_effort include_reasoning include frequency_penalty presence_penalty repetition_penalty stop logit_bias logprobs top_logprobs service_tier store stream truncation'.split())
ENDPOINTS = frozenset(['/api/v1/responses', '/api/v1/chat/completions', '/api/v1/messages', '/api/v1/completions'])
MODALITIES = frozenset('text image file audio video embeddings'.split())
PRICE_FIELDS = frozenset('prompt completion input_cache_read input_cache_write request image audio input_audio_cache web_search internal_reasoning'.split())
LIMIT_FIELDS = frozenset('context_length max_prompt_tokens max_completion_tokens prompt_tokens completion_tokens'.split())


def safe_error(value, key):
    """Reviewed fixed explanations only; never echo arbitrary provider text."""
    result = response_fields(value, key)
    result.pop('accounting_response', None)
    error = value.get('error') if isinstance(value, dict) else None
    message = error.get('message') if isinstance(error, dict) else None
    result['explanation'] = 'Explanation omitted by safe projection.'
    if isinstance(message, str) and len(message.encode('utf-8')) <= 4096:
        templates = ('Resource not found', 'Missing Authentication header', 'Invalid API key',
                     'Invalid credentials', 'Unauthorized', 'Forbidden', 'Rate limit exceeded',
                     'Internal Server Error', 'Service temporarily unavailable',
                     'Only management keys can perform this operation',
                     'No endpoints found matching your data policy',
                     'No endpoints found that support the requested parameters')
        for text in templates:
            if message.lower().startswith(text.lower()) and key not in text:
                result['explanation'] = text + '.'
                break
    assert len(result['explanation'].encode('utf-8')) <= 1024
    return result


def selected_projection(model):
    result = {'id': MODEL}
    for field in LIMIT_FIELDS:
        if type(model.get(field)) is int and 0 <= model[field] <= 10**9:
            result[field] = model[field]
    for field, allowed in (('supported_parameters', PARAMETERS), ('endpoints', ENDPOINTS)):
        if isinstance(model.get(field), list):
            result[field] = [v for v in model[field] if isinstance(v, str) and v in allowed][:100]
            if len(result[field]) != len(model[field]):
                result['optional_fields_omitted'] = True
    architecture = model.get('architecture')
    if isinstance(architecture, dict):
        result['architecture'] = {k: [v for v in architecture[k] if isinstance(v, str) and v in MODALITIES]
                                  for k in ('input_modalities', 'output_modalities') if isinstance(architecture.get(k), list)}
    for field in ('top_provider', 'per_request_limits'):
        if model.get(field) is None and field in model:
            result[field] = None
        elif isinstance(model.get(field), dict):
            result[field] = {k: v for k, v in model[field].items() if k in LIMIT_FIELDS and type(v) is int and 0 <= v <= 10**9}
    pricing = model.get('pricing')
    if isinstance(pricing, dict):
        result['pricing'] = {k: money(v) for k, v in pricing.items() if k in PRICE_FIELDS and money(v) is not None}
        overrides = pricing.get('overrides')
        if isinstance(overrides, list):
            result['pricing']['overrides'] = []
            for item in overrides[:32]:
                if isinstance(item, dict) and type(item.get('min_prompt_tokens')) is int and 0 <= item['min_prompt_tokens'] <= 10**9:
                    result['pricing']['overrides'].append({'min_prompt_tokens': item['min_prompt_tokens'],
                        **{k: money(v) for k, v in item.items() if k in PRICE_FIELDS and money(v) is not None}})
    return result


def project_catalog(value):
    unknown = {'result': 'incomplete_catalog', 'complete': False, 'selected_model_present': None}
    if not isinstance(value, dict) or value.get('error') or not isinstance(value.get('data'), list):
        return unknown
    data = value['data']
    # Omitted offset/limit means the complete default text-model list. Validate
    # supplied pagination/count metadata without following or retaining links.
    if any(k not in {'data', 'links', 'total_count', 'count', 'offset', 'limit', 'has_more', 'next', 'next_page', 'next_cursor', 'pagination', 'meta'} for k in value):
        return unknown
    for container in (value, value.get('pagination', {}), value.get('meta', {})):
        if not isinstance(container, dict):
            return unknown
        if container is not value and set(container)-{'total_count','total','count','offset','limit','has_more','next','next_page','next_cursor'}:
            return unknown
        for name in ('total_count', 'total', 'count'):
            if name in container and (type(container[name]) is not int or container[name] != len(data)):
                return unknown
        if 'offset' in container and container['offset'] not in (None, 0):
            return unknown
        if 'limit' in container and container['limit'] is not None and (type(container['limit']) is not int or container['limit'] < len(data)):
            return unknown
        if 'has_more' in container and container['has_more'] is not False:
            return unknown
        if any(container.get(k) not in (None, '') for k in ('next','next_page','next_cursor')):
            return unknown
    if 'links' in value:
        links = value['links']
        if not isinstance(links, dict) or set(links)-{'self','first','last','next','prev','previous'}:
            return unknown
        if any(links.get(k) not in (None, '') for k in ('next','prev','previous')):
            return unknown
        if any(v is not None and not isinstance(v, str) for v in links.values()):
            return unknown
        for name in ('self','first','last'):
            link = links.get(name)
            if link:
                parts = urlsplit(link)
                query = parse_qs(parts.query)
                if (parts.netloc not in ('', 'openrouter.ai') or parts.path != '/api/v1/models/user' or
                        query.get('offset', ['0']) != ['0']):
                    return unknown
    ids = set()
    selected = None
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not 1 <= len(item['id']) <= 256 or item['id'] in ids:
            return unknown
        ids.add(item['id'])
        if item['id'] == MODEL:
            selected = selected_projection(item)
    result = {'result': 'ok', 'complete': True, 'selected_model_present': selected is not None}
    if selected is not None:
        result['selected_model'] = selected
    return result


class CatalogReader:
    def __init__(self, key, *, transport=None):
        self.key, self.transport, self.used = key, transport, False

    def fetch(self, *, method='GET', url=URL):
        if method != 'GET' or url != URL or self.used:
            raise ValueError('catalog_destination_or_repeat_forbidden')
        self.used = True  # timeout and uncertain send consume the operation
        result = {'http_status': None, 'result': 'transport_error', 'complete': False,
                  'response_complete': False, 'selected_model_present': None}
        previous = signal.getsignal(signal.SIGALRM)
        if signal.getitimer(signal.ITIMER_REAL)[0]:
            raise ValueError('catalog_timer_already_active')
        def expired(*_):
            raise TimeoutError('catalog_total_deadline')
        signal.signal(signal.SIGALRM, expired)
        signal.setitimer(signal.ITIMER_REAL, TOTAL_SECONDS)
        try:
            with httpx.Client(transport=self.transport or httpx.HTTPTransport(retries=0),
                              trust_env=False, follow_redirects=False,
                              timeout=httpx.Timeout(TOTAL_SECONDS, connect=CONNECT_SECONDS)) as client:
                with client.stream('GET', URL, headers={'Authorization': 'Bearer '+self.key}, follow_redirects=False) as response:
                    result['http_status'] = response.status_code
                    raw = bytearray()
                    for part in response.iter_bytes(chunk_size=4096):
                        if len(raw)+len(part) > MAX_BYTES:
                            result['result'] = 'response_size_limit'
                            return result
                        raw.extend(part)
                    decode(raw)  # strict JSON completion, duplicate/nonfinite rejection
                    value = json.loads(raw, parse_float=str)
                    result['response_complete'] = True
                    if response.status_code != 200 or (isinstance(value, dict) and value.get('error')):
                        result.update(result='http_error', error=safe_error(value, self.key))
                    else:
                        result.update(project_catalog(value))
                    # No raw body, body hash, model list, account labels or headers.
                    if self.key.encode() in encode(result) or len(encode(result)) > 8192:
                        return {'http_status': response.status_code, 'result': 'projection_rejected',
                                'complete': False, 'selected_model_present': None}
                    return result
        except (TimeoutError, httpx.TimeoutException):
            result['result'] = 'deadline_or_timeout'
        except (ValueError, TypeError, KeyError, UnicodeError):
            result['result'] = 'invalid_json_or_schema'
        except httpx.HTTPError:
            result['result'] = 'transport_error'
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
        return result
