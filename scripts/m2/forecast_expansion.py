"""Conditional original-study arithmetic after the incomplete M2-DOC closeout.

Uses public, verified-ledger summaries. No cloud query, price refresh, authority
or scenario admission occurs. Historical M2 supplies a reference rate because
M2-DOC has no admitted cohort; that rate is not an expansion-throughput claim.
"""
import argparse
from decimal import Decimal
from pathlib import Path
from reliops.evaluation.m2_analysis import load, need, sha, write_json

ROOT = Path(__file__).resolve().parents[2]


def calculate(closeout, historical, admission, saved_forecast):
    need(closeout['status'] == 'retired_incomplete' and closeout['admitted_episodes'] == 0
         and closeout['remaining_executable_authority'] == 0, 'incomplete retired stage required')
    account = closeout['accounting']
    need(account['unresolved_native_holds'] == 0 and account['unmeasured_full_reservation_seconds'] == 9000,
         'settled requests and full interruption reservation required')
    azure = Decimal(str(account['forecast_after_unused_reservation_retirement']['aggregate_bound_usd']))
    model = Decimal(account['cumulative_model_usd'])
    per_start = Decimal(saved_forecast['per_future_start_reservation_usd'])
    per_request = Decimal(saved_forecast['per_native_request_reservation_usd'])
    running = sum((Decimal(str(s['running_seconds'])) for c in historical['campaigns']
                   for s in c['settlements']), Decimal(0)) / 3600
    need(len(admission['cycles']) == 6 and admission['model_requests'] == 0
         and all(c['campaign_admitted'] and c['verified_recovery'] and c['support'] == 'supported'
                 for c in admission['cycles']), 'historical admission reference differs')
    admission_hours = Decimal(str(admission['settled_running_seconds'])) / 3600
    # Existing two-node normal/fallback basis: 2.5 reserved hours per startup.
    hourly = per_start / Decimal('2.5')
    old_options = {o['repeats']: o for o in saved_forecast['options']}
    options = []
    for repeats in (2, 3):
        episodes = 20 * 6 * repeats
        campaigns = episodes // 4
        slots = episodes * 32 + campaigns * 2
        options.append({
            'repeats': repeats, 'episodes': episodes, 'selected': False,
            'held_out_targets_required': 20, 'admitted_held_out_targets': 0,
            'additional_definitions_required': [26, 36], 'minimum_passing_admission_cycles': [78, 108],
            'source_assignment_entries_required': 40,
            'conditional_main_campaigns_at_historical_four_cells': campaigns,
            'main_full_startup_reservation_usd': str(campaigns * per_start),
            'project_azure_if_all_main_startups_reserved_together': str(azure + campaigns * per_start),
            'conditional_admission_campaigns_at_six_cycles': [13, 18],
            'conditional_admission_full_startup_reservations_usd': [str(per_start * n) for n in (13, 18)],
            'new_common_tool_control_episodes_if_tools_change': 12,
            'new_common_tool_control_full_startup_reservation_usd': str(3 * per_start),
            'listed_main_admission_control_startup_slots': [campaigns + 16, campaigns + 21],
            'listed_components_azure_if_all_startups_reserved_together':
                [str(azure + per_start * (campaigns + n)) for n in (16, 21)],
            'main_native_request_slots': slots, 'all_main_native_slots_maximum_usd': str(slots * per_request),
            'all_native_slots_are_not_simultaneously_required_holds': True,
            'conditional_main_running_hours_at_historical_m2_rate': str(running * episodes / 12),
            'conditional_main_campaign_to_audit_hours_at_historical_m2_rate':
                old_options[repeats]['conditional_campaign_to_audit_hours'],
            'conditional_main_compute_estimate_usd_at_historical_m2_rate': str(hourly * running * episodes / 12),
            'conditional_main_model_usage_estimate_usd_at_historical_m2_rate':
                old_options[repeats]['conditional_model_usage_estimate_usd'],
            'conditional_admission_running_hours_at_old_routing_rate': [str(admission_hours * n) for n in (13, 18)],
            'conditional_admission_compute_estimate_usd_at_old_routing_rate': [str(admission_hours * hourly * n) for n in (13, 18)],
            'unestimated_source_work_failures_new_mechanisms_and_scope_cost': None,
        })
    return {
        'version': 'post-m2-doc-incomplete-expansion-forecast-v1',
        'scope': 'retain 30–40 validated definitions, twenty held-out targets and 240/360 alternatives',
        'documented_cohort_rate': None, 'historical_reference_only': True,
        'current_azure_bound_usd': str(azure), 'current_model_commitment_usd': str(model),
        'project_combined_bound_usd': str(azure + model), 'billing': None,
        'unmeasured_interruption_reservation_seconds_retained': 9000,
        'retained_costs_counted_once': True, 'historical_commitments_discarded': False,
        'nominal_azure_headroom_usd': str(400 - azure), 'nominal_model_headroom_usd': str(100 - model),
        'per_startup_normal_plus_fallback_reservation_usd': str(per_start),
        'per_native_request_full_reservation_usd': str(per_request),
        'full_startup_reservations_that_fit_nominal_azure_headroom': int((400 - azure) / per_start),
        'price_valid_until': saved_forecast['saved_price_valid_until'], 'future_price_validity_established': False,
        'remaining_execution_authority': 0, 'engineering_hours_conditional': [98, 216],
        'options': options,
        'limitations': 'Two routing targets do not establish new-mechanism readiness or throughput. '
            'Historical no-request behavior is not a guarantee of cheap future episodes. New source work, failures, '
            'admission complexity, tools and schedule waiting are not fully estimated. Unknowns are not zero.',
        'funding_rule': 'Full headroom per native dispatch; release only verified settlements. All-slot model exposure '
            'is a stress case, not mandatory simultaneous funding. Future finite startup tranches may be proposed '
            'separately with unchanged full reservations and aggregate ceilings; none is authorized here.',
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    defaults = {
        'closeout': 'docs/reviews/2026-11-24_M2_DOC_CLOSEOUT_RESULTS.json',
        'historical': 'docs/reviews/2026-11-24_M2_DEVELOPMENT_RESULTS.json',
        'admission': 'docs/reviews/2026-11-23_M1_TARGET_ADMISSION_RESULTS.json',
        'saved_forecast': 'docs/reviews/m2-analysis-20261124/forecast.json',
    }
    for name, path in defaults.items():
        p.add_argument('--' + name.replace('_', '-'), type=Path, default=ROOT / path)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    value = calculate(**{name: load(getattr(a, name)) for name in defaults})
    value['input_sha256'] = {name: sha(getattr(a, name)) for name in defaults}
    write_json(a.output, value)


if __name__ == '__main__':
    main()
