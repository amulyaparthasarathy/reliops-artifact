"""Reproduce candidate 01c's dated zero-model lifecycle. Reads closed files only."""
import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re

PLAN = '4fbc9d9d05285eb68cf785641dc2c1d6385b105500b251b3c62741a5f513770c'
SUBMISSION = '54f855a5b658a0ea6b1c52874339b1b7070eda534fd703b59c8b5f83c3ce1f59'


def need(ok, why):
    if not ok:
        raise ValueError(why)


def raw(path):
    need(path.is_file() and not path.is_symlink(), 'missing or linked source')
    return path.read_bytes()


def obj(path):
    return json.loads(raw(path))


def sha(value):
    return hashlib.sha256(value).hexdigest()


def bound(ref):
    path = Path(ref['path'])
    need(sha(raw(path)) == ref['sha256'], 'bound source bytes changed')
    return path


def check_receipt(path):
    receipt = obj(path)
    for rel, expected in receipt['files'].items():
        member = Path(rel)
        need(not member.is_absolute() and '..' not in member.parts and
             sha(raw(path.parent/member)) == expected, 'sealed receipt member differs')
    return receipt


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',',':'), ensure_ascii=True, allow_nan=False).encode()


def chain(paths):
    previous = '0'*64
    events = []
    for i, path in enumerate(paths,1):
        e = obj(path)
        need(e['sequence'] == i and e['previous'] == previous and
             sha(canonical({k:v for k,v in e.items() if k!='sha256'})) == e['sha256'], 'changed journal')
        events.append(e)
        previous = e['sha256']
    return events


def csv_file(path, rows):
    with path.open('x', newline='') as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def native_audit(root, receipt, rule):
    commands = root/'readiness-commands'
    result = []
    pages = {}
    memberships = {}
    for label in ('activity','node-activity'):
        stream = obj(root/(label+'.json'))
        pages[label] = len(stream['pages'])
        need(pages[label] <= rule['pages_per_stream'], 'per-stream audit limit')
        last = None
        for i, page in enumerate(stream['pages']):
            need(page['exit_code'] == 0 and (i == 0 or page['url'] == last), 'incomplete page chain')
            last = page['body'].get('nextLink')
            memberships[f'{label}-{i}'] = (page['body'],page['url'])
        need(not last, 'unterminated page chain')
    expected = set(memberships) | {'aks-before','vmss'}
    starts = {p.name.removesuffix('.dispatch.json') for p in commands.glob('*.dispatch.json')}
    finishes = {p.name.removesuffix('.finish.json') for p in commands.glob('*.finish.json')}
    need(starts == finishes == expected and len(starts) == receipt['calls'], 'native audit membership')
    for label in starts:
        def f(suffix): return commands/(label+suffix)
        command, dispatch, finish = obj(f('.command.json')), obj(f('.dispatch.json')), obj(f('.finish.json'))
        body_bytes = raw(f('.stdout'))
        need(command == dispatch['argv'] and finish['exit_code'] == obj(f('.exit.json')) == 0 and
             dispatch['clock']['boot_id'] == finish['clock']['boot_id'] and
             obj(f('.start.json')) == dispatch['clock']['wall'], 'native command/finish differs')
        if label in memberships:
            expected_body,url = memberships[label]
            need(command[-1] == url, 'wrong native page URL')
            published = 'node-activity' if label.startswith('node-') else 'activity'
        else:
            expected_body = obj(root/(label+'.json'))
            published = label
        need(json.loads(body_bytes) == expected_body, 'native body differs from published data')
        start, end = dispatch['clock']['wall'], finish['clock']['wall']
        need(start <= end and 0 < dispatch['timeout_seconds'] <= rule['command_seconds'], 'native clock or budget')
        result.append({'ordinal':dispatch['ordinal'], 'read':{'activity':'resource_group_activity',
                       'node-activity':'node_group_activity','aks-before':'cluster_state','vmss':'scale_set_state'}[published],
                       'page_number':int(label.rsplit('-',1)[1])+1 if label in memberships else '',
                       'dispatch_utc':utc(start),'finish_utc':utc(end),'elapsed_seconds':round(end-start,6),
                       'command_sha256':sha(raw(f('.command.json'))),'dispatch_sha256':sha(raw(f('.dispatch.json'))),
                       'finish_sha256':sha(raw(f('.finish.json'))),'native_body_sha256':sha(body_bytes)})
    result.sort(key=lambda r:r['ordinal'])
    need([r['ordinal'] for r in result] == list(range(1,len(result)+1)), 'native ordinal gap')
    return pages, result


