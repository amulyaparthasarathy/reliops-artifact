"""Public v3 request contract. Historical OpenRouter requests remain separate."""
import copy
import re
from .protocol import INSTRUCTIONS, SETTINGS, functions

PROFILE = 'p6-openai-a-v3'
MODEL = 'gpt-6-luna'
ROUTE = 'openai/gpt-6-luna'
BASE = 'https://api.openai.com/v1'
URL = BASE + '/responses'


def request(history, *, compatibility=False):
    return {'model': MODEL, 'instructions': INSTRUCTIONS, 'input': copy.deepcopy(history),
            'tools': functions(), **copy.deepcopy(SETTINGS),
            'tool_choice': {'type': 'function', 'name': 'inspect_service'} if compatibility else 'auto'}


def validate_request(body, *, compatibility=False):
    if not isinstance(body, dict) or body != request(body.get('input'), compatibility=compatibility):
        raise ValueError('direct_request_not_frozen')
    return body


def selected_model(value):
    # Record the actual returned version; never invent a callable snapshot.
    return isinstance(value, str) and re.fullmatch(r'gpt-6-luna(?:-\d{4}-\d{2}-\d{2}|-\d{8})?', value) is not None
