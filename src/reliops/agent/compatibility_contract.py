"""Secret-free diagnostic contracts. No SDK import, credential discovery or network.

This is a trusted operator handoff, not a signature scheme. Production approvals
are owner inputs; helpers in this module never manufacture one.
"""
import copy
import hashlib
import importlib.metadata
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from reliops.gateway.contract import decode, digest, encode
from .inference_profiles import resolve, Resolved
from .inference_adapters import adapter
from .protocol import TASK, request

HOSTS = ('openrouter', 'openai')
PROFILE_IDS = ('openrouter-strict-repro-v1', 'openai-responses-dev-v1')
HISTORICAL = '64a1c2b89eedff744db62cde55ffb20830d8dcfdc66c4cc2415fd608cbab8654'
HISTORY = [{'role': 'user', 'content': TASK+'\nSynthetic public service reference: svc. Please call inspect_service for svc.'}]
RESULT = encode({'service': 'example-service', 'status': 'healthy', 'synthetic': True}).decode()
RECIPE = {'version': 'native-inspect-service-v1', 'tool': 'inspect_service', 'arguments': {'target': 'svc'},
          'result_utf8': RESULT, 'history': 'initial input + exact prior native output + function_call_output',
          'maximum_continuations_per_host': 1, 'forced_tool': False}
LIMITS = {'dispatches': 6, 'input_bytes': 523264, 'output_bytes': 262144, 'output_tokens': 4096,
          'request_seconds': 45, 'total_seconds': 360, 'metadata_dispatches': 0}
FRAME = 2*1024*1024  # bounded plan + body + native result; model limits remain smaller


class Rejected(ValueError):
    """Messages here are fixed codes, never interpolated untrusted input."""


def require(condition, code):
    if not condition:
        raise Rejected(code)


def exact(value, fields):
    require(isinstance(value, dict) and set(value) == set(fields.split()), 'invalid_schema')


def usd(value):
    require(type(value) is str and re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,64})?', value), 'invalid_usd')
    number = Decimal(value)
    require(number.is_finite() and 0 <= number <= Decimal('1000000000'), 'invalid_usd')
    return number


def integer(value, lo, hi):
    require(type(value) is int and lo <= value <= hi, 'invalid_integer')
    return value


def stamp(value):
    require(isinstance(value, str) and len(value) <= 40, 'invalid_timestamp')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        require(parsed.tzinfo is not None, 'timezone_required')
        return parsed.timestamp()
    except (ValueError, OverflowError):
        raise Rejected('invalid_timestamp') from None


def utc(seconds=None):
    return datetime.fromtimestamp(time.time() if seconds is None else seconds, timezone.utc).isoformat()


def sha(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value), 'invalid_sha256')
    return value


def noncredential_input(path):
    # Lexical check precedes any stat/open. These designated stores are never
    # authorization, price, report or evidence inputs to the controller.
    p = Path(os.path.abspath(path))
    # Preserve the original denied root without distributing its operator path.
    historical_root_sha256 = '001e775e3ad328baf47d0d9c17db8469c8f926957ea091a28e8c74393138b6e1'
    for ancestor in (p, *p.parents):
        require(hashlib.sha256(os.fsencode(ancestor)).hexdigest() != historical_root_sha256,
                'credential_store_is_not_input')
    require(not p.is_relative_to('/srv/reliops-archive/secrets'), 'credential_store_is_not_input')
    return p


def private_directory(path):
    noncredential_input(path)
    p = Path(path)
    require(p.is_absolute() and str(p) == os.path.normpath(str(p)), 'absolute_private_destination_required')
    for item in (p, *p.parents):
        require(not item.is_symlink(), 'private_path_symlink')
    info = p.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
            'private_directory_permissions')
    return p


def read_record(path):
    """Authorization/pricing files only. Never call on credential references."""
    p = noncredential_input(path)
    for item in (p, *p.parents):
        require(not item.is_symlink(), 'record_symlink')
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        s = os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and stat.S_IMODE(s.st_mode) == 0o600
                and s.st_nlink == 1 and s.st_size <= FRAME, 'private_record_invalid')
        return decode(os.read(fd, FRAME+1))
    finally:
        os.close(fd)


def minimal(resolved):
    return {'model': resolved.profile.model.wire_id, 'input': 'Reply OK.',
            'max_output_tokens': 32, 'store': False, 'stream': False}