def build(stage, out):
    out.mkdir(mode=0o700)
    run = stage/'run-01'
    prod = stage/'production-01c'
    life = run/'lifecycle-01'
    audit_root = life/'audit-round-1'
    p = obj(prod/'PLAN.json')
    need(sha(raw(prod/'PLAN.json')) == PLAN, 'different candidate or plan')
    need(sha(raw(prod/'PREACTIVATION.json')) == '0b45426df1a2f110c7b897894b1df02dceba5c30d3989a923c90f0ea83b5f2f3'
         and sha(raw(life/'LIFECYCLE_ADMITTED.json')) == 'b9c120f556666d0a1aef3ed1ecc3bbd34b541ad721ea0860f579f65b4479ce22',
         'dated qualification or admission changed')
    q = obj(prod/'PREACTIVATION.json')
    need(q['plan']['sha256'] == PLAN and bound(q['plan']) == prod/'PLAN.json' and
         q['source_runtime_closure_verified'] and q['passed'] and q['external_operational_dispatches'] == 0,
         'qualification binding')
    authority = obj(bound(p['task_budget']['authority']))
    need(sha(raw(bound(authority['submission']))) == SUBMISSION and
         obj(bound(authority['receipt']))['message_sha256'] == SUBMISSION, 'owner submission changed')
    source = obj(bound(q['source']))
    bound(q['wheel'])
    tests = obj(bound(q['test_execution']))
    all_ids = tests['passed'] + tests['skipped']
    need(len(set(all_ids)) == len(all_ids) == tests['tests_run'] == 195 and
         len(tests['passed']) == 191 and len(tests['skipped']) == 4, 'test outcomes differ')
    log = raw(bound(q['test_log'])).decode()
    match = re.search(r'Ran 195 tests in ([0-9.]+)s\s+OK \(skipped=4\)\s*$',log)
    need(match, 'qualification log differs')
    for test_id in tests['skipped']:
        need(re.search(r'\('+re.escape(test_id)+r"\) \.\.\. skipped ",log), 'skip identity differs')

    # The original campaign and its three immutable task records end here. Later campaigns
    # append other files; they are outside this dated report.
    events = chain(sorted((run/'lifecycle-batch-01').glob('event-*.json')))
    need([e['action'] for e in events] == ['campaign','publication_ready','shutdown','audit_round','audit_result'],
         'unexpected lifecycle event sequence')
    admitted = obj(life/'LIFECYCLE_ADMITTED.json')
    need(admitted == obj(run/'LIFECYCLE_REPLAY_01.json') and admitted['journal_sha256'] == events[-1]['sha256']
         and admitted['candidate'] == q['candidate'] == p['candidate'] and admitted['normal_lifecycle_admitted']
         and not admitted['fallback_only'] and admitted['model_requests'] == admitted['evaluated_cells'] == 0,
         'normal lifecycle independent replay differs')
    task = chain([stage/'task-budget'/f'event-{i:04}.json' for i in (1,2,3)])
    need([e['action'] for e in task] == ['activate','start','settle'] and
         task[0]['data']['production_qualification'] == {'path':str(prod/'PREACTIVATION.json'),'sha256':sha(raw(prod/'PREACTIVATION.json'))}
         and task[1]['data']['campaign'] == task[2]['data']['campaign'] == str(life), 'task settlement route differs')
    power = check_receipt(life/'power-proof/power.json')
    settled = task[-1]['data']
    need(settled['kind'] == 'normal' and settled['proof_sha256'] == sha(raw(life/'power-proof/power.json')) and
         settled['stopped_at'] == power['completed_local'], 'settlement proof changed')
    power_time = settled['stopped_at']
    start_command = datetime.fromisoformat(raw(life/'commands/start.start').decode().strip()).timestamp()
    compute_start = min(start_command,task[1]['data']['reserved_at'])
    need(power_time-compute_start == settled['running_seconds'], 'original-power exposure differs')
    account = obj(run/'LIFECYCLE_ACCOUNTING_01.json')
    need(account['running_seconds'] == p['task_budget']['prior_running_seconds'] + settled['running_seconds']
         and account['additional_startups'] == 1 and account['remaining_startups'] == 19, 'cumulative accounting differs')
    for state_root,names in [(life/'power-proof', ('independent-aks','independent-vmss')),
                             (audit_root, ('aks-before','vmss'))]:
        aks,vmss = [obj(state_root/(name+'.json')) for name in names]
        need(aks['id'].lower() == power['cluster_id'].lower() and aks['powerState']['code']=='Stopped'
             and aks['provisioningState']=='Succeeded' and len(vmss)==1
             and vmss[0]['id'].lower() == power['vmss_id'].lower() and vmss[0]['sku']['capacity']==0,
             'independent power/state proofs differ')
    rule = q['audit_policy']
    need(rule == p['prospective']['audit'] and rule['shared_activity_pages'] == 16, 'audit freeze changed')
    result = check_receipt(audit_root/'audit.json')
    shutdown = check_receipt(life/'shutdown-prospective.json')
    need(shutdown['files']['power-proof/power.json'] == settled['proof_sha256'] and
         shutdown['power_sha256'] == sha(canonical(power)) and shutdown['power_anchor']['wall'] == power_time,
         'normal shutdown omits original power proof')
    need(result['power_receipt_sha256'] == sha(raw(life/'shutdown-prospective.json')) and
         result['candidate'] == admitted['candidate'] and result['activity'] == admitted['activity'] and
         result['activity']['audit_complete'], 'audit admission binding')
    pages, native = native_audit(audit_root,result,rule)
    reserve = obj(life/'audit-capacity-before-start.json')
    need(reserve == obj(life/'gate-a.json')['audit_capacity'], 'Gate A capacity differs')
    entry = {label:len(obj(life/(label+'.json'))['pages']) for label in pages}
    need(entry == reserve['entry_pages'] and sum(entry.values()) + sum(reserve['growth_reserve_pages'].values()) <= 16,
         'entry reserve changed')
    def stream_rows(root, label):
        return sum(len(page['body']['value']) for page in obj(root/(label+'.json'))['pages'])
    entry_records = {k:stream_rows(life,k) for k in pages}
    audit_records = {k:stream_rows(audit_root,k) for k in pages}
    policy = obj(audit_root/'completion-policy-reservation.json')
    policy_result = obj(audit_root/'completion-policy-result.json')
    need(policy['queries_reserved']==0 and policy_result['proofs']==[] and policy_result['required']==[],
         'supplemental Policy demand differs')
    dispatch = obj(run/'lifecycle-orchestration-01/lifecycle-dispatch.json')['at']
    returned = obj(run/'lifecycle-orchestration-01/lifecycle-result.json')
    need(returned['exit_code']==0 and events[-1]['data']['status']=='finalized','normal closeout missing')
    gate_collection = obj(life/'collection.json')
    audit_clock = obj(audit_root/'audit-collection-intent.json')['clock']['wall']
    audit_start = events[3]['clock']['wall']
    audit_grade = result['evaluated']
    audit_result = events[4]['clock']['wall']
    ready = events[1]['clock']['wall']
    stop_intent = obj(life/'stop-intent.json')['observed_local']
    times = [
        ('Launcher dispatch to successful return',dispatch,returned['finished']),
        ('Gate A native collection',gate_collection['started'],gate_collection['finished']),
        ('Campaign clock to startup publication',events[0]['clock']['wall'],ready),
        ('Compute exposure charged at settlement',compute_start,power_time),
        ('Stop intent to independent power proof',stop_intent,power_time),
        ('Power proof to normal settlement recorded',power_time,task[2]['epoch']),
        ('Power proof to first audit slot',power_time,audit_start),
        ('Finite audit collection through evaluation',audit_clock,audit_grade),
        ('Audit slot through finalized journal result',audit_start,audit_result)]
    timeline = [{'interval':name,'start_utc':utc(begin),'finish_utc':utc(end),'elapsed_seconds':round(end-begin,6),
                 'start_seconds_from_launcher':round(begin-dispatch,6),'finish_seconds_from_launcher':round(end-dispatch,6)}
                for name,begin,end in times]
    need(all(r['elapsed_seconds'] >= 0 for r in timeline) and audit_start-power_time >= rule['slots_seconds'][0]
         and audit_result-power_time <= rule['deadline_seconds'] and audit_grade-audit_clock <= rule['collection_seconds'],
         'finite clocks differ')
    hashes = {k:sha(raw(f)) for k,f in [
        ('preactivation',prod/'PREACTIVATION.json'),('test_execution',bound(q['test_execution'])),
        ('test_log',bound(q['test_log'])),('source_freeze',bound(q['source'])),
        ('authority',bound(p['task_budget']['authority'])),('submission',bound(authority['submission'])),
        ('task_activation',stage/'task-budget/event-0001.json'),('task_start',stage/'task-budget/event-0002.json'),
        ('normal_shutdown',life/'shutdown-prospective.json'),('normal_settlement',stage/'task-budget/event-0003.json'),('admitted_lifecycle',life/'LIFECYCLE_ADMITTED.json'),
        ('reproduced_lifecycle',run/'LIFECYCLE_REPLAY_01.json'),('power',life/'power-proof/power.json'),
        ('audit',audit_root/'audit.json'),('prestartup_capacity',life/'audit-capacity-before-start.json'),
        ('accounting',run/'LIFECYCLE_ACCOUNTING_01.json'),('orchestration_dispatch',run/'lifecycle-orchestration-01/lifecycle-dispatch.json'),
        ('orchestration_result',run/'lifecycle-orchestration-01/lifecycle-result.json')]}
    document = {'version':'m2-doc-completion-first-normal-lifecycle-analysis-v1','scope':'through first normal lifecycle only',
        'plan_sha256':PLAN,'candidate_sha256':p['candidate'],'source_commit':source['commit'],'sources':hashes,
        'qualification':{'unique_passes':len(tests['passed']),'historical_skips':len(tests['skipped']),
                         'skipped_tests':tests['skipped'],'unique_total':tests['tests_run'],'tests_seconds':float(match.group(1)),
                         'closure_files':len(p['closure']),'project_modules':q['project_modules_matched'],
                         'controller_commands':len(obj(bound(q['controller_commands']))),'typed_launchers':len(obj(bound(q['launcher_commands']))),
                         'wheel_sha256':q['wheel']['sha256']},
        'normal_lifecycle':{'admitted':True,'research_cells':0,'native_model_requests':0,'cluster_provisioning':'Succeeded',
                            'power':'Stopped','scale_set_capacity':0,'original_power_proof_utc':utc(power_time),
                            'finalized_audit_utc':utc(audit_result),'complete_activity_proof':True,
                            'later_research_matrix_assessed':False},
        'accounting':{'cumulative_startups':account['cumulative_startups'],'additional_startups':1,'reserved_startups_remaining':19,
                      'normal_settled_seconds':settled['running_seconds'],'cumulative_running_seconds':account['running_seconds'],
                      'model_usd_for_this_lifecycle':'0','full_startup_reservation_usd':'1.80',
                      'remaining_startup_reservations_usd':str(Decimal('1.80')*account['remaining_startups']),
                      'planning_compute_at_0_72_per_hour_usd':str((Decimal(str(settled['running_seconds']))*Decimal('0.72')/3600).quantize(Decimal('0.000001'))),
                      'billing_usd':None},
        'audit_capacity':{'shared_page_limit':16,'maximum_per_stream':15,'per_stream_growth_reserve':reserve['growth_reserve_pages'],
                         'entry_rows':entry_records,'audit_rows':audit_records,
                         'observed_row_growth':{k:audit_records[k]-entry_records[k] for k in pages},
                         'entry_pages':entry,'audit_pages':pages,'observed_growth':{k:pages[k]-entry[k] for k in pages},
                         'shared_pages_free_at_entry':16-sum(entry.values()),'remaining_after_growth_reserve':16-sum(entry.values())-sum(reserve['growth_reserve_pages'].values()),
                         'scheduled_seconds':reserve['schedule_seconds'],'collection_limit_seconds':rule['collection_seconds'],
                         'collection_seconds_through_evaluation':round(audit_grade-audit_clock,6),
                         'longest_native_read_seconds':max(r['elapsed_seconds'] for r in native),'native_command_limit_seconds':rule['command_seconds'],
                         'primary_reads':len(native),'primary_ceiling_this_round':rule['reads_per_round'],
                         'supplemental_reserved_and_dispatched':0,'rounds_used':1,'slot_seconds_from_power':round(audit_start-power_time,6),
                         'deadline_seconds_from_power':rule['deadline_seconds'],'elapsed_to_result_from_power_seconds':round(audit_result-power_time,6),
                         'future_page_growth_guaranteed':False},
        'journal_terminal_sha256':admitted['journal_sha256'],'intervals_overlap':True}
    write_report(out/'README.md', document, timeline)
    csv_file(out/'native-audit.csv',native)
    csv_file(out/'intervals.csv',timeline)
    (out/'lifecycle.json').write_text(json.dumps(document,sort_keys=True,indent=2)+'\n')


