"""Trusted fixed-endpoint LiteLLM adapter. Imported only in the provider closure.

The HTTP boundary is application code, not an OS egress firewall. The actor has
its own network namespace. No library exception or HTTP headers leave this role.
"""
import os
import base64
import json as json_module
import signal
import re
import time

# Set BEFORE importing LiteLLM: no dotenv discovery or remote cost-map load.
os.environ["LITELLM_MODE"] = "PRODUCTION"
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
os.environ["DO_NOT_TRACK"] = "1"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"

import httpx
import litellm
from litellm.llms.custom_httpx.http_handler import HTTPHandler
from reliops.gateway.contract import decode, encode
from .protocol import URL, ROUTE, MODEL_FRAME, request
from .diagnostics import ProviderFailure, diagnostic, identity, response_fields

litellm.telemetry = False
litellm.callbacks = []
litellm.success_callback = []
litellm.failure_callback = []
litellm.input_callback = []
litellm.num_retries = 0
litellm.suppress_debug_info = True
litellm.set_verbose = False


class FixedHTTP(HTTPHandler):
    def __init__(self, key, expected, timeout, *, transport=None, direct=False, client_request_id=None):
        if not key or not 0 < timeout <= 45:
            raise ValueError("provider_configuration")
        self.key, self.expected, self.calls = key, expected, 0
        self.direct = direct
        self.url = 'https://api.openai.com/v1/responses' if direct else URL
        self.client_request_id = client_request_id
        if direct and (not isinstance(client_request_id, str) or not re.fullmatch(r'p6_[a-f0-9]{32}', client_request_id)):
            raise ValueError('client_request_identity_required')
        self.raw = None
        self.wire_b64 = None
        self.request_id = None
        self.stage = 'request_transformation'
        self.dispatch = 'not_started'
        self.evidence = {}
        # Test injection is a local Python object, never a wire/config field.
        client = httpx.Client(transport=transport or httpx.HTTPTransport(retries=0),
                              trust_env=False, follow_redirects=False, timeout=timeout)
        super().__init__(client=client, timeout=timeout, follow_redirects=False)

    def get(self, *args, **kwargs):
        raise ValueError("inference_adapter_get_forbidden")

    def post(self, url, data=None, json=None, params=None, headers=None, stream=False,
             timeout=None, files=None, content=None, logging_obj=None):
        body = json if json is not None else decode(content if content is not None else data)
        if (url != self.url or body != self.expected or params or stream or files or self.calls or
                (headers or {}).get("Authorization") != "Bearer " + self.key):
            raise ValueError("provider_wire_contract")
        self.calls += 1  # even an exception/uncertain outcome consumes the request
        self.stage, self.dispatch = 'transport', 'send_started'
        outgoing = {"Authorization": "Bearer "+self.key, "Content-Type": "application/json"}
        if self.direct:
            outgoing['X-Client-Request-Id'] = self.client_request_id
            self.evidence['client_request_id'] = self.client_request_id
        with self.client.stream("POST", self.url, content=encode(body),
                                headers=outgoing,
                                follow_redirects=False) as response:
            self.dispatch = 'response_received'
            self.evidence['observed_http_status'] = response.status_code
            self.request_id = identity(response.headers.get('x-request-id'), self.key, request_id=True)
            if self.request_id:
                self.evidence['request_id'] = self.request_id
            self.stage = 'response_decoding'
            raw = bytearray()
            for part in response.iter_bytes(chunk_size=4096):
                raw.extend(part)
                if len(raw) > MODEL_FRAME:
                    raise ValueError("provider_response_limit")
            # Never retain Authorization or arbitrary response headers.
            value = decode(raw)
            exact = json_module.loads(raw, parse_float=str)
            self.evidence.update(response_fields(exact, self.key))
            if self.direct:
                from .direct_diagnostics import fields
                self.evidence.update(fields(exact, response.headers, self.key))
            if not 200 <= response.status_code < 300:
                raise ValueError("provider_http_failure")
            if isinstance(value, dict) and (value.get('error') or value.get('status') in ('failed', 'incomplete', 'cancelled')):
                raise ValueError('provider_native_error')
            # A secret reflected by a compromised/erroring upstream is not a
            # permissible transcript item. Do not hash or export that response.
            if self.key.encode() in raw or self.key.encode() in encode(value):
                raise ValueError("provider_secret_reflection")
            # Preserve raw wire privately; parse monetary decimals losslessly.
            if isinstance(exact.get("usage"), dict):
                for field in ("cost", "cost_details"):
                    if field in exact["usage"]:
                        value["usage"][field] = exact["usage"][field]
            self.raw = value
            self.wire_b64 = base64.b64encode(raw).decode("ascii")
            self.stage = 'normalization'
            return httpx.Response(response.status_code, content=bytes(raw), request=httpx.Request("POST", self.url))

    def close(self):
        self.client.close()


