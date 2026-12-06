"""Versioned shared A bindings. Defaults confer no execution authority."""
from datetime import datetime, timezone
from decimal import Decimal
import re
from .accounting import Blocked
from .direct_profile import MODEL, URL

PROFILE = 'p6-openai-a-p5-v1'
EXPERIMENT = 'shared-a-development-v1'
POLICY = {'version':'shared-a-budget-v1', 'mechanisms':['selector','numeric'],
          'readiness_requests':2, 'episode_requests':32, 'total_requests':66,
          'ceiling_usd':'10.00', 'provider_retries':0, 'actor_seconds':600,
          'gateway_requests':32, 'repair_slots':3}


RESEARCH_POLICY = dict(POLICY, version='shared-a-budget-v2', ceiling_usd='100.00')

def valid_policy(value):
    return value in (POLICY, RESEARCH_POLICY)

def need(value, reason):
    if not value: raise Blocked(reason)


def future(value):
    stamp=datetime.fromisoformat(value)
    return stamp.tzinfo is not None and stamp.astimezone(timezone.utc)>datetime.now(timezone.utc)


def price(value, *, live=True):
    need(isinstance(value,dict) and value.get('version')=='shared-a-price-v1' and
         value.get('profile')==PROFILE and value.get('model')==MODEL and
         value.get('endpoint')==URL and value.get('service_tier')=='default', 'shared_price_binding')
    # The full provider input ceiling, NOT the local UTF-8 workload estimate,
    # bounds money. Rates must cover every cache/context tier and surcharge.
    need(type(value.get('maximum_input_tokens')) is int and value['maximum_input_tokens']>=1050000 and
         value.get('maximum_output_tokens')==4096 and value.get('coverage')=='all-context-cache-tiers-and-fees',
         'shared_price_coverage')
    for key in ('input_upper_usd_per_million','output_upper_usd_per_million'):
        n=Decimal(value[key]); need(n.is_finite() and n>0,'shared_price_rate')
    need(value.get('source') and value.get('reviewed_on') and type(value.get('synthetic')) is bool,'shared_price_provenance')
    if live:
        need(value['synthetic'] is False and value.get('reviewed') is True and
             value['source'].startswith('https://') and isinstance(value.get('source_sha256'),str) and re.fullmatch('[0-9a-f]{64}',value['source_sha256']) and
             future(value['valid_until']),
             'production_price_unresolved')
    return value


def charge(value, inputs=None, outputs=None):
    price(value,live=False)
    inputs=value['maximum_input_tokens'] if inputs is None else inputs
    outputs=value['maximum_output_tokens'] if outputs is None else outputs
    need(type(inputs) is int and 0<=inputs<=value['maximum_input_tokens'] and
         type(outputs) is int and 0<=outputs<=4096,'shared_usage_bound')
    return (Decimal(inputs)*Decimal(value['input_upper_usd_per_million'])+
            Decimal(outputs)*Decimal(value['output_upper_usd_per_million']))/Decimal(1000000)


def authorization(value, *, live=True):
    from reliops.gateway.contract import digest
    need(isinstance(value,dict) and value.get('profile')==PROFILE and valid_policy(value.get('policy')),
         'shared_authorization_policy')
    need(value.get('credential_path')=='/srv/reliops-archive/secrets/openai.env' and
         all(isinstance(value.get(k),str) and re.fullmatch('[0-9a-f]{64}',value[k])
             for k in ('candidate','price_sha256','plan_sha256')), 'shared_authorization_binding')
    need(value.get('task_id') and value.get('owner') and type(value.get('synthetic')) is bool,
         'shared_authorization_identity')
    if value['policy']==RESEARCH_POLICY:
        from .research_accounting import contract
        contract(value['research_budget'])
        need(value['research_budget']['authority_sha256']==value.get('authority_sha256'), 'research_authority_binding')
    if live:
        need(value['synthetic'] is False and value.get('owner_approved') is True and
             value.get('owner_reply')=='ready' and isinstance(value.get('authority_sha256'),str) and re.fullmatch('[0-9a-f]{64}',value['authority_sha256']) and
             future(value['expires_at']),
             'fresh_shared_owner_approval_required')
        from .shared_a_calendar import contract,epoch,remaining
        c=contract(value.get('calendar'))
        need(epoch(value['authority_received_at']) < epoch(c['activation_before']) and
             epoch(value['expires_at'])<=epoch(c['closeout_before']), 'shared_authority_calendar')
        remaining(c,'normal')
    return value


def dispatch_seconds(approval,prices,purpose,seconds,*,now=None):
    """Recheck authority/price immediately before each native dispatch."""
    from .shared_a_calendar import epoch,remaining
    import time
    authorization(approval);price(prices)
    now=time.time() if now is None else now
    phase='provider-readiness' if purpose=='preflight' else 'normal'
    bound=min(remaining(approval['calendar'],phase,now=now),
              epoch(approval['expires_at'])-now,epoch(prices['valid_until'])-now)
    need(type(seconds) in (int,float) and 0<seconds<=45 and seconds<=bound,'shared_dispatch_expiry')
    return seconds
