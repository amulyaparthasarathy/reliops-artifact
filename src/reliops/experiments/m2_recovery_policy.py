"""Separate finite November 24 recovery authority; no historical allowance reuse."""
import json
from reliops.memory.verified import checked_bytes
from reliops.experiments.m2_successor_policy import POLICY as BASE, need
from reliops.agent.shared_a_calendar import M2_RECOVERY_CALENDAR as CALENDAR

VERSION = 'm2-doc-recovery-stage-v1'
AUTHORITY = 'm2-doc-recovery-owner-v1'
SUBMISSION = 'a3388739f85ab2f2925f766421f932815fb76afed688f229b2f70cc82e30a00a'
ACCEPTANCE = '0aab042a7172d62b90b2381c21c7e97dd5a8309244850d65f400082250e27213'
POLICY = BASE | {
    'version': VERSION, 'campaigns': 20, 'startups': 20, 'campaigns_per_candidate': 6,
    'lifecycle_campaigns': 8, 'lifecycle_per_candidate': 2,
    'research_campaigns': 16, 'research_per_candidate': 4,
    'repair_intents': 8, 'repair_per_lifecycle_campaign': 1,
    'handoff_windows': 24, 'handoff_reads': 1440,
    'windows_per_version': 6, 'reads_per_version': 360,
    'lifecycle_model_requests': 0, 'lifecycle_evaluated_cells': 0,
    'seconds_per_window': 1500,
}


def authority(reference):
    value = json.loads(checked_bytes(reference))
    receipt = json.loads(checked_bytes(value['receipt']))
    need(value['version'] == AUTHORITY and value['source'] == 'current user submission'
         and value['policy'] == POLICY and value['calendar'] == CALENDAR
         and value['profile'] == 'm2-doc-six-condition-v1'
         and value['experiment'] == 'm2-doc-development-v1'
         and value['lifecycle_route'] == 'ordinary', 'M2 recovery authority differs')
    need(receipt['version'] == 'm2-doc-recovery-owner-receipt-v1' and receipt['verbatim'] is True
         and receipt['received_at'] == CALENDAR['not_before']
         and receipt['message']['sha256'] == SUBMISSION
         and len(checked_bytes(receipt['message'])) == receipt['utf8_bytes'] == 30168,
         'M2 recovery actual submission differs')
    need(value['historical_acceptance']['sha256'] == ACCEPTANCE,
         'M2 recovery historical acceptance substituted')
    acceptance = json.loads(checked_bytes(value['historical_acceptance']))
    need(acceptance['owner_approved'] is True and acceptance['synthetic'] is False
         and acceptance['historical_audit_recertified'] is False, 'M2 recovery accepted scope differs')
    return value


def history(value):
    need(value['version'] == 'm2-doc-recovery-history-v1' and value['authority_retired'] is True
         and value['startups'] == 26 and value['running_seconds'] == 50797.86877322197
         and value['model_usd'] == '6.930105360' and value['azure_usd'] == '338.179574'
         and value['outstanding_model_holds'] == 0 and value['pause_seconds'] == 9000,
         'M2 recovery carried accounting differs')
    for reference in value['anchors'].values():
        checked_bytes(reference)
    accounting = json.loads(checked_bytes(value['anchors']['accounting']))
    need(accounting['task_audit']['cumulative_startups'] == value['startups']
         and accounting['task_audit']['running_seconds'] == value['running_seconds']
         and accounting['cumulative_model_usd'] == value['model_usd']
         and str(accounting['forecast_after_unused_reservation_retirement']['aggregate_bound_usd']) == value['azure_usd'],
         'M2 recovery actual predecessor ledger accounting differs')
    return value


def stage_policy(events, historical=False):
    first = events[0]
    need(first['event'] == 'm2_recovery_authority' and first['policy'] == POLICY,
         'M2 recovery stage binding')
    authority(first['authority']); history(first['predecessor'])
    need(type(historical) is bool and (historical or not any(e['event'] == 'm12_retired' for e in events)),
         'M2 recovery authority retired')
    for index,event in enumerate(events):
        if event['event']=='m2_recovery_resumed':
            from .m2_seven_authority import resume
            resume(event.get('evidence'),events[:index])
    if not historical:
        statuses = [e for e in events if e['event'] in ('m2_recovery_suspended', 'm2_recovery_resumed')]
        need(not statuses or statuses[-1]['event'] == 'm2_recovery_resumed', 'M2 recovery live work suspended')
    return first