def invoke(key, body, seconds, *, transport=None):
    """Native Responses only. FixedHTTP independently checks every wire field."""
    if body != request(body.get("input")):
        raise ProviderFailure(diagnostic(ValueError('provider_request_not_frozen'), key=key))
    handler = FixedHTTP(key, body, seconds, transport=transport)
    started = time.monotonic()
    previous_handler = signal.getsignal(signal.SIGALRM)
    previous_timer = signal.getitimer(signal.ITIMER_REAL)
    if previous_timer[0]:
        handler.close()
        raise ValueError("provider_timer_already_active")
    def expired(*_):
        raise TimeoutError("provider_total_timeout")
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        response = litellm.responses(
            model=ROUTE, api_base="https://openrouter.ai/api/v1", api_key=key,
            input=body["input"], instructions=body["instructions"], tools=body["tools"],
            reasoning=body["reasoning"], include=body["include"],
            max_output_tokens=4096, parallel_tool_calls=False, store=False,
            stream=False, service_tier="default", truncation="disabled", extra_body={"provider": body["provider"]},
            timeout=seconds, num_retries=0, max_retries=0, client=handler,
        )
        if handler.calls != 1 or handler.raw is None:
            raise ValueError("native_dispatch_not_established")
        # Preserve provider wire items exactly, avoiding LiteLLM's encoded item
        # IDs or defaults as a replacement for stateless replay provenance.
        return {"response": handler.raw, "wire_response_b64": handler.wire_b64, "request_id": handler.request_id,
                "native_dispatches": handler.calls,
                "latency_seconds": time.monotonic()-started,
                "litellm_reported_cost": getattr(response.usage, "cost", None)}
    except Exception as exc:
        raise ProviderFailure(diagnostic(exc, stage=handler.stage, dispatch=handler.dispatch,
            elapsed=time.monotonic()-started, state=handler.evidence, key=key,
            category='provider_failure')) from None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        handler.close()


def metadata_read(key, operation, generation_id=None, *, transport=None):
    """Only two authorized GET paths; parent durably counts requests first."""
    import re
    if operation == 'key' and generation_id is None:
        url = 'https://openrouter.ai/api/v1/key'
    elif operation == 'generation' and isinstance(generation_id, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,256}', generation_id):
        url = 'https://openrouter.ai/api/v1/generation?id='+generation_id
    else:
        raise ValueError('metadata_path_forbidden')
    def expired(*_):
        raise TimeoutError('metadata_total_timeout')
    previous = signal.getsignal(signal.SIGALRM)
    if signal.getitimer(signal.ITIMER_REAL)[0]:
        raise ValueError('provider_timer_already_active')
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, 10)
    try:
        with httpx.Client(transport=transport or httpx.HTTPTransport(retries=0), trust_env=False,
                          follow_redirects=False, timeout=10) as client:
            with client.stream('GET', url, headers={'Authorization': 'Bearer '+key}, follow_redirects=False) as response:
                raw = bytearray()
                for part in response.iter_bytes(chunk_size=4096):
                    raw.extend(part)
                    if len(raw) > MODEL_FRAME:
                        raise ValueError('metadata_response_limit')
                if response.status_code != 200 or key.encode() in raw:
                    raise ValueError('metadata_unavailable')
                decode(raw)  # duplicate/nonfinite syntax validation
                data = json_module.loads(raw, parse_float=str)['data']
                if key.encode() in encode(data):
                    raise ValueError('metadata_secret_reflection')
                if operation == 'generation' and data.get('id') != generation_id:
                    raise ValueError('generation_identity_mismatch')
        allowed = ('expires_at', 'limit', 'limit_remaining', 'is_free_tier') if operation == 'key' else (
            'id', 'model', 'provider_name', 'upstream_id', 'total_cost', 'usage', 'is_byok',
            'native_tokens_prompt', 'native_tokens_completion', 'native_tokens_reasoning',
            'cache_discount', 'generation_time', 'latency', 'finish_reason')
        # Never retain account labels, user identifiers, keys, or arbitrary fields.
        return {k: data[k] for k in allowed if k in data}
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
