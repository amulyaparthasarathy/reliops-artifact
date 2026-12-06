"""P7 submission authority. No literal reply, retired authority or implicit grant."""
import re
from decimal import Decimal
from .p7_protocol import PROFILE, EXPERIMENT
from .shared_a_policy import need, price, charge, future
from .shared_a_calendar import contract as calendar_contract, epoch, remaining

AUTHORITY_SHA256='44c0e132ee42209f8557e01145307bd24ee7fb937415d7bfe567e6668a9728fc'
RECEIPT='withheld-utc-30'
ORDER=(('selector','A'),('selector','B'),('numeric','B'),('numeric','A'))
POLICY={'version':'p7-budget-v1','cells':[list(x) for x in ORDER],
        'batches':3,'attempts_per_batch':4,'stage_attempts':12,'attempts_per_cell':3,
        'campaigns_per_batch':4,'stage_campaigns':12,'startups_per_batch':4,'stage_startups':12,
        'witnesses_per_campaign':1,'witnesses_per_batch':4,'stage_witnesses':12,
        'readiness_requests_per_campaign':2,'readiness_seconds':120,
        'readiness_requests_per_batch':8,'stage_readiness_requests':24,
        'episode_requests':32,'evaluated_requests_per_batch':128,'stage_evaluated_requests':384,
        'total_requests_per_batch':136,'stage_total_requests':408,
        'stage_model_ceiling_usd':'20.00','stage_azure_ceiling_usd':'40.00',
        'stage_combined_ceiling_usd':'60.00','provider_retries':0,
        'actor_seconds':600,'gateway_requests':32,'repair_slots':3,
        'max_output_tokens':4096,'workload_estimate':32768,
        'handoff_windows_per_batch':2,'handoff_reads_per_batch':80,
        'stage_handoff_windows':6,'stage_handoff_reads':240}


def authorization(value, *, live=True):
    need(isinstance(value,dict) and value.get('version')=='p7-submission-authorization-v1' and
         value.get('profile')==PROFILE and value.get('policy')==POLICY,'p7_authorization_policy')
    need('owner_reply' not in value and value.get('authority_sha256')==AUTHORITY_SHA256 and
         value.get('authority_received_at')==RECEIPT,'p7_actual_submission_required')
    need(value.get('credential_path')=='/srv/reliops-archive/secrets/openai.env' and
         all(isinstance(value.get(k),str) and re.fullmatch('[0-9a-f]{64}',value[k])
             for k in ('candidate','price_sha256','plan_sha256','predecessor_sha256')),'p7_authorization_binding')
    need(value.get('owner')=='amulya' and value.get('task_id') and type(value.get('synthetic')) is bool,
         'p7_authorization_identity')
    need(type(value.get('batch')) is int and 1<=value['batch']<=3,'p7_batch')
    cells=value.get('cells',[])
    need(len(cells)==4 and [(x['mechanism'],x['condition']) for x in cells]==list(ORDER) and
         len({x['namespace'] for x in cells})==4 and
         all(re.fullmatch('reliops-p4-[0-9a-f]{20}',x['namespace']) for x in cells),'p7_cells')
    c=calendar_contract(value.get('calendar'))
    need(epoch(value['expires_at'])<=epoch(c['closeout_before']),'p7_calendar')
    if live:
        need(value['synthetic'] is False and value.get('owner_approved') is True and future(value['expires_at']),
             'p7_live_authority')
        remaining(c,'normal')
    return value


def dispatch_seconds(approval,prices,purpose,seconds,*,now=None):
    import time
    authorization(approval);price(prices)
    now=time.time() if now is None else now
    bound=min(remaining(approval['calendar'],'provider-readiness' if purpose=='preflight' else 'normal',now=now),
              epoch(approval['expires_at'])-now,epoch(prices['valid_until'])-now)
    need(type(seconds) in (int,float) and 0<seconds<=45 and seconds<=bound,'p7_dispatch_expiry')
    return seconds
