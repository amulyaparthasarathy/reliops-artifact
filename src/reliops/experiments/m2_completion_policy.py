"""November 25 completion stage, rooted in the actual submission and retired evidence."""
import json
from pathlib import Path
from reliops.agent.shared_a_calendar import M2_COMPLETION_CALENDAR as CALENDAR
from reliops.experiments.m2_recovery_policy import POLICY as RECOVERY
from reliops.experiments.m2_successor_policy import need
from reliops.memory.verified import checked_bytes

VERSION = 'm2-doc-completion-stage-v1'
TASK = 'm2-doc-completion-task-budget-v1'
MANAGED = 'm2-doc-completion-managed-lifecycle-v1'
AUTHORITY = 'm2-doc-completion-owner-v1'
SUBMISSION = '54f855a5b658a0ea6b1c52874339b1b7070eda534fd703b59c8b5f83c3ce1f59'
RETIREMENT = 'e156bd95288fea7bf7eb17f888cb7e65cbe79032b5cbcf0edb15f4cc2bb67426'
ACCEPTED = {'eight': '0aab042a7172d62b90b2381c21c7e97dd5a8309244850d65f400082250e27213',
            'seven': 'a6043e334d637321d85919a6e5f22e7fb1ec7e9ba99bf4954ff35d0f01c235ba'}
POLICY = RECOVERY | {'version': VERSION, 'handoff_reads': 1920, 'reads_per_version': 480,
                     'reads_per_window': 80, 'policy_queries': 64, 'policy_queries_per_parent': 16,
                     'policy_pages_per_collection': 2, 'policy_collections_per_intent': 4}


def read(ref):
    return json.loads(checked_bytes(ref))


def authority(ref):
    owner = read(ref)
    need(isinstance(owner, dict) and owner.get('version') == AUTHORITY,
         'completion owner authority version differs')
    receipt = read(owner['receipt'])
    need(receipt['message_sha256'] == owner['submission']['sha256'] == SUBMISSION
         and receipt['received_at'] == CALENDAR['not_before']
         and receipt['role'] == 'user' and receipt['event_type'] == 'response_item'
         and len(checked_bytes(owner['submission'])) == receipt['utf8_bytes'] == 33412,
         'completion submission binding')
    need(owner['policy'] == POLICY and owner['version'] == AUTHORITY and owner['calendar'] == CALENDAR
         and owner['lifecycle_route'] == 'ordinary' and owner['experiment'] == 'm2-doc-development-v1'
         and owner['profile'] == 'm2-doc-six-condition-v1' and owner['source'] == 'current user submission',
         'completion authority differs')
    need(owner['retirement']['sha256'] == RETIREMENT and read(owner['retirement'])['remaining_live_authority'] == 0,
         'completion retired predecessor')
    root = Path(owner['receipt']['path']).parent
    need(Path(ref['path']).parent == root == Path(owner['submission']['path']).parent,
         'completion authority outside submission directory')
    for key, expected in ACCEPTED.items():
        item = owner['acceptances'][key]
        need(item['sha256'] == expected and read(item)['owner_approved'] is True, 'completion exact acceptance differs')
    return owner


def history(value):
    need(value['version'] == 'm2-doc-completion-history-v1' and value['authority_retired'] is True,
         'completion predecessor version')
    retirement = read(value['anchors']['retirement'])
    need(value['anchors']['retirement']['sha256'] == RETIREMENT and
         value['anchors']['plan'] == retirement['plan'] and
         value['anchors']['present'] == retirement['present_closeout'] and
         value['anchors']['stage_ledger']['sha256'] == '19c049caeb44c53483cc7c1a97ac99966f7e307da08873ba4046c68c3edb4a26',
         'completion predecessor evidence differs')
    need(value['startups'] == retirement['task_accounting']['cumulative_startups'] == 31
         and value['running_seconds'] == retirement['task_accounting']['running_seconds']
         and value['model_usd'] == retirement['cumulative_model_usd']
         and value['azure_usd'] == str(retirement['forecast_after_unused_reservation_retirement']['aggregate_bound_usd'])
         and value['outstanding_model_holds'] == retirement['native_holds'] == 0,
         'completion predecessor accounting differs')
    return value


def bind(stage, owner_ref, history_ref, prerequisites):
    need(not stage.events, 'completion ledger already initialized')
    owner = authority(owner_ref)
    prior = history(read(history_ref))
    need(owner['retirement'] == prior['anchors']['retirement'] and
         Path(owner_ref['path']).parent / 'stage.jsonl' == stage.path, 'completion ledger/authority location')
    for item in prior['anchors'].values():
        checked_bytes(item)
    plan = read(prior['anchors']['plan'])
    old = [json.loads(line) for line in checked_bytes(prior['anchors']['stage_ledger']).splitlines()]
    need(old[-1]['event'] == 'm12_retired' and old[0]['prerequisites'] == prerequisites and
         prerequisites['assignments'] == plan['m2']['assignments'] and prerequisites['sources'] == plan['m2']['sources']
         and prerequisites['m1'] == plan['m2']['m1']['admission'], 'completion scientific prerequisites')
    for ref in prerequisites.values():
        checked_bytes(ref)
    return stage.append('m2_completion_authority', authority=owner_ref, history=history_ref,
                        predecessor=prior, policy=POLICY, prerequisites=prerequisites,
                        full_future_startup_reservation_seconds=180000, reserved_azure_usd='36.00')


def stage_policy(events, historical=False):
    first = events[0]
    need(first['policy'] == POLICY and type(historical) is bool, 'completion ledger policy')
    authority(first['authority'])
    need(read(first['history']) == history(first['predecessor']), 'completion history binding')
    if not historical:
        need(not any(e['event'] in ('m12_retired','m2_completion_suspended','m12_m2_admitted') for e in events),
             'completion authority retired, admitted or suspended')
    return first
