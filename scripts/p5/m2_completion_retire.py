"""Independently admit one completed M2-DOC matrix and retire its finite successor."""
import argparse
from collections import Counter
from decimal import Decimal
import json
import os
from pathlib import Path
import tempfile

from m12_plan import ROOT, bound, digest, load, need
from production_preactivation import ref
from reliops.agent.m2_accounting import M2Ledger
from reliops.agent.m2_protocol import ORDER
from reliops.experiments import m2_completion_policy as policy, m2_completion_reads as meter
from reliops.experiments.m12_stage import Stage
from reliops.gateway.contract import encode


def publish_once(path, value):
    """Atomic, exclusive publication. A retry must reproduce identical bytes."""
    raw = encode(value)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.completion-', delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
            try:
                os.link(temp, path)
            except FileExistsError:
                need(not path.is_symlink() and path.is_file() and path.read_bytes() == raw,
                     'different completion evidence already exists')
        finally:
            temp.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_RDONLY|os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return ref(path)


def balances(events):
    """Count every allocation across all candidates, including failed and unresolved work."""
    count = Counter(e['event'] for e in events)
    campaigns = Counter(e['kind'] for e in events if e['event'] == 'm12_campaign')
    holds = [e for e in events if e['event'] == 'm12_model_hold']
    settled = [e for e in events if e['event'] == 'm12_model_settled']
    by_id = {e['invocation']: Decimal(e['usd']) for e in holds}
    paid = {e['invocation']: Decimal(e['usd']) for e in settled}
    need(len(by_id) == len(holds) and len(paid) == len(settled) and paid.keys() <= by_id.keys()
         and all(amount.is_finite() and amount >= 0 for amount in by_id.values())
         and all(amount.is_finite() and 0 <= amount <= by_id[k] for k,amount in paid.items()),
         'native reservation/settlement mismatch')
    categories = Counter(e['purpose'] for e in holds)
    need(set(categories) <= {'readiness','episode'} and set(campaigns) <= {'research','lifecycle'},
         'unrecognized native purpose or campaign')
    used = {'qualified_versions': count['m12_qualified'], 'activations': count['m12_activation'],
            'm2_batches': count['m2_recovery_matrix'], 'm2_allocations': count['m12_cell'],
            'lifecycle_campaigns': campaigns['lifecycle'], 'research_campaigns': campaigns['research'],
            'campaigns': count['m12_campaign'], 'startups': count['m12_start'],
            'repair_intents': count['m2_recovery_access_intent'], 'readiness_calls': categories['readiness'],
            'evaluated_calls': categories['episode'], 'native_calls': len(holds),
            'handoff_windows': count[meter.WINDOW], 'handoff_reads': count[meter.READ],
            'policy_queries': sum(e['event'] == meter.READ and e['kind'] == 'policy' for e in events)}
    unused = {k:policy.POLICY[k]-n for k,n in used.items()}
    need(min(unused.values()) >= 0, 'completion allocation ceiling exceeded')
    pending = sum((by_id[k] for k in by_id.keys()-paid.keys()), Decimal(0))
    actual = sum(paid.values(), Decimal(0))
    need(actual + pending <= Decimal(policy.POLICY['model_usd']), 'completion native cash ceiling exceeded')
    return {'consumed': used, 'unused': unused, 'native_settlements_usd': str(actual),
            'native_holds': len(by_id.keys()-paid.keys()), 'unresolved_native_usd': str(pending),
            'stage_native_bound_usd': str(actual+pending),
            'reads_by_ordinal': dict(Counter(e['ordinal'] for e in events if e['event'] == meter.READ)),
            'window_count_by_ordinal': dict(Counter(e['ordinal'] for e in events if e['event'] == meter.WINDOW))}


