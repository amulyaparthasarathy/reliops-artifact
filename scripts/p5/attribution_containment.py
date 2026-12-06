"""Prospective transition to bounded stop-only containment, never admission.

Only explicitly bound future plans select this path. Normal and watchdog callers
retain the two host leases and the same campaign stop lock. The fallback clock
is persisted at the first attribution failure and capped by the original clock.
"""
import fcntl
import json
import os
from pathlib import Path

import readiness_policy as p
from m12_plan import bound
from m2_doc_update import plan_binding as historical_plan_binding

def plan_binding(plan):
    from m2_recovery_contract import enabled,plan_binding as recovery_binding
    return recovery_binding(plan) if enabled(plan) else historical_plan_binding(plan)

VERSION = 'm2-doc-attribution-containment-v1'
LEASE_ENV = 'RELIOPS_OPERATION_LEASE_FDS'


def campaign_paths(plan):
    from m2_recovery_contract import enabled,all_campaigns
    return all_campaigns(plan) if enabled(plan) else plan['campaign_paths']


def lease_environment(fds):
    p.need(len(fds) == 2 and len(set(fds)) == 2, 'containment requires both operation leases')
    return {LEASE_ENV: ','.join(str(fd) for fd in fds)}


def inherited_leases(plan):
    """Check possession of the existing host locks, without reading credentials."""
    values = os.environ.get(LEASE_ENV, '').split(',')
    p.need(len(values) == 2 and all(v.isdecimal() for v in values), 'containment inherited leases missing')
    fds = tuple(int(v) for v in values)
    p.need(len(set(fds)) == 2, 'containment duplicate lease descriptor')
    directory = Path(plan['azure_context']['home'])/'.local/state/reliops/azure'
    for fd,name in zip(fds, ('operation.lock','p4-live.lock')):
        actual = os.fstat(fd); expected = (directory/name).stat()
        p.need((actual.st_dev,actual.st_ino) == (expected.st_dev,expected.st_ino)
               and actual.st_uid == os.getuid(), 'containment foreign lease descriptor')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fds


def stop_lock(campaign,fd):
    path=Path(campaign)/'stop.lock'
    actual=os.fstat(fd);expected=path.stat()
    p.need(not path.is_symlink() and (actual.st_dev,actual.st_ino)==(expected.st_dev,expected.st_ino),
           'containment shared stop lock differs')
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)


def contract(plan):
    rule = json.loads(bound(plan['attribution_containment']).read_bytes())
    from m2_recovery_contract import enabled
    selected='m2-doc-recovery-containment-v1' if enabled(plan) else VERSION
    if enabled(plan):
        from reliops.experiments.m2_recovery_policy import authority
        if plan['task_budget']['version']=='m2-doc-completion-task-budget-v1':
            from reliops.experiments.m2_completion_policy import authority
            selected='m2-doc-completion-containment-v1'
        authority(plan['task_budget']['authority'])
        p.need(rule['authority']==plan['task_budget']['authority'],'recovery containment authority differs')
    p.need(rule['version'] == selected and rule['owner_approved'] is True
           and rule['plan_binding'] == plan_binding(plan) and rule['candidate'] == plan['candidate']
           and rule['owner'] == plan['owner'] and rule['seconds'] == 1800
           and rule['campaign_seconds'] == 9000 and rule['maximum_stop_dispatches'] == 1,
           'prospective containment authority absent or changed')
    receipt = json.loads(bound(rule['owner_receipt']).read_bytes())
    if enabled(plan):
        actual=authority(plan['task_budget']['authority'])
        p.need(receipt['submitted_receipt']==actual['receipt'] and receipt['synthetic'] is False,
               'recovery containment must bind actual submitted instruction')
    p.need(receipt['version'] == selected and receipt['owner_approved'] is True
           and receipt['plan_binding'] == plan_binding(plan)
           and receipt['permitted_action'] == 'stop-only-after-attribution-failure',
           'containment exact owner receipt absent')
    return rule


def location(campaign):
    return Path(campaign)/'attribution-stop-only'


def remaining(plan,campaign):
    """Resume only an existing transition, on both original clocks."""
    from recovery_stop import load,clock
    contract(plan);root=location(campaign);transition=load(root/'transition.json')
    anchor=load(Path(campaign)/'clock-anchor.json');now=clock.sample()
    p.need(transition['policy']==plan['attribution_containment']
           and transition['campaign_anchor_sha256']==p.sha((Path(campaign)/'clock-anchor.json').read_bytes())
           and load(root/'clock.json')==transition['clock'], 'containment takeover binding')
    left=min(9000-clock.elapsed(anchor,now),1800-clock.elapsed(transition['clock'],now))
    if 'm12' in plan or 'shared_a' in plan:
        from reliops.agent.shared_a_calendar import plan_remaining
        left=min(left,plan_remaining(plan,'fallback',now=now['wall']))
    p.need(left>120,'containment takeover original proof reserve')
    return left


