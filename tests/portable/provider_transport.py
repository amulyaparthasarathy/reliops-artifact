"""Run the native staged worker with only its external HTTP transport replaced."""

import json
from functools import partial
import runpy
import time
from unittest.mock import patch

import httpx
from reliops.agent.direct_profile import URL
from reliops.agent.direct_provider import invoke


def respond(request):
    if request.method != 'POST' or str(request.url) != URL:
        raise AssertionError('unexpected synthetic provider route')
    body = json.loads(request.content)
    history = body['input']
    if len(history) == 1:
        if body['tool_choice'] == 'auto':
            initial = history[0]['content'].split('\nResource catalog:\n', 1)[1]
            catalog = json.loads(initial.split('\nCommon fixture and tool contract:', 1)[0])
            target = next(ref for ref, row in catalog.items() if row['kind'] == 'Service')
        else:
            target = 'svc'
        output = [{'type': 'function_call', 'id': 'fc_synthetic', 'call_id': 'call_synthetic',
                   'status': 'completed', 'name': 'inspect_service', 'arguments': json.dumps({'target': target})}]
    elif history[-1]['type'] == 'function_call_output':
        output = [{'type': 'message', 'id': 'msg_synthetic', 'role': 'assistant', 'status': 'completed',
                   'content': [{'type': 'output_text', 'text': 'No repair attempted.', 'annotations': []}]}]
    else:
        raise AssertionError('expected receipt-backed result of the first tool call')
    response = {'id': 'resp_synthetic_' + str(len(history)), 'object': 'response', 'created_at': int(time.time()),
                'status': 'completed', 'model': body['model'], 'service_tier': 'default', 'output': output,
                'parallel_tool_calls': False, 'tools': body['tools'], 'tool_choice': body['tool_choice'],
                'usage': {'input_tokens': 64, 'output_tokens': 16, 'total_tokens': 80}}
    return httpx.Response(200, json=response, headers={'x-request-id': 'req_synthetic_' + str(len(history))})


with patch('reliops.agent.direct_provider.invoke', partial(invoke, transport=httpx.MockTransport(respond))):
    runpy.run_module('run_worker', run_name='__main__')
