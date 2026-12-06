#!/usr/bin/env python3
"""Offline budget gate or post-handoff pre-Azure gate; no network or key reads."""
import argparse
import json
from pathlib import Path
from reliops.agent.accounting import Ledger, charge_bound, workload_estimate
from reliops.agent.authorization import read
from reliops.agent.direct_pricing import verify
from reliops.agent.direct_profile import PROFILE, request
from reliops.agent.direct_accounting import DirectLedger
from reliops.environment.p6_campaign import Supervisor, PAIR_SECONDS
from reliops.gateway.contract import decode, digest


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true')
    for name in ('readiness','ledger','plan'):p.add_argument('--'+name,type=Path)
    for name in ('candidate','price-hash'):p.add_argument('--'+name)
    a=p.parse_args()
    inventory=decode((Path(__file__).resolve().parents[2]/'configs/p6/openai-prices-2026-11-03.json').read_bytes())
    price=verify(inventory)
    result={'profile':PROFILE,'public_provider_budget_ready':True,'price':price,
            'price_sha256':digest(price),'local_estimate':workload_estimate(request([]),direct=True),
            'actual_input_hard_ceiling':False,'pair_seconds':PAIR_SECONDS,
            'credential_ready':False,'live_ready':False}
    if a.live:
        read(a.readiness,a.candidate,a.price_hash)
        if digest(price)!=a.price_hash:raise ValueError('price_snapshot_changed')
        plan=decode(a.plan.read_bytes())
        Supervisor(plan['namespaces'])
        if plan.get('p6_pair_seconds')!=PAIR_SECONDS:raise ValueError('time_reservation_unfrozen')
        ledger=DirectLedger(a.ledger)
        try:
            ledger.policy()
            if ledger.pending() or not any(e['event']=='direct_readiness' and e['passed'] and e['candidate']==a.candidate for e in ledger.events):
                raise ValueError('same_candidate_direct_readiness_required')
        finally:ledger.close()
        result.update(credential_ready=True,live_ready=True)
    print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