def observed(plan, campaign):
    """Power proof remains a recovery receipt; no normal receipt is produced."""
    from recovery_stop import verify_power,load,clock
    root = location(campaign)
    if not (root/'power-proof.json').exists(): return None
    contract(plan)
    proof = verify_power(plan, root)
    p.need((root/'binding.json').is_file() and proof['experimental_admission'] is False
           and proof['audit_complete'] is False, 'containment proof scope changed')
    transition=load(root/'transition.json')
    anchor=load(Path(campaign)/'clock-anchor.json')
    p.need(transition['policy']==plan['attribution_containment'] and transition['candidate']==plan['candidate']
           and transition['campaign_anchor_sha256']==p.sha((Path(campaign)/'clock-anchor.json').read_bytes())
           and load(root/'clock.json')==transition['clock']
           and 0<=clock.elapsed(anchor,proof['completed'])<9000,
           'containment proof original campaign/transition binding')
    return proof


def settle_containment(plan, path, campaign):
    """Only recovery accounting; never calls finite audit or admits a batch."""
    if observed(plan,campaign) is None:return False
    from task_budget import state, settle
    root=location(campaign);receipt=root/'power-proof.json'
    def settled():
        existing=state(plan)[0]['settlements'].get(str(campaign))
        if existing:
            p.need(existing['kind']=='recovery' and existing['proof_path']==str(receipt)
                   and existing['proof_sha256']==p.sha(receipt.read_bytes()), 'conflicting containment settlement')
        return existing is not None
    if settled():return True
    try:settle(plan,path,campaign,root,'recovery')
    except ValueError:
        # Parent and watchdog can finish together. The task ledger lock and
        # exact receipt check make their shared settlement idempotent.
        if not settled():raise
    return True


def run_locked(plan, campaign, failure, *, stop_lock_fd):
    """Called with campaign stop.lock held and inherited host leases intact.

    Independent Recovery checks account/operator, exact target, both inventories,
    group ownership and resource locks before any mutation. Attribution failure
    is recorded as failure, not relaxed into a normal shutdown predicate.
    """
    from recovery_stop import Recovery, save, load, clock
    from reliops.agent.shared_a_calendar import plan_remaining
    campaign = Path(campaign)
    contract(plan); inherited_leases(plan);stop_lock(campaign,stop_lock_fd)
    p.need(not (campaign/'CONCURRENCY_BLOCKED').exists(), 'competing owner blocks containment')
    p.need(str(campaign) in campaign_paths(plan), 'containment campaign outside plan')
    path = Path(os.environ['P5_PLAN'])
    p.need(json.loads(path.read_bytes()) == plan, 'containment running plan differs')
    anchor = load(campaign/'clock-anchor.json'); sample = clock.sample()
    p.need(0 <= clock.elapsed(anchor,sample) < 9000-120, 'containment original campaign proof reserve')
    if 'm12' in plan or 'shared_a' in plan:
        p.need(plan_remaining(plan,'fallback',now=sample['wall']) > 120, 'containment absolute proof reserve')
    root = location(campaign); root.mkdir(mode=0o700,exist_ok=True)
    transition = root/'transition.json'
    if not transition.exists():
        save(transition, {'version':VERSION, 'candidate':plan['candidate'],
             'policy':plan['attribution_containment'], 'clock':sample,
             'campaign_anchor_sha256':p.sha((campaign/'clock-anchor.json').read_bytes()),
             'failure_type':type(failure).__name__, 'failure':str(failure),
             'experimental_admission':False,'normal_audit_passed':False})
    prior = load(transition)
    p.need(prior['policy'] == plan['attribution_containment'] and prior['candidate'] == plan['candidate']
           and prior['campaign_anchor_sha256'] == p.sha((campaign/'clock-anchor.json').read_bytes())
           and 0 <= clock.elapsed(prior['clock'],sample) < 1800-120,
           'containment original fallback proof reserve')
    if not (root/'clock.json').exists(): save(root/'clock.json',prior['clock'])
    p.need(load(root/'clock.json') == prior['clock'], 'containment clock restarted')
    authority = {'version':'p5-stop-only-authority-v1','owner_approved':True,
        'plan_sha256':p.sha(path.read_bytes()),'owner':plan['owner'],'root':str(root.absolute()),
        'seconds':1800,'maximum_stop_dispatches':1,'local_exclusivity_verified':True,
        'predecessor':str(campaign),'campaign':str(campaign),
        'campaign_anchor_sha256':prior['campaign_anchor_sha256'],
        'shared_stop_guard':str(campaign),'prospective_policy':plan['attribution_containment']}
    authority_path = root/'authority.json'
    if authority_path.exists(): p.need(load(authority_path) == authority, 'containment authority changed')
    else: save(authority_path,authority)
    if (root/'power-proof.json').exists(): return observed(plan,campaign)
    recovery = Recovery(plan,path,authority_path,root)
    recovery.shared_stop_lock_fd=stop_lock_fd
    recovery.run()
    return observed(plan,campaign)
