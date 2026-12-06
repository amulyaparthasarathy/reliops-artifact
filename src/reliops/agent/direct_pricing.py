"""Dated token-based estimates, never a verified billing debit or spend gate."""
from decimal import Decimal
from .direct_profile import MODEL, PROFILE, URL
from .accounting import Blocked

RATES={'input':'0.10','cached_input':'0.01','cache_write':'0.125','output':'0.50'}
LONG={'input':'0.20','cached_input':'0.02','cache_write':'0.25','output':'0.75'}


def verify(value):
    if (value.get('profile')!=PROFILE or value.get('model')!=MODEL or value.get('endpoint')!=URL or
        value.get('service_tier')!='default' or value.get('rates_usd_per_million')!=RATES or
        value.get('long_rates_usd_per_million')!=LONG or value.get('long_above_input_tokens')!=272000 or
        value.get('default_cache_lifetime')!='30m' or value.get('reviewed_on')!='2026-11-03' or
        'model_dollar_ceiling' not in value or value['model_dollar_ceiling'] is not None):
        raise Blocked('direct_price_contract_changed')
    return value


def estimate_usage(response, prices):
    verify(prices)
    usage=response.get('usage')
    result={'method':'direct-token-estimate-v3','rates_reviewed_on':prices['reviewed_on'],
            'confirmed_debit':None,'estimate_usd':None,'uncertainty':'missing_usage'}
    if not isinstance(usage,dict):return result
    inp,out,total=[usage.get(k) for k in ('input_tokens','output_tokens','total_tokens')]
    if any(type(n) is not int or n<0 for n in (inp,out,total)) or total!=inp+out:
        return dict(result,uncertainty='missing_or_inconsistent_usage')
    if out>4096:raise Blocked('provider_output_budget_exceeded')
    details=usage.get('input_tokens_details') or {}
    cached,writes=details.get('cached_tokens'),details.get('cache_write_tokens')
    if any(v is not None and (type(v) is not int or not 0<=v<=inp) for v in (cached,writes)):
        return dict(result,uncertainty='inconsistent_cache_usage')
    rates=prices['long_rates_usd_per_million'] if inp>272000 else prices['rates_usd_per_million']
    cached=0 if cached is None else cached
    unknown=writes is None or 'cached_tokens' not in details
    writes=inp-cached if writes is None else writes
    if cached+writes>inp:return dict(result,uncertainty='overlapping_cache_usage')
    regular=inp-cached-writes
    charge=(Decimal(regular)*Decimal(rates['input'])+Decimal(cached)*Decimal(rates['cached_input'])+
            Decimal(writes)*Decimal(rates['cache_write'])+Decimal(out)*Decimal(rates['output']))/1000000
    reasoning=(usage.get('output_tokens_details') or {}).get('reasoning_tokens')
    if reasoning is not None and (type(reasoning) is not int or not 0<=reasoning<=out):
        return dict(result,uncertainty='inconsistent_reasoning_usage')
    return dict(result,estimate_usd=str(charge),input_tokens=inp,output_tokens=out,total_tokens=total,
        cached_tokens=details.get('cached_tokens'),cache_write_tokens=details.get('cache_write_tokens'),
        reasoning_tokens=reasoning,workload_overage=inp>32768,
        uncertainty='cache_split_missing_upper_estimate' if unknown else 'usage_based_estimate_not_billing_debit',
        rate_context='long' if inp>272000 else 'short')
