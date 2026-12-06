"""Frozen M2 delivery authorization; causal assignments stay with the controller."""
import re
from .m2_protocol import PROFILE, EXPERIMENT
from .shared_a_policy import need, price, charge, future
from .shared_a_calendar import contract as calendar_contract, epoch, remaining
from reliops.gateway.contract import digest
from .authorization import DIRECT_CREDENTIAL

POLICY = {'version': 'm2-budget-v1', 'attempts_per_batch': 12,
          'campaigns_per_batch': 16, 'readiness_requests_per_campaign': 2,
          'readiness_seconds': 120, 'episode_requests': 32,
          'actor_seconds': 600, 'gateway_requests': 32, 'repair_slots': 3,
          'max_output_tokens': 4096, 'workload_estimate': 65536,
          'stage_model_ceiling_usd': '25.00', 'provider_retries': 0, 'fallback_models': 0}


SUCCESSOR_POLICY = POLICY | {'version': 'm2-budget-v2', 'campaigns_per_batch': 4}
DOC_POLICY = SUCCESSOR_POLICY | {'version':'m2-doc-budget-v1'}
COMPLETION_APPROVAL = 'm2-doc-completion-submission-authorization-v1'
COMPLETION_TASK_ID = 'reliops-m2-doc-completion-nov25'
AUTHORIZATION_PROFILES = {
    'm2-submission-authorization-v1': (PROFILE, 'm1-m2-owner-amendment-v2', POLICY['version']),
    'm2-submission-authorization-v2': (PROFILE, 'm2-successor-owner-v1', SUCCESSOR_POLICY['version']),
    'm2-doc-submission-authorization-v1': ('m2-doc-six-condition-v1', 'm2-doc-owner-v1', DOC_POLICY['version']),
    'm2-doc-recovery-submission-authorization-v1': ('m2-doc-six-condition-v1', 'm2-doc-recovery-owner-v1', DOC_POLICY['version']),
    COMPLETION_APPROVAL: ('m2-doc-six-condition-v1', 'm2-doc-completion-owner-v1', DOC_POLICY['version']),
}

def valid_policy(value):
    return isinstance(value, dict) and value.get('workload_estimate') in (32768, 65536) and any(value == base | {'workload_estimate': value['workload_estimate']} for base in (POLICY, SUCCESSOR_POLICY, DOC_POLICY))


def treatment(approval, slot):
    if slot == 0:
        return True, b''
    need(type(slot) is int and 1 <= slot <= 12, 'm2_slot')
    cell = approval['cells'][slot - 1]
    data = cell['memory_utf8'].encode('utf-8')
    need(len(data) <= 4096 and '\x00' not in cell['memory_utf8'] and digest(data) == cell['memory_sha256'], 'm2_memory_bytes')
    return cell['evidence_on'], data


def authorization(value, *, live=True):
    need(isinstance(value, dict) and value.get('version') in AUTHORIZATION_PROFILES
         and valid_policy(value.get('policy')), 'm2_authorization_policy')
    need(set(value) == {'version','profile','policy','authority_version','authority_sha256','candidate',
                       'price_sha256','plan_sha256','m1_admission_sha256','credential_path','owner','task_id',
                       'synthetic','owner_approved','cells','campaign_paths','calendar','expires_at','stage_ledger'},
         'm2_authorization_fields')
    expected = AUTHORIZATION_PROFILES[value['version']]
    need((value['profile'], value['authority_version'], value['policy']['version']) == expected,
         'm2_authority_or_private_assignment')
    need(value.get('credential_path') == DIRECT_CREDENTIAL and
         all(isinstance(value.get(k), str) and re.fullmatch('[0-9a-f]{64}', value[k])
             for k in ('candidate', 'price_sha256', 'plan_sha256', 'authority_sha256', 'm1_admission_sha256')),
         'm2_authorization_binding')
    need(value.get('owner') == 'amulya' and value.get('task_id') and type(value.get('synthetic')) is bool,
         'm2_authorization_identity')
    cells = value.get('cells', [])
    need(len(cells) == 12 and len({c['namespace'] for c in cells}) == 12 and
         len({c['cell_id'] for c in cells}) == 12 and
         all(set(c) == {'namespace', 'cell_id', 'evidence_on', 'memory_utf8', 'memory_sha256'} and
             re.fullmatch('reliops-p4-[0-9a-f]{20}', c['namespace']) and
             re.fullmatch('[0-9a-f]{64}', c['cell_id']) and type(c['evidence_on']) is bool and
             isinstance(c['memory_utf8'], str) for c in cells), 'm2_sanitized_cells')
    campaigns = value.get('campaign_paths', [])
    need(len(campaigns) == len(set(campaigns)) == value['policy']['campaigns_per_batch'] and all(isinstance(p, str) and p.startswith('/') for p in campaigns),
         'm2_campaign_paths')
    for slot in range(1, 13):
        treatment(value, slot)
    c = calendar_contract(value.get('calendar'))
    if value['version']=='m2-submission-authorization-v2':
        from .shared_a_calendar import M2_SUCCESSOR_CALENDAR
        need(c == M2_SUCCESSOR_CALENDAR, 'm2_successor_calendar')
    if value['version']=='m2-doc-submission-authorization-v1':
        from .shared_a_calendar import M2_DOC_CALENDAR
        need(c==M2_DOC_CALENDAR,'m2_doc_calendar')
    if value['version']=='m2-doc-recovery-submission-authorization-v1':
        from .shared_a_calendar import M2_RECOVERY_CALENDAR
        need(c==M2_RECOVERY_CALENDAR,'m2_recovery_calendar')
    if value['version'] == COMPLETION_APPROVAL:
        from .shared_a_calendar import M2_COMPLETION_CALENDAR
        need(c == M2_COMPLETION_CALENDAR and value['task_id'] == COMPLETION_TASK_ID
             and value['policy'] == DOC_POLICY, 'm2_completion_approval_binding')
    need(epoch(value['expires_at']) <= epoch(c['closeout_before']), 'm2_calendar')
    if live:
        need(value['synthetic'] is False and value.get('owner_approved') is True and future(value['expires_at']),
             'm2_live_authority')
        remaining(c, 'normal')
    return value


def dispatch_seconds(approval, prices, purpose, seconds, *, now=None):
    import time
    authorization(approval); price(prices)
    now = time.time() if now is None else now
    bound = min(remaining(approval['calendar'], 'provider-readiness' if purpose == 'preflight' else 'normal', now=now),
                epoch(approval['expires_at']) - now, epoch(prices['valid_until']) - now)
    need(type(seconds) in (int, float) and 0 < seconds <= 45 and seconds <= bound, 'm2_dispatch_expiry')
    return seconds