def campaign(stage, candidate, path, kind):
    p = stage.policy()['policy']; stage.active(candidate, 'M2')
    need(kind in ('lifecycle', 'research'), 'M2 recovery campaign type')
    campaigns = [e for e in stage.events if e['event'] == 'm12_campaign']
    need(len(campaigns) < 20 and not any(e['campaign'] == str(path) for e in campaigns),
         'M2 recovery combined campaign ceiling/reuse')
    need(sum(e['kind'] == kind for e in campaigns) < p[kind + '_campaigns']
         and sum(e['kind'] == kind and e['candidate'] == candidate for e in campaigns) < p[kind + '_per_candidate'],
         'M2 recovery typed campaign ceiling')
    settled = {e['campaign'] for e in stage.events if e['event'] == 'm12_running_settled'}
    closed = {e['campaign'] for e in stage.events if e['event'] == 'm12_campaign_closed'}
    reconciled = {e['campaign'] for e in stage.events if e['event'] == 'm12_failed_campaign_successor'
                  and e['candidate'] == candidate}
    need(all(e['campaign'] in settled for e in stage.events if e['event'] == 'm12_start')
         and all(e['campaign'] in closed | reconciled for e in campaigns), 'M2 recovery predecessor not closed')
    if kind == 'research':
        lifecycle_admitted(stage, candidate)
        matrices=[e for e in stage.events if e['event']=='m2_recovery_matrix']
        if not any(e['candidate']==candidate for e in matrices):
            need(len(matrices)<4,'recovery matrix allocation ceiling')
            stage.append('m2_recovery_matrix',candidate=candidate,cells=12)
    else:
        need(not any(e['event']=='m12_cell' and e['candidate']==candidate for e in stage.events),
             'same-candidate access recovery only before first evaluated cell')
    return stage.append('m12_campaign', candidate=candidate, campaign=str(path), kind=kind,
                        reservation={'normal_seconds': 7200, 'fallback_seconds': 1800})


def lifecycle_admitted(stage, candidate):
    events = [e for e in stage.events if e['event'] == 'm2_recovery_lifecycle_admitted'
              and e['candidate'] == candidate]
    need(events, 'normal lifecycle admission required before research')
    record = events[-1]
    receipt = json.loads(checked_bytes(record['evidence']))
    need(receipt['candidate'] == candidate and receipt['normal_lifecycle_admitted'] is True
         and receipt['model_requests'] == receipt['evaluated_cells'] == 0
         and receipt['fallback_only'] is False, 'M2 recovery lifecycle receipt differs')
    return record


def research_dispatch(stage, candidate, campaign_path):
    lifecycle_admitted(stage, candidate)
    campaign, = [e for e in stage.events if e['event'] == 'm12_campaign' and e['campaign'] == campaign_path]
    need(campaign['kind'] == 'research', 'lifecycle campaign prohibits every model request')


def window(stage, ordinal, *, now):
    """Prequalification collection is charged without claiming qualification."""
    from reliops.agent.shared_a_calendar import remaining
    stage.policy(); remaining(CALENDAR, 'campaign', now=now)
    need(type(ordinal) is int and 1 <= ordinal <= 4, 'prospective ordinal')
    qualified = [e for e in stage.events if e['event'] == 'm12_qualified']
    need(ordinal <= len(qualified) + 1, 'skipped prospective ordinal')
    windows = [e for e in stage.events if e['event'] == 'm2_recovery_window']
    need(len(windows) < 24 and sum(e['ordinal'] == ordinal for e in windows) < 6,
         'recovery handoff window ceiling')
    need(not windows or now >= windows[-1]['deadline'] or any(
        e['event'] == 'm2_recovery_window_closed' and e['window'] == windows[-1]['window']
        for e in stage.events), 'previous handoff window remains open')
    return stage.append('m2_recovery_window', ordinal=ordinal, window=len(windows)+1,
                        started=now, deadline=now+1500)


def reserve_read(stage, window_id, command, *, now, ordinal=None):
    """Debit before dispatch; failed/uncertain reads are never refunded."""
    from reliops.agent.shared_a_calendar import remaining
    stage.policy(); remaining(CALENDAR, 'audit', now=now)
    if window_id is None:
        qualified = [e for e in stage.events if e['event']=='m12_qualified']
        need(type(ordinal) is int and 1 <= ordinal <= min(4,len(qualified)+1),
             'supplemental read prospective ordinal')
        w = {'ordinal':ordinal}
    else:
        windows = [e for e in stage.events if e['event'] == 'm2_recovery_window' and e['window'] == window_id]
        need(len(windows) == 1, 'unallocated recovery read window')
        w = windows[0]
        need(w['started'] <= now < w['deadline'] and not any(
            e['event'] == 'm2_recovery_window_closed' and e['window'] == window_id for e in stage.events),
            'recovery read window expired/closed')
    reads = [e for e in stage.events if e['event'] == 'm2_recovery_read']
    need(len(reads) < 1440 and sum(e['ordinal'] == w['ordinal'] for e in reads) < 360,
         'recovery scoped read ceiling')
    need(isinstance(command, list) and command and all(isinstance(x, str) for x in command),
         'recovery read command binding')
    return stage.append('m2_recovery_read', ordinal=w['ordinal'], window=window_id,
                        read=len(reads)+1, command=command, reserved_at=now, uncertain=True)


def complete_pass_capacity(stage, ordinal, *, required=60):
    """Two egress requests plus the collector's full 58-command page ceiling."""
    stage.policy()
    need(type(required) is int and required >= 60, 'complete collection reserve')
    reads = [e for e in stage.events if e['event'] == 'm2_recovery_read']
    need(1440-len(reads) >= required and
         360-sum(e['ordinal'] == ordinal for e in reads) >= required,
         'insufficient complete-pass read reserve')
    return required