def matrix_membership(plan, admission, events):
    candidate = plan['candidate']
    need(admission['candidate'] == candidate and admission['version'] == 'm2-admission-v1'
         and admission['attempts'] == len(ORDER) and admission['data_collection_complete'] is True
         and admission['campaigns_complete'] is True and
         [(o['mechanism'],o['condition']) for o in admission['outcomes']] == list(ORDER),
         'complete ordered independent admission required')
    mine = [e for e in events if e.get('candidate') == candidate]
    matrices = [e for e in mine if e['event'] == 'm2_recovery_matrix']
    research = [e['campaign'] for e in mine if e['event'] == 'm12_campaign' and e['kind'] == 'research']
    need(len(matrices) == 1 and matrices[0]['cells'] == 12 and
         len(research) == len(set(research)) == admission['campaigns'] and 1 <= len(research) <= 4
         and research == plan['campaign_paths'][:len(research)], 'completion matrix allocation mismatch')
    need(sum(e['event'] == 'm12_cell' for e in mine) == 12, 'completion cell allocation mismatch')
    closed = [e for e in mine if e['event'] == 'm12_campaign_closed' and e['campaign'] in research]
    need(len(closed) == len(research) and {e['campaign'] for e in closed} == set(research)
         and all(e['admitted'] is True for e in closed), 'allocated research campaign admission missing')
    for e in closed:
        path = bound(e['evidence'])
        need(path == Path(e['campaign'])/'M2_CAMPAIGN_COMPLETE.json'
             and json.loads(path.read_bytes())['candidate'] == candidate, 'research closeout binding')
    life = [e for e in mine if e['event'] == 'm2_recovery_lifecycle_admitted']
    need(life and all(e['sequence'] < matrices[0]['sequence'] for e in life),
         'normal prior lifecycle missing')
    return life


def verify_native(events):
    """Bind settled amounts to the native result and settlement in the actual batch ledger."""
    records = [e for e in events if e['event'] == 'm12_model_settled']
    for name in sorted({e['batch_ledger'] for e in records}):
        path = Path(name)
        need(path.is_file() and not path.is_symlink(), 'missing native settlement ledger')
        ledger = M2Ledger(path)
        try:
            receipts = {e['sha256']:e for e in ledger.events}
            for item in records:
                if item['batch_ledger'] != name:
                    continue
                paid = receipts[item['settlement_sha256']]
                response = receipts[item['native_sha256']]
                need(paid['event'] == 'shared_settlement' and response['event'] == 'provider_result'
                     and item['invocation'] == paid['invocation'] == response['invocation']
                     and Decimal(item['usd']) == Decimal(paid['gross_usd']), 'native settlement proof differs')
        finally:
            ledger.close()


def mark_admission(stage, candidate, before):
    prior = [e for e in stage.events if e['event'] == 'm12_m2_admitted']
    if prior:
        need(len(prior) == 1 and prior[0]['candidate'] == candidate and
             prior[0]['evidence'] == before, 'another matrix already admitted')
    else:
        stage.policy()
        stage.append('m12_m2_admitted', candidate=candidate, evidence=before)


