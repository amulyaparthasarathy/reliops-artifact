"""November 23 M2-only authority; retired stages are immutable prerequisites."""
import json
from reliops.memory.verified import checked_bytes
from reliops.agent.shared_a_calendar import M2_SUCCESSOR_CALENDAR as CALENDAR

VERSION = 'm2-successor-stage-v1'
AUTHORITY = 'm2-successor-owner-v1'
SUBMISSION_SHA256 = 'f6468ebd81ecb43cde16dc1e519d18054dd6ee4f8fd9ab2bf46dda0ea74e5b19'
POLICY = {'version': VERSION, 'qualified_versions': 4, 'activations': 4, 'm2_batches': 4,
          'deterministic_cycles': 0, 'cycles_per_target': 0,
          'm2_allocations': 48, 'allocations_per_cell': 4,
          'campaigns_per_candidate': 4, 'campaigns': 16, 'startups': 16,
          'readiness_calls': 32, 'evaluated_calls': 1536, 'native_calls': 1568,
          'readiness_per_campaign': 2, 'calls_per_episode': 32, 'actor_seconds': 600,
          'gateway_requests': 32, 'repair_slots': 3, 'output_tokens': 4096,
          'handoff_windows': 8, 'handoff_reads': 320,
          'azure_usd': '40', 'model_usd': '25', 'combined_usd': '65',
          'aggregate_azure_usd': '400', 'aggregate_model_usd': '100', 'aggregate_usd': '500',
          'provider_retries': 0, 'fallback_models': 0}


def need(ok, message):
    if not ok: raise ValueError(message)


def authority(reference):
    value = json.loads(checked_bytes(reference))
    receipt = json.loads(checked_bytes(value['receipt']))
    need(value['version'] == AUTHORITY and value['source'] == 'current user submission' and
         value['policy'] == POLICY and value['calendar'] == CALENDAR and
         value['lifecycle_route'] == 'ordinary', 'M2 successor authority differs')
    need(receipt['version'] == 'm2-successor-owner-receipt-v1' and receipt['verbatim'] is True and
         receipt['received_at'] == CALENDAR['not_before'] and
         receipt['message']['sha256'] == SUBMISSION_SHA256 and
         len(checked_bytes(receipt['message'])) == receipt['utf8_bytes'] == 25922,
         'M2 successor owner receipt differs')
    return value


def history(value):
    need(value['authority_retired'] is True and value['startups'] == 19 and
         value['running_seconds'] == 29262.338980197906 and value['model_usd'] == '6.571988360' and
         value['old_stage_counts'] == {'qualified':8,'activations':8,'startups':7,'deterministic':15,
                                     'm2_batches':2,'cells':5,'handoff_windows':13,'handoff_reads':259} and
         value['outstanding_model_holds'] == 0, 'M2 successor historical accounting differs')
    for key, expected in {
        'stage_ledger':'55104f70210c153816feaaced35212ce8c6e9fad14c733adb5d6e8ce602ba5d4',
        'retirement':'31a59986ef346341ab300e29f21c9c03942d40f1d273747ce8c7534765ba6b9e',
        'failed_inventory':'453c30699f206697c05b9e930f3e84433dc65f972498131a28c19c22925b452a',
    }.items():
        need(value['anchors'][key]['sha256']==expected, 'M2 successor owner history anchor differs')
    for reference in value['anchors'].values(): checked_bytes(reference)
    return value


def stage_policy(events, historical=False):
    need(type(historical) is bool, 'historical policy flag')
    first = events[0]
    need(first['event'] == 'm2_successor_authority' and first['policy'] == POLICY,
         'M2 successor stage policy')
    authority(first['authority']); history(first['predecessor'])
    need(historical or not any(e['event']=='m12_retired' for e in events), 'M2 successor authority retired')
    return first