def body_for(resolved, variant, history=None):
    require(variant in ('minimal', 'initial', 'continuation'), 'variant_not_reviewed')
    if variant == 'minimal':
        require(history is None, 'minimal_history_forbidden')
        return minimal(resolved)
    if variant == 'initial':
        require(history is None, 'initial_history_frozen')
        history = HISTORY
    else:
        require(isinstance(history, list), 'continuation_history_required')
    return adapter(resolved).request(history)


def source_identity(root):
    root = Path(root)
    files = sorted((root/'src').rglob('*.py')) + sorted((root/'scripts/inference').glob('*.py'))
    files += [root/'configs/inference/profiles.json', root/'pyproject.toml',
              root/'requirements-p6-provider.lock', root/'requirements-p3.lock', root/'scripts/p6/provider_session.py']
    manifest = {str(p.relative_to(root)): digest(p.read_bytes()) for p in files}
    # Bind actually imported controller modules too, including installed operation.
    package = Path(__file__).parent.parent
    for p in package.rglob('*.py'):
        relative = 'src/reliops/'+str(p.relative_to(package))
        if relative in manifest:
            require(digest(p.read_bytes()) == manifest[relative], 'installed_source_mismatch')
    return {'manifest_sha256': digest(manifest), 'files': manifest,
            'git_head': subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'],
                                               env={'PATH': '/usr/bin:/bin'}, text=True).strip()}


def runtime_identity(runtime, root):
    """Explicit staged public closure only. Never scans home or credential stores."""
    p = Path(runtime).resolve(strict=True)
    require((p/'runtime/bin/python3').is_file() and (p/'system').is_dir(), 'staged_runtime_required')
    files = {}
    for f in sorted(p.rglob('*')):
        if f.is_symlink():
            target = os.readlink(f)
            require(not Path(target).is_absolute() and f.resolve().is_relative_to(p), 'runtime_symlink_escape')
            files[str(f.relative_to(p))] = {'symlink': target}
        elif f.is_file():
            with f.open('rb') as stream:
                files[str(f.relative_to(p))] = hashlib.file_digest(stream, 'sha256').hexdigest()
    site = p/'runtime/lib/python3.12/site-packages/reliops'
    for f in site.rglob('*.py'):
        original = Path(root)/'src/reliops'/f.relative_to(site)
        require(original.is_file() and f.read_bytes() == original.read_bytes(), 'staged_source_mismatch')
    for name in ('compatibility_worker', 'compatibility_transport', 'compatibility_contract', 'compatibility_budget'):
        require((site/'agent'/f'{name}.py').is_file(), 'runner_not_staged')
    return {'sha256': digest(files), 'files': len(files), 'python_sha256': files['runtime/bin/python3']}


def plan(root, runtime=None, prices=None):
    root = Path(root).resolve()
    profiles = [resolve(root/'configs/inference/profiles.json', name) for name in PROFILE_IDS]
    steps = []
    # Direct control lane first; independent native history for each host.
    for variant, selected in [(v, [r]) for r in reversed(profiles)
                              for v in ('minimal', 'initial', 'continuation')]:
        for r in selected:
            b = None if variant == 'continuation' else body_for(r, variant)
            steps.append({'id': r.profile.provider.host+'.'+variant, 'host': r.profile.provider.host,
                          'variant': variant, 'profile_sha256': r.sha256, 'endpoint': r.profile.provider.endpoint,
                          'client': 'litellm-1.106.4-responses', 'body': b,
                          'body_sha256': digest(b) if b else None})
    historical = body_for(profiles[0], 'initial')
    require(historical == request(HISTORY) and digest(historical) == HISTORICAL, 'historical_body_changed')
    pins = {n: importlib.metadata.version(n) for n in ('litellm', 'openai', 'httpx')}
    require(pins == {'litellm': '1.106.4', 'openai': '2.54.0', 'httpx': '0.28.1'}, 'dependency_pin_mismatch')
    value = {'version': 'compatibility-v2', 'source': source_identity(root),
             'runtime': runtime_identity(runtime, root) if runtime else None,
             'interpreter': {'version': sys.version, 'platform': sys.platform, 'pins': pins},
             'profiles': {r.profile.provider.host: decode(r.canonical) for r in profiles},
             'profile_hashes': {r.profile.provider.host: r.sha256 for r in profiles},
             'price_sha256': digest(prices) if prices else None, 'steps': steps, 'limits': LIMITS,
             'continuation_recipe': RECIPE, 'historical_body_sha256': HISTORICAL,
             'historical_equality': 'canonical payload equality; no historical on-wire bytes claimed',
             'conditional_control': {'max_dispatches': 1, 'client': 'httpx-0.28.1',
                 'maximum_window_seconds': 45, 'requires': 'separate amendment bound to stopped ledger head and failed OpenRouter initial body'},
             'stop_policy': 'failure ends that lane; explicitly authorized independent lane may continue only with complete reserved coverage and no security/accounting violation; no expected tool skips continuation',
             'task_policy': {'maximum_authorization_windows_per_ledger': 3,
                 'maximum_linked_base_batches': 2, 'maximum_new_dispatches': 14,
                 'maximum_dispatches_per_ledger': 7, 'historical_slots_carried': 1,
                 'usd_ceiling': 'initial authorization, never raised by amendments',
                 'window': 'initial authorization expiry, never extended by amendments'},
             'budget_method': 'full provider-contract input bound x worst reviewed input/cache rate + capped output x worst output rate + all reviewed fees',
             'prerequisites': ['reviewed code/plan/runtime', 'current complete price contract', 'owner USD and dispatch limits',
                               'owner selected-file readiness', 'private new evidence destination'],
             'research_admission': False}
    return dict(value, sha256=digest(value))