def write_report(path, d, timeline):
    qualification = d['qualification']
    lifecycle = d['normal_lifecycle']
    accounting = d['accounting']
    audit = d['audit_capacity']
    native = audit['primary_reads']
    text = f"""# First normal lifecycle of the M2-DOC completion stage

The frozen candidate passed production qualification and completed one independently admitted zero-model lifecycle on November 25–26, 2026 UTC. It allocated zero research cells. The results below cover that lifecycle through its first finite audit.

| Evidence | Measured result |
| --- | --- |
| Production qualification | {qualification['unique_passes']} unique tests passed and {qualification['historical_skips']} historical fixture tests skipped in {qualification['tests_seconds']:.3f} s. |
| Production bindings | {qualification['project_modules']} installed project modules, {qualification['closure_files']:,} executable-closure files, {qualification['controller_commands']} generated controller commands and {qualification['typed_launchers']} typed launchers. |
| Original power proof | AKS Succeeded/Stopped and VMSS capacity zero at {lifecycle['original_power_proof_utc']}. |
| Normal audit | Both complete fixed-history activity streams and independent AKS/VMSS state. Finalized {lifecycle['finalized_audit_utc']}, {audit['elapsed_to_result_from_power_seconds']:.3f} s after the power proof. |
| Accounting | One startup, {accounting['normal_settled_seconds']:.3f} running seconds, zero model requests. Cumulative balance at settlement was {accounting['cumulative_startups']} startups and {accounting['cumulative_running_seconds']:,.3f} running seconds. |
| Planning exposure | The startup held ${accounting['full_startup_reservation_usd']} for the full interruption window. Settled compute estimates ${accounting['planning_compute_at_0_72_per_hour_usd']} at $0.72/hour. The {accounting['reserved_startups_remaining']} other reservations then held ${accounting['remaining_startup_reservations_usd']}. Actual cloud billing is unknown. |

## Audit capacity on this lifecycle

| Activity stream | Entry pages | Audit pages | Growth reserved before startup | Entry rows | Audit rows |
| --- | ---: | ---: | ---: | ---: | ---: |
"""
    for stream, title in [('activity','Resource group'),('node-activity','Node resource group')]:
        text += (f"| {title} | {audit['entry_pages'][stream]} | {audit['audit_pages'][stream]} | "
                 f"{audit['per_stream_growth_reserve'][stream]} pages | {audit['entry_rows'][stream]} | {audit['audit_rows'][stream]} |\n")
    text += f"""
The plan allowed {audit['shared_page_limit']} shared pages and {audit['maximum_per_stream']} in either stream. Entry left {audit['shared_pages_free_at_entry']} shared pages free, including {sum(audit['per_stream_growth_reserve'].values())} reserved for growth. The round used {native}/{audit['primary_ceiling_this_round']} primary reads with zero supplemental queries. Counts compare complete native response rows at each checkpoint. Future page growth remains unknown.

The first slot began {audit['slot_seconds_from_power']:.6f} s after the original power proof. Collection through evaluation took {audit['collection_seconds_through_evaluation']:.3f} s, against a {audit['scheduled_seconds']}-second schedule and a {audit['collection_limit_seconds']}-second collection limit. The longest native read took {audit['longest_native_read_seconds']:.3f} s within its {audit['native_command_limit_seconds']}-second command limit. The first slot finalized before the {audit['deadline_seconds_from_power']}-second absolute deadline.

## Timeline

Each bar uses the same launcher clock. Intervals overlap. The settled running interval ends at the original independent power proof. Settlement recording, the audit wait and subsequent verification have their own clocks.

![Observed lifecycle timeline](lifecycle-timeline.svg)

[Interval table](intervals.csv) · [Native audit command, finish and body hashes](native-audit.csv) · [Qualification, authority, plan, admission and accounting hashes](lifecycle.json)
"""
    path.write_text(text)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',type=Path); p.add_argument('out',type=Path)
    args=p.parse_args(); build(args.stage.resolve(),args.out)
