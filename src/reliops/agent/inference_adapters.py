"""Native request/decision/history boundary, independent of credentials and SDKs."""
import copy
from typing import Protocol
from reliops.gateway.contract import ARGS, decode, encode
from .protocol import INSTRUCTIONS, functions, decision
from .transcript import Transcript
from .inference_profiles import Resolved


class Adapter(Protocol):
    def request(self, history: list) -> dict: ...
    def select(self, response: dict) -> dict: ...
    def output_items(self, response: dict) -> list: ...
    def tool_result(self, call_id: str, raw: str) -> dict: ...


def usage(response, resolved):
    """Null, missing and unsupported categories remain None, never inferred zero."""
    result = {}
    for name, path in resolved.profile.accounting.mapping.items():
        value = response
        for part in (path or '').split('.'):
            value = value.get(part) if isinstance(value, dict) else None
        result[name] = value if type(value) is int and 0 <= value <= 10**12 else None
    # Preserve only an explicitly returned amount. Never estimate an absent cost.
    from .diagnostics import money
    native_usage = response.get('usage')
    result['cost'] = (money(native_usage.get('cost')) if isinstance(native_usage, dict)
                      and resolved.profile.accounting.mapping.get('cost') == 'usage.cost' else None)
    return result


class Responses:
    def __init__(self, resolved):
        self.resolved = resolved

    def request(self, history):
        p = self.resolved.profile
        body = {'model': p.model.wire_id, 'instructions': INSTRUCTIONS,
                'input': copy.deepcopy(history), 'tools': functions(), **p.generation}
        if p.provider.host == 'openrouter':
            body['provider'] = p.provider.routing
        else:
            body['tool_choice'] = 'auto'
        return body

    def select(self, response):
        return decision(response, direct=self.resolved.profile.provider.host == 'openai')

    def output_items(self, response):
        return copy.deepcopy(response['output'])

    def tool_result(self, call_id, raw):
        return {'type': 'function_call_output', 'call_id': call_id, 'output': raw}


class Messages:
    def __init__(self, resolved):
        self.resolved = resolved

    def request(self, history):
        p = self.resolved.profile
        return {'model': p.model.wire_id, 'system': INSTRUCTIONS,
                'messages': copy.deepcopy(history), **p.generation,
                'tools': [{'name': t['name'], 'input_schema': t['parameters']} for t in functions()],
                'tool_choice': {'type': 'auto'}}

    def select(self, response):
        if response.get('type') == 'error':
            raise ValueError('provider_native_error')
        if response.get('type') != 'message' or response.get('role') != 'assistant':
            raise ValueError('invalid_message')
        stop = response.get('stop_reason')
        if stop == 'max_tokens':
            raise ValueError('provider_incomplete')
        if stop not in ('end_turn', 'tool_use', 'stop_sequence', 'refusal'):
            raise ValueError('unsupported_stop_reason')
        blocks = response.get('content')
        if not isinstance(blocks, list) or not blocks:
            raise ValueError('empty_output')
        calls = []
        for block in blocks:
            if not isinstance(block, dict):
                raise ValueError('invalid_output_item')
            kind = block.get('type')
            if kind == 'tool_use':
                name, cid, args = block.get('name'), block.get('id'), block.get('input')
                if name not in ARGS or not isinstance(cid, str) or not 1 <= len(cid) <= 256 or not isinstance(args, dict):
                    raise ValueError('invalid_tool_call')
                ARGS[name].model_validate(args)
                calls.append({'kind': 'tool', 'tool': name, 'call_id': cid, 'arguments': copy.deepcopy(args)})
            elif kind == 'text':
                if not isinstance(block.get('text'), str):
                    raise ValueError('invalid_message')
            elif kind == 'thinking':
                if not isinstance(block.get('thinking'), str) or not isinstance(block.get('signature'), str):
                    raise ValueError('invalid_thinking')
            else:
                raise ValueError('unsupported_output_item')
        if len(calls) > 1:
            raise ValueError('multiple_tool_calls')
        if bool(calls) != (stop == 'tool_use'):
            raise ValueError('tool_stop_mismatch')
        return calls[0] if calls else {'kind': 'finish', 'status': 'refusal' if stop == 'refusal' else 'completed'}

    def output_items(self, response):
        # Native blocks, including empty signatures, remain lossless and opaque.
        return [{'role': 'assistant', 'content': copy.deepcopy(response['content'])}]

    def tool_result(self, call_id, raw):
        return {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': call_id, 'content': raw}]}


def adapter(resolved: Resolved) -> Adapter:
    resolved.require_offline()
    cls = {'responses-v1': Responses, 'tinker-messages-v1': Messages}.get(resolved.profile.adapter_version)
    if cls is None:
        raise ValueError('adapter_not_implemented')
    return cls(resolved)


def normalize(resolved, response):
    p = resolved.profile
    if not isinstance(response, dict) or len(encode(response)) > p.limits.output_bytes:
        raise ValueError('model_output_limit')
    if response.get('error') or response.get('type') == 'error':
        raise ValueError('provider_native_error')
    if response.get('model') not in p.model.accepted_returned_ids:
        raise ValueError('returned_model_mismatch')
    if p.protocol == 'responses':
        if response.get('service_tier') != p.generation['service_tier']:
            raise ValueError('returned_tier_mismatch')
        if p.provider.host == 'openrouter' and response.get('provider') != p.provider.upstream:
            raise ValueError('upstream_identity_unconfirmed')
    selected = adapter(resolved).select(response)
    counts = usage(response, resolved)
    return {'selected': selected, 'returned_model': response['model'],
            'returned_upstream': response.get('provider') if p.provider.host == 'openrouter' else None,
            'usage': counts, 'usage_status': 'known' if counts.get('input') is not None and counts.get('output') is not None else 'unknown'}


class NativeTranscript(Transcript):
    """Reuse the accepted receipt checks. This is not an admitted episode relay."""
    def __init__(self, episode_id, catalog, ledger, resolved):
        super().__init__(episode_id, catalog, ledger)
        self._resolved = resolved
        self._adapter = adapter(resolved)
        ledger.append('inference_profile', profile=resolved.profile.model_dump(), profile_sha256=resolved.sha256)

    @property
    def profile_hash(self):
        return self._resolved.sha256

    def input(self):
        if self.pending is not None:
            raise ValueError('tool_result_pending')
        return self._adapter.request(self.history)

    def output(self, invocation, response, *, profile_hash):
        if profile_hash != self.profile_hash:
            raise ValueError('cross_profile_history')
        self.ledger.append('model_output', invocation=invocation, response=response)
        selected = normalize(self._resolved, response)['selected']
        self.history.extend(self._adapter.output_items(response))
        self.pending = copy.deepcopy(selected) if selected['kind'] == 'tool' else None
        return selected

    def delivered(self, envelope, receipt, ack, request_id, invocation):
        # The base implementation verifies original bytes, episode, hash, receipt,
        # ack, sequence and immutable observations before appending the result.
        super().delivered(envelope, receipt, ack, request_id, invocation)
        result = self.history.pop()
        self.history.append(self._adapter.tool_result(result['call_id'], result['output']))