def retire(path):
    from m2_production import verify_receipt
    from m2_recovery_lifecycle import aggregate as lifecycle
    from operational_handoff import cumulative_forecast
    from task_budget import audit

    path = path.resolve(strict=True)
    plan = json.loads(path.read_bytes())
    need(plan['task_budget']['version'] == policy.TASK, 'completion retirement only')
    program = Path(__file__).resolve()
    need(plan['closure'].get(str(program),{}).get('sha256') == digest(program.read_bytes()),
         'retirement program outside frozen closure')
    base = Path(plan['batch_root']).parent
    need(base.is_dir() and Path(plan['shared_a']['task_ledger']).is_file(), 'missing research batch or model ledger')
    launch = load('completion_closeout_leases',ROOT/'scripts/m2/launch.py')
    aggregate = load('completion_independent_admission',ROOT/'scripts/m2/admit.py').aggregate
    with launch.leases(plan):
        qualified = verify_receipt(plan, path)
        outcome = aggregate(plan['batch_root'], plan['candidate'], plan['owner'], plan)
        stage_path = Path(plan['m12']['stage_ledger'])
        stage = Stage(stage_path)
        try:
            history = stage.policy(historical=True)['predecessor']
            events = list(stage.events)
            life = matrix_membership(plan, outcome, events)
            meter.verify(events)
            if not any(e['event'] == 'm12_m2_admitted' for e in events):
                stage.policy()
        finally:
            stage.close()
        for e in life:
            need(lifecycle(plan, Path(e['campaign'])) == json.loads(bound(e['evidence']).read_bytes()),
                 'independent lifecycle replay differs')
        before = publish_once(base/'M2_ADMISSION_BEFORE_RETIREMENT.json', outcome)
        stage = Stage(stage_path)
        try:
            mark_admission(stage, plan['candidate'], before)
        finally:
            stage.close()
        model = M2Ledger(plan['shared_a']['task_ledger'])
        try:
            past = [e for e in model.events if e['event'] == 'shared_complete']
            if past:
                need(len(past) == 1 and past[0]['evidence'] == before, 'model retirement differs')
            else:
                model.complete(before)
        finally:
            model.close()
        counts = audit(plan)
        balance = balances(events)
        verify_native(events)
        used, unused = balance['consumed'], balance['unused']
        need(counts['additional_startups'] == used['startups'] and counts['remaining_startups'] == unused['startups']
             and counts['cumulative_startups'] == history['startups'] + used['startups'],
             'task and stage startup totals differ')
        reserved = cumulative_forecast(plan, counts['running_seconds'], unused['startups'])
        settled = cumulative_forecast(plan, counts['running_seconds'], 0)
        released = Decimal(str(reserved['aggregate_bound_usd'])) - Decimal(str(settled['aggregate_bound_usd']))
        need(released == Decimal('1.80') * unused['startups'], 'unused startup reservations differ')
        model_bound = Decimal(history['model_usd']) + Decimal(balance['stage_native_bound_usd'])
        combined = Decimal(str(settled['aggregate_bound_usd'])) + model_bound
        report = {'version':'m2-doc-completion-retirement-v1','candidate':plan['candidate'],'plan':ref(path),
                  'qualification':qualified,'admission_before_retirement':before,'status':'retired_admitted',
                  'complete_new_matrix':True,'normal_lifecycles':[e['evidence'] for e in life],
                  'authority':plan['task_budget']['authority'],'predecessor':plan['task_budget']['predecessor'],
                  'consumption':balance,'task_accounting':counts,'forecast_before_retirement':reserved,
                  'forecast_after_retirement':settled,'unused_startup_reservations_retired_usd':str(released),
                  'model_bound_usd':str(model_bound),'combined_bound_usd':str(combined),'billing':None,
                  'remaining_live_authority':0, 'historical_audits_recertified':False}
        retirement = publish_once(stage_path.parent/'RETIREMENT.json', report)
        stage = Stage(stage_path)
        try:
            prior = [e for e in stage.events if e['event'] == 'm12_retired']
            if prior:
                need(len(prior) == 1 and prior[0]['evidence'] == retirement, 'stage retirement differs')
            else:
                stage.append('m12_retired', candidate=plan['candidate'], evidence=retirement,
                             reason='independently admitted complete matrix', unused_execution_authority_retired=True)
        finally:
            stage.close()
        replay = aggregate(plan['batch_root'], plan['candidate'], plan['owner'], plan)
        need(replay == outcome, 'post-retirement admission replay differs')
        after = publish_once(base/'M2_ADMISSION.json', replay)
        return publish_once(base/'M2_RETIREMENT.json', {
            'version':'m2-doc-completion-admitted-replay-v1', 'plan':ref(path), 'admission':after,
            'stage_retirement':retirement,'post_retirement_replay_identical':True,
            'model_and_stage_authority_retired':True,'billing':None})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    print(json.dumps(retire(parser.parse_args().plan), sort_keys=True))
