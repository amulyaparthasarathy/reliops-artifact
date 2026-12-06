"""Exact owner-approved pause recovery, preserving failed historical closeout.

The full original reservation is retained. Current observations never become a
timely historical power proof, an audit receipt or a research admission.
"""
import json
import pathlib
import time
from m12_plan import bound, need, digest
from production_preactivation import ref, save

VERSION = 'm2-doc-pause-successor-v1'
CLASSIFICATION = 'owner_approved_pause_recovery'
KIND = 'm2-doc-full-reservation-v1'
APPROVAL_TEXT_SHA = '3065e5f346939d1ad4e752ca2d4a2bdf38e56180b961ae589cfaf91cb33bf518'
PROPOSAL_SHA = '4c661ad453b5f160a04b58780a0976368bfa5f1d9b8e5355309b80507a06d283'


def approved(reference):
    a = json.loads(bound(reference).read_bytes())
    need(digest(bound(reference).with_suffix('.txt').read_bytes()) == APPROVAL_TEXT_SHA,
         'pause owner submission bytes changed')
    need(a['version'] == 'm2-doc-pause-recovery-owner-v1' and a['source'] == 'current user submission'
         and a['approval'] is True and a['no_additional_allowances'] is True
         and a['received'] == 'withheld-utc-28'
         and a['bytes'] == 95 and a['text_sha256'] == APPROVAL_TEXT_SHA,
         'exact pause-recovery owner approval required')
    proposal = json.loads(bound(a['accepted_proposal']).read_bytes())
    need(a['accepted_proposal']['sha256'] == PROPOSAL_SHA and proposal['approved'] is False
         and not any(proposal['additional_authority'].values()), 'pause proposal changed')
    return a, proposal


def current_evidence(plan, capture, initial):
    """Recompute present state and native-bound lifecycle membership offline."""
    from prospective_io import checked, read, transition
    from recovery_stop import check_aks, target
    import prospective
    root = bound(capture).parent
    receipt = checked(root, 'capture.json')
    need(receipt['full'] and receipt['cached_state_source'] is None, 'full current capture required')
    reader = lambda name: read(root, name)
    state = prospective.current_state(plan, reader, 'Stopped')
    record = json.loads(bound(initial).read_bytes())
    prior_plan = json.loads(bound(record['plan']).read_bytes())
    from m12_successor import batch_state
    last = batch_state(prior_plan)['campaigns'][-1]
    audit_path, = [pathlib.Path(p) for p in last['audit_evidence'] if p.endswith('/audit.json')]
    prior = checked(audit_path.parent, 'audit.json')['activity']['event_hashes']
    return root, receipt, state, prior


def verify_disposition(reference):
    d = json.loads(bound(reference).read_bytes())
    a, proposal = approved(d['authority'])
    need(d['version'] == KIND and d['plan'] == proposal['exact_interrupted_plan']
         and d['reserved_seconds_retained'] == 9000 and d['unused_seconds_released'] == 0
         and d['actual_shutdown_time'] is None and d['historical_proof_passed'] is False
         and d['historical_audit_passed'] is False, 'pause full-reservation disposition')
    p = json.loads(bound(d['plan']).read_bytes())
    need(p['task_budget']['version'] == 'm2-doc-task-budget-v1', 'pause stage scope')
    inventory = json.loads(bound(d['inventory']).read_bytes())
    need(inventory['candidate'] == p['candidate'] and inventory['evaluated_cells'] == 0
         and inventory['owner_interruption'] and not inventory['stage_retired'], 'pause inventory identity')
    for name, item in inventory['files'].items():
        f = pathlib.Path(name)
        need(not f.is_symlink() and f.stat().st_size == item['bytes'] and digest(f.read_bytes()) == item['sha256'],
             'pause evidence changed')
    from m12_successor import batch_state
    batch = batch_state(p)
    need(batch['closed'] and not batch['attempts'] and not batch['witnesses'] and not batch['pending_reset']
         and len(batch['campaigns']) == 1 and d['campaign'] == p['campaign_paths'][0], 'pause zero-cell failed batch')
    c = pathlib.Path(d['campaign']); r = bound(d['stop_authority']).parent / 'pause-stop-only'
    stop_authority = json.loads(bound(d['stop_authority']).read_bytes())
    need(stop_authority['plan_sha256'] == d['plan']['sha256'] and stop_authority['campaign'] == str(c)
         and stop_authority['root'] == str(r), 'pause fallback binding')
    from prospective_io import read, transition
    from recovery_stop import check_aks, target
    need(not (c/'STOP_REQUESTED').exists() and not (c/'stop-intent.json').exists()
         and not (r/'power-proof.json').exists(), 'pause original proof/dispatch differs')
    need(read(r, 'PAUSE_FAILURE')['reason'] == 'recovery deadline/call ceiling', 'pause expiry differs')
    intent = read(r, 'stop-intent')
    need(intent['target'].lower() == target(p).lower() and intent['owner'] == p['owner']
         and intent['authority_sha256'] == d['stop_authority']['sha256'], 'pause native stop intent')
    commands = list((r/'commands').glob('*-stop.command.json'))
    need(len(commands) == 1, 'pause stop dispatch count')
    command = commands[0]; prefix = command.name.removesuffix('.command.json')
    import readiness_policy as policy
    need(json.loads(command.read_bytes()) == ['az','aks','stop','--subscription',p['subscription_id'],
         '-g',policy.GROUPS[0],'-n',policy.CLUSTER,'--no-wait']
         and read(command.parent, prefix+'.result')['exit'] == 0, 'pause stop command/result')
    need(check_aks(p, read(r,'001-startup-state')) == ('Running','Succeeded'), 'pause running observation')
    from m2_doc_successor import verify_record as verify_original
    original_verified = verify_original(p['m2_doc']['engineering_successor'])
    root, capture, state, prior = current_evidence(p, d['capture'], p['m2_doc']['engineering_successor'])
    stop = {'intent':{'action':'stop','candidate':p['candidate'],'owner':p['owner'],
            'cluster_id':intent['target'],'observed_local':intent['clock']['wall']},'state_verified':True}
    import prospective
    activity = prospective.activity(p, lambda name:read(root,name), capture['evaluated'],
                                   transitions=[transition(p,c,'start'),stop], prior=prior)
    need(activity['audit_complete'] and d['observed_stopped_at'] == capture['evaluated'], 'pause present reconciliation')
    # The later observation is still inside the original fully reserved 2.5h.
    # No shutdown completion time or successful original proof is imputed.
    starts = [json.loads(f.read_bytes())['data'] for f in pathlib.Path(p['task_budget']['root']).glob('event-*.json')
              if json.loads(f.read_bytes())['action'] == 'start']
    start, = [x for x in starts if x['campaign'] == str(c)]
    need(0 <= capture['evaluated'] - start['reserved_at'] <= 9000, 'pause observation exceeds retained reserve')
    from reliops.agent.m2_accounting import M2Ledger
    ledger = M2Ledger(p['shared_a']['task_ledger'])
    try:
        calls = [e for e in ledger.events if e['event'] == 'direct_dispatch_intent']
        need(len(calls) == 2 and all(e['purpose'] == 'preflight' for e in calls)
             and not ledger.pending() and ledger.events[-1]['event'] == 'shared_stop', 'pause native history')
    finally: ledger.close()
    return {'disposition':d, 'current_activity':activity, 'current_state':state,
            'retained_predecessor':original_verified,
            'power_verified_at':capture['evaluated'], 'historical_proof_passed':False, 'historical_audit_passed':False}