def validate_plan(value):
    require(isinstance(value, dict), 'plan_required')
    require(value.get('sha256') == digest({k: v for k, v in value.items() if k != 'sha256'}), 'plan_hash_mismatch')
    require(value['version'] == 'compatibility-v2' and value['continuation_recipe'] == RECIPE and value['limits'] == LIMITS,
            'unreviewed_plan')
    require([s['id'] for s in value['steps']] == ['openai.minimal', 'openai.initial', 'openai.continuation',
            'openrouter.minimal', 'openrouter.initial', 'openrouter.continuation'], 'unreviewed_steps')
    for s in value['steps']:
        r = Resolved(encode(value['profiles'][s['host']]))
        require(r.sha256 == s['profile_sha256'] == value['profile_hashes'][s['host']], 'profile_hash_mismatch')
        require(s['endpoint'] == r.profile.provider.endpoint, 'endpoint_mismatch')
        require(s['body'] == (None if s['variant'] == 'continuation' else body_for(r, s['variant'])), 'request_changed')
        require(s['body_sha256'] == (digest(s['body']) if s['body'] else None), 'request_hash_mismatch')


def authorization_template(value):
    """Deliberately invalid for execution; no synthesized owner approval/readiness."""
    return {'version': 'compatibility-authorization-v2', 'status': 'UNAPPROVED', 'mode': 'execute',
            'owner': None, 'owner_uid': None, 'diagnostic_id': None, 'issued_at': None, 'expires_at': None,
            'plan_sha256': value['sha256'], 'runtime_sha256': value['runtime']['sha256'] if value['runtime'] else None,
            'price_sha256': value['price_sha256'], 'evidence_directory': None, 'currency': 'USD',
            'usd_limit': None, 'limits': dict(LIMITS), 'permitted_steps': [s['id'] for s in value['steps']],
            'readiness': {}, 'control': None, 'followup': None, 'carry_forward': None, 'independent_lanes': False}


