"""Reproduce prospective 240/360-episode projections from public development measurements."""
import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import median

from reliops.evaluation.m2_analysis import load, need, sha, write_json

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = ROOT / 'docs/reviews/completion-study-options'
PREVIOUS = 'docs/reviews/development-report-20261125/study-options.json'
RATES = 'configs/p6/development-v3.json'


def calculate(measurements):
    campaigns = measurements['research_campaigns']
    cells = measurements['closed_cells']
    need([c['cell'] for c in cells] == list(range(1, 13))
         and [(r['ordinal'], r['cells']) for r in campaigns] == [(1, 7), (2, 5)]
         and Counter(c['campaign'] for c in cells) == {1: 7, 2: 5}, 'incomplete routing cohort')
    need(all(0 < c['case_through_local_reset_seconds'] and
             0 <= c['actor_active_seconds'] <= min(c['case_through_local_reset_seconds'], 600)
             and 0 < c['evaluated_calls'] <= 32 for c in cells), 'inconsistent measured cell')
    for path in (PREVIOUS, RATES):
        need(sha(ROOT / path) == measurements['historical_public_basis_sha256'][path],
             'historical planning basis changed')
    previous = load(ROOT / PREVIOUS)
    rates = load(ROOT / RATES)['prices_usd_per_million']
    input_rate = Decimal(rates['long_context_cache_write'])
    output_rate = Decimal(rates['long_context_output'])
    full_request = (1_050_000 * input_rate + 4096 * output_rate) / 1_000_000
    tokens = measurements['evaluated_tokens']
    need(tokens['cache_read_within_input'] + tokens['cache_write_within_input'] <= tokens['input']
         and tokens['reasoning_within_output'] <= tokens['output'], 'overlapping token categories')
    native_usage = (tokens['input'] * input_rate + tokens['output'] * output_rate) / 1_000_000
    seconds = sum(Decimal(r['settled_running_seconds']) for r in campaigns)
    gap = Decimal(measurements['seconds_from_first_power_to_second_start'])
    hourly = Decimal('0.72')
    startup = hourly * (7200 + 1800) / 3600
    calls = sum(c['evaluated_calls'] for c in cells)
    cutoff = datetime.fromisoformat('withheld-utc-25')
    stopped = datetime.fromisoformat(measurements['last_original_power_utc'])
    windows = [c['case_through_local_reset_seconds'] for c in cells]
    previous_by_repeats = {r['repeats']: r for r in previous['options']}

    def serial_hours(n):
        return (n * (7200 + 1800 + 1500) + (n - 1) * 1800) / 3600

    alternatives = []
    for repeats in (2, 3):
        episodes = 20 * 6 * repeats
        blocks = episodes // len(cells)
        starts = blocks * len(campaigns)
        hours = seconds * blocks / 3600
        readiness = starts * 2
        native_slots = episodes * 32 + readiness
        all_starts = [starts + admissions + 3 + 2 for admissions in (13, 18)]
        old = previous_by_repeats[repeats]
        alternatives.append({
            'targets': 20, 'conditions': 6, 'repeats': repeats, 'episodes': episodes,
            'starts_at_observed_batching': starts, 'running_hours_at_observed_rate': float(hours),
            'compute_at_measured_running_rate_usd': str(hours * hourly),
            'main_all_startups_reserved_together_usd': str(starts * startup),
            'pr53_azure_plus_all_main_startups_usd': str(Decimal(previous['azure_usd']) + starts * startup),
            'evaluated_calls_at_observed_rate': calls * blocks,
            'evaluated_usage_at_observed_tokens_usd': str(native_usage * blocks),
            'readiness_slots': readiness, 'readiness_full_reservations_usd': str(readiness * full_request),
            'all_main_native_slots': native_slots, 'all_main_native_slots_at_full_usd': str(native_slots * full_request),
            'main_first_start_to_final_power_hours_if_single_off_power_gap_recurs':
                float(hours + (starts - 1) * gap / 3600),
            'main_serial_reservation_envelope_hours': serial_hours(starts),
            'main_admission_control_failure_starts': all_starts,
            'all_listed_starts_full_usd': [str(n * startup) for n in all_starts],
            'all_listed_starts_serial_envelope_hours': [serial_hours(n) for n in all_starts],
            'historical_four_cells_per_start_sensitivity': {
                'starts': old['campaigns_at_original_m2_rate'],
                'all_main_starts_usd': old['main_full_startup_reservations_usd'],
                'main_start_to_audit_hours': old['main_campaign_to_audit_hours_at_original_rate']},
        })
    return {'version': 'm2-doc-development-study-options-v1', 'billing_usd': None, 'design_selected': False,
            'held_out_targets_admitted': 0, 'startup_reservation_usd': str(startup),
            'full_native_request_usd': str(full_request), 'pr53_azure_baseline_usd': previous['azure_usd'],
            'aggregate_running_seconds': str(seconds), 'observed_compute_usage_upper_usd': str(seconds * hourly / 3600),
            'two_full_startup_reservations_usd': str(len(campaigns) * startup),
            'observed_evaluated_calls': calls, 'observed_evaluated_usage_upper_usd': str(native_usage),
            'observed_median_case_seconds': median(windows), 'observed_minmax_case_seconds': [min(windows), max(windows)],
            'hours_at_last_power_to_campaign_cutoff': (cutoff - stopped).total_seconds() / 3600,
            'full_design_alternatives': alternatives,
            'development_case_study': {'targets': 2, 'lineages': 1, 'conditions': 6, 'repeats_per_cohort': 1,
                                       'new_episodes': 0, 'new_calls': 0, 'new_starts': 0, 'new_reservation_usd': '0'}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--measurements', type=Path, default=DIRECTORY / 'measurements.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = calculate(load(args.measurements))
    result['measurements_sha256'] = sha(args.measurements)
    write_json(args.output, result)