def record_disposition(reference):
    checked = verify_disposition(reference); d = checked['disposition']
    p = json.loads(bound(d['plan']).read_bytes())
    import task_budget as task
    with task.locked(p):
        state, _ = task.state(p)
        need(d['campaign'] not in state['settlements'], 'pause disposition already recorded')
        task.append(p, 'settle', {'campaign':d['campaign'],'running_seconds':9000,
            'stopped_at':d['observed_stopped_at'],'kind':KIND,'proof_path':reference['path'],
            'proof_sha256':reference['sha256'],'accounting_basis':'full_original_reservation_retained',
            'actual_shutdown_time':None,'historical_proof_passed':False,'historical_audit_passed':False})
        from m12_plan import settle_stage
        settle_stage(p, pathlib.Path(d['campaign']),9000,d['observed_stopped_at'],bound(reference),KIND)


def verify_record(reference):
    r = json.loads(bound(reference).read_bytes())
    need(r['version'] == VERSION and r['classification'] == CLASSIFICATION, 'pause successor version')
    verified = verify_disposition(r['power']); d = verified['disposition']
    need(r['plan'] == d['plan'] and r['inventory'] == d['inventory'] and r['authority'] == d['authority']
         and r['campaign'] == d['campaign'],
         'pause successor disposition differs')
    old = json.loads(bound(r['plan']).read_bytes())
    qualification = json.loads(bound(r['qualification']).read_bytes())
    need(qualification['passed'] and qualification['candidate'] == old['candidate']
         and qualification['plan'] == r['plan'], 'pause original production qualification')
    previous = verified['retained_predecessor']
    original_record = json.loads(bound(r['original_engineering_successor']).read_bytes())
    need(r['original_engineering_successor'] == old['m2_doc']['engineering_successor']
         and r['cleanup'] == original_record['cleanup'] and r['retired_actor'] == original_record['retired_actor'],
         'pause retained cleanup/history differs')
    prefix = json.loads(bound(r['task_prefix']).read_bytes())
    need(prefix['root'] == old['task_budget']['root'] and len(prefix['events']) == 6, 'pause task prefix')
    for item in prefix['events']: bound(item)
    last = json.loads(bound(prefix['events'][-1]).read_bytes())
    need(last['action'] == 'settle' and last['data']['kind'] == KIND and last['epoch'] == prefix['through_epoch'],
         'pause full-reservation prefix')
    from task_budget import state, audit
    task, _ = state(old, at=prefix['through_epoch']); settlement = task['settlements'][r['campaign']]
    need(settlement['proof_sha256'] == r['power']['sha256'] and settlement['running_seconds'] == 9000,
         'pause reservation not retained')
    return {'version':VERSION,'classification':CLASSIFICATION,'previous_candidate':old['candidate'],
            'predecessor_admitted':False,'historical_reset_completed':False,'historical_final_witness_completed':False,
            'failed_audit_recertified':False,'power_verified_at':verified['power_verified_at'],'settlement':settlement,
            'accounting':audit(old,at=prefix['through_epoch']),'cleanup_required':r['cleanup'],
            'allocated_cells':0,'native_requests':2,'current_activity':verified['current_activity'],
            'retained_predecessor':previous,'original_campaign':original_record['campaign'],
            'original_power':original_record['power']}