def validate_authorization(a, p, prices, mode, *, now=None):
    require(mode in ('simulate', 'execute'), 'authorization_mode')
    validate_plan(p)
    now = time.time() if now is None else now
    exact(a, 'version status mode owner owner_uid diagnostic_id issued_at expires_at plan_sha256 runtime_sha256 price_sha256 evidence_directory currency usd_limit limits permitted_steps readiness control followup carry_forward independent_lanes')
    require(a['version'] == 'compatibility-authorization-v2' and a['mode'] == mode, 'authorization_mode')
    require(a['status'] == ('SYNTHETIC' if mode == 'simulate' else 'OWNER_APPROVED'), 'authorization_unapproved')
    require(isinstance(a['owner'], str) and re.fullmatch('[A-Za-z0-9_.@-]{1,100}', a['owner']), 'owner_required')
    require((a['owner'] == 'SYNTHETIC') == (mode == 'simulate'), 'synthetic_owner_forbidden')
    require(type(a['owner_uid']) is int and a['owner_uid'] == os.getuid(), 'owner_uid_mismatch')
    require(isinstance(a['diagnostic_id'], str) and re.fullmatch('diag_[0-9a-f]{32}', a['diagnostic_id']), 'diagnostic_id_required')
    start, end = stamp(a['issued_at']), stamp(a['expires_at'])
    require(start <= now < end and 0 < end-start <= 3600, 'authorization_expired_or_future')
    require(a['plan_sha256'] == p['sha256'] and p['runtime'] is not None and
            a['runtime_sha256'] == p['runtime']['sha256'] and a['price_sha256'] == p['price_sha256'] == digest(prices),
            'authorization_binding_mismatch')
    require(a['currency'] == 'USD', 'usd_required')
    usd(a['usd_limit'])
    exact(a['limits'], 'dispatches input_bytes output_bytes output_tokens request_seconds total_seconds metadata_dispatches')
    for name, limit in LIMITS.items():
        integer(a['limits'][name], 0 if name == 'metadata_dispatches' else 1, 7 if name == 'dispatches' else limit)
    require(a['limits']['metadata_dispatches'] == 0, 'metadata_forbidden')
    require(isinstance(a['evidence_directory'], str) and Path(a['evidence_directory']).is_absolute(), 'evidence_binding_required')
    require(type(a['independent_lanes']) is bool, 'independent_lane_authority')
    carry = a['carry_forward']
    require(mode != 'execute' or carry is not None, 'successor_carry_required')
    if carry is not None:
        exact(carry, 'ledger_path ledger_sha256 committed_usd slots session_expires_at batch')
        noncredential_input(carry['ledger_path']); sha(carry['ledger_sha256'])
        usd(carry['committed_usd']); integer(carry['slots'], 1, 14); integer(carry['batch'], 1, 2)
        require(0 < stamp(carry['session_expires_at'])-start <= 86400, 'successor_session_window')
        if mode == 'execute':
            require(Path(carry['ledger_path']).is_relative_to('/srv/reliops-archive/provider-compatibility')
                    and Path(carry['ledger_path']).name == 'ledger.jsonl', 'predecessor_scope')
        require(end <= stamp(carry['session_expires_at']) and usd(a['usd_limit']) <= 25,
                'successor_ceiling_or_expiry')
    expected = [s['id'] for s in p['steps']]
    if a['followup'] is not None:
        require(a['control'] is None, 'exclusive_amendment')
        exact(a['followup'], 'prior_authorization_sha256 ledger_head host reason')
        sha(a['followup']['prior_authorization_sha256']); sha(a['followup']['ledger_head'])
        require(a['followup']['host'] in HOSTS and a['followup']['reason'] == 'independent_paired_provider', 'followup_scope')
        host = a['followup']['host']
        require(a['permitted_steps'] in ([host+'.minimal', host+'.initial', host+'.continuation'],
                                        [host+'.initial', host+'.continuation']), 'followup_steps')
    elif a['control'] is None:
        require(a['permitted_steps'] in (expected, expected[:3], expected[3:], expected[:3]+expected[4:]) and a['limits']['dispatches'] <= 6, 'variant_not_authorized')
    else:
        require(a['limits']['total_seconds'] <= 45, 'control_time_limit')
        exact(a['control'], 'prior_authorization_sha256 ledger_head failed_step body_sha256')
        for field in ('prior_authorization_sha256', 'ledger_head', 'body_sha256'):
            sha(a['control'][field])
        require(a['control']['failed_step'] == 'openrouter.initial' and a['permitted_steps'] == ['openrouter.raw-control'],
                'control_scope')
    require(isinstance(a['readiness'], dict) and set(a['readiness']) == set(HOSTS), 'selected_readiness_required')
    for host in HOSTS:
        r = a['readiness'][host]
        exact(r, 'owner diagnostic_id profile_sha256 credential_path ready_at expires_at reply')
        require(r['owner'] == a['owner'] and r['diagnostic_id'] == a['diagnostic_id'] and
                r['profile_sha256'] == p['profile_hashes'][host] and r['reply'] == ('SYNTHETIC' if mode == 'simulate' else 'ready'),
                'selected_readiness_mismatch')
        require(start <= stamp(r['ready_at']) <= now < stamp(r['expires_at']) <= end, 'readiness_expired_or_future')
        require(isinstance(r['credential_path'], str) and Path(r['credential_path']).is_absolute(), 'selected_file_binding')
        if mode == 'execute':
            require(r['credential_path'] == p['profiles'][host]['provider']['credential_path'], 'selected_file_binding')
    from .compatibility_budget import validate_prices
    validate_prices(prices, p, mode, now=now, owner=a['owner'])
    return a
