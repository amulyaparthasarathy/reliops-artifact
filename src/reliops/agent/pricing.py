"""Public route contract, separate from local workload estimation."""
from decimal import Decimal
from reliops.gateway.contract import digest
from .accounting import Blocked, charge_bound, RESERVATION
from .protocol import MODEL


def verify(inventory):
    data = inventory['data']
    endpoints = [e for e in data['endpoints'] if e.get('tag') == 'openai']
    if data['id'] != MODEL or len(endpoints) != 1:
        raise Blocked('standard_endpoint_inventory')
    e = endpoints[0]
    if (e['model_id'] != MODEL or e['provider_name'] != 'OpenAI' or
            e.get('service_tier') not in (None, 'default') or e['status'] != 0 or
            e['context_length'] != 1050000 or e['max_prompt_tokens'] != 922000 or
            e['max_completion_tokens'] < 4096):
        raise Blocked('endpoint_contract_changed')
    prices = e['pricing']
    rates = [prices] + prices.get('overrides', [])
    allowed = {'prompt', 'completion', 'input_cache_read', 'input_cache_write', 'discount', 'web_search', 'overrides', 'min_prompt_tokens'}
    ceilings = {'prompt': '0.0000002', 'completion': '0.00000075',
                'input_cache_read': '0.00000002', 'input_cache_write': '0.00000025'}
    for rate in rates:
        if set(rate)-allowed:
            raise Blocked('unreviewed_charge_field')
        for name, cap in ceilings.items():
            value = Decimal(rate[name])
            if not value.is_finite() or not 0 <= value <= Decimal(cap):
                raise Blocked('endpoint_price_changed')
    bound = charge_bound()
    if bound > RESERVATION:
        raise Blocked('endpoint_charge_exceeds_reservation')
    return {'version': 'p6-price-contract-v2', 'inventory_sha256': digest(inventory),
            'model': MODEL, 'upstream_tag': 'openai', 'service_tier': 'default',
            'endpoint_name': e['name'], 'full_context': 1050000, 'max_prompt_tokens': 922000,
            'maximum_gross_usd': str(bound), 'potential_byok_fraction': '0.05',
            'list_price_bound_usd': str(charge_bound(surcharge=Decimal('0'))),
            'actual_input_hard_limit_guaranteed': False}
