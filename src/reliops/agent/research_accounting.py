"""Standing research cash reserve. Full native holds survive every batch exit.

Azure's separately enforced $400 cap plus this $100 cap bound combined cash at
$500. This ledger retains full reservations until independently identified native
usage is durably recorded in the episode ledger. No invoice is inferred.
"""
from decimal import Decimal
from pathlib import Path
from .accounting import Ledger
from .shared_a_policy import need


def contract(value):
    need(value.get('version')=='reliops-research-cash-v1' and
         value.get('combined_ceiling_usd')=='500.00' and
         value.get('azure_ceiling_usd')=='400.00' and
         value.get('model_ceiling_usd')=='100.00' and
         Path(value['ledger']).is_absolute() and len(value['authority_sha256'])==64 and
         len(value['prior_evidence_sha256'])==64, 'research_cash_contract')
    prior=Decimal(value['prior_model_commitment_usd'])
    need(prior.is_finite() and 0<=prior<=100,'research_prior_commitment')
    return value


def bind(value):
    contract(value);ledger=Ledger(value['ledger'])
    try:
        need(not ledger.events,'research_cash_already_bound')
        ledger.append('research_cash_policy',contract=value)
    finally:ledger.close()


def reserve(value,invocation,amount,candidate,batch_ledger,input_hash):
    contract(value);ledger=Ledger(value['ledger'])
    try:
        need(ledger.events and ledger.events[0]['event']=='research_cash_policy' and
             ledger.events[0]['contract']==value,'research_cash_binding')
        rows=ledger.events[1:]
        need(all(e['event'] in ('research_model_hold','research_model_settlement') for e in rows),'research_cash_history')
        need(not any(e['invocation']==invocation for e in rows),'research_invocation_reused')
        need(isinstance(amount,Decimal) and amount.is_finite() and amount>0,'research_reservation')
        settled={e['invocation']:Decimal(e['gross_usd']) for e in rows if e['event']=='research_model_settlement'}
        committed=Decimal(value['prior_model_commitment_usd'])+sum((settled.get(e['invocation'],Decimal(e['reserved_usd'])) for e in rows if e['event']=='research_model_hold'),Decimal(0))
        need(committed+amount<=Decimal(value['model_ceiling_usd']),'research_model_cash_ceiling')
        return ledger.append('research_model_hold',invocation=invocation,reserved_usd=str(amount),
                             candidate=candidate,batch_ledger=batch_ledger,input_sha256=input_hash,
                             commitment_upper_usd=str(committed+amount),billing=None)
    finally:ledger.close()


def settle(value,invocation,amount,batch_ledger,settlement_hash,provider_result_hash):
    """Only called after SharedLedger's identity/usage checks and durable append."""
    contract(value);ledger=Ledger(value['ledger'])
    try:
        need(ledger.events and ledger.events[0]['contract']==value,'research_cash_binding')
        hold,=[e for e in ledger.events if e['event']=='research_model_hold' and e['invocation']==invocation]
        need(not any(e['event']=='research_model_settlement' and e['invocation']==invocation for e in ledger.events),
             'research_already_settled')
        need(hold['batch_ledger']==batch_ledger and isinstance(amount,Decimal) and amount.is_finite() and
             0<=amount<=Decimal(hold['reserved_usd']) and len(settlement_hash)==len(provider_result_hash)==64,
             'research_settlement_binding')
        return ledger.append('research_model_settlement',invocation=invocation,gross_usd=str(amount),
                             batch_ledger=batch_ledger,settlement_sha256=settlement_hash,
                             provider_result_sha256=provider_result_hash,billing=None)
    finally:ledger.close()
