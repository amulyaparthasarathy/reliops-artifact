"""Compare two closed M2-DOC normal lifecycles. The first exporter's sealed read functions are reused."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def summary(stage, phase, production, ordinal, anchor, helpers):
    obj, raw = helpers['obj'], helpers['raw']
    bound, check, chain = helpers['bound'], helpers['check_receipt'], helpers['chain']
    root = stage/phase
    run = root/f'run-{ordinal:02}'
    life = run/'lifecycle-01'
    rd = life/'audit-round-1'
    qpath = root/production/'PREACTIVATION.json'
    require(digest(qpath) == anchor, 'qualification bytes changed')
    q = obj(qpath)
    p = obj(bound(q['plan']))
    bound(q['wheel'])
    bound(p['task_budget']['authority'])
    test = obj(bound(q['test_execution']))
    ids = test['passed'] + test['skipped']
    log = raw(bound(q['test_log'])).decode()
    duration = re.search(r'Ran (\d+) tests in ([0-9.]+)s\s+OK \(skipped=(\d+)\)\s*$', log)
    require(duration and test['tests_run'] == len(ids) == len(set(ids)) == int(duration[1]) and
            len(test['skipped']) == int(duration[3]), 'unique tests or log differ')
    require(q['passed'] and q['source_runtime_closure_verified'] and q['external_operational_dispatches']==0
            and p['candidate']==q['candidate'], 'production candidate mismatch')
    source = obj(bound(q['source']))
    journal = chain(sorted((run/'lifecycle-batch-01').glob('event-*.json')))
    receipt = life/'LIFECYCLE_ADMITTED.json'
    admitted_anchor = ('b9c120f556666d0a1aef3ed1ecc3bbd34b541ad721ea0860f579f65b4479ce22',
                       '889951c4e3ce720ca48c28de54d116e789b31ccf41597686dba47c09bb457015')[ordinal-1]
    require(digest(receipt)==admitted_anchor,'admission bytes changed')
    a = obj(receipt)
    require(raw(receipt) == raw(run/'LIFECYCLE_REPLAY_01.json') and a['candidate']==q['candidate']
            and a['journal_sha256']==journal[-1]['sha256'] and a['normal_lifecycle_admitted']
            and not a['fallback_only'] and a['model_requests']==a['evaluated_cells']==0
            and [e['action'] for e in journal]==['campaign','publication_ready','shutdown','audit_round','audit_result']
            and journal[-1]['data']['status']=='finalized', 'normal admission or independent replay differs')
    shutdown = check(life/'shutdown-prospective.json')
    power = check(life/'power-proof/power.json')
    audit = check(rd/'audit.json')
    require(shutdown['power_sha256']==sha256(helpers['canonical'](power)).hexdigest() and
            shutdown['files']['power-proof/power.json']==digest(life/'power-proof/power.json')
            and audit['power_receipt_sha256']==digest(life/'shutdown-prospective.json')
            and audit['activity']==a['activity'] and audit['activity']['audit_complete'], 'power/audit join')
    for base, cluster, scales in [(rd,'aks-before','vmss'),(life/'power-proof','independent-aks','independent-vmss')]:
        aks, vmss = obj(base/(cluster+'.json')), obj(base/(scales+'.json'))
        require(aks['id'].lower()==power['cluster_id'].lower() and aks['powerState']['code']=='Stopped' and
                aks['provisioningState']=='Succeeded' and len(vmss)==1 and vmss[0]['id'].lower()==power['vmss_id'].lower()
                and vmss[0]['sku']['capacity']==0, 'stopped/zero proof differs')
    require(digest(rd/'audit.json')==journal[-1]['data']['evidence'][str(rd/'audit.json')],'audit result evidence changed')
    rule = p['prospective']['audit']
    pages, native = helpers['native_audit'](rd,audit,rule)
    entry = obj(life/'audit-capacity-before-start.json')
    require(q['audit_policy']==rule and rule['shared_activity_pages']==16 and entry==obj(life/'gate-a.json')['audit_capacity']
            and obj(rd/'completion-policy-reservation.json')['queries_reserved']==0
            and obj(rd/'completion-policy-result.json')['proofs']==[], 'audit policy differs')
    complete = obj(run/'LIFECYCLE_ACCOUNTING_01.json')
    previous = q['accounting']
    start = datetime.fromisoformat(raw(life/'commands/start.start').decode().strip()).timestamp()
    end = power['completed_local']
    settled = complete['running_seconds']-previous['running_seconds']
    require(settled==end-start and complete['cumulative_startups']==previous['cumulative_startups']+1,
            'closed settlement differs from original running interval')
    gate_hashes = {}
    for name, action, verdict in [('startup','start','gate-b.json'),
                                   ('startup-refresh','refresh','prospective-startup/application/gate-b.json')]:
        cmd = obj(life/(name+'.command.json'))
        management = Path(cmd[1])
        require(cmd==['bash',str(management),action] and management.as_posix().endswith('/scripts/p5/management.sh')
                and p['closure'][str(management)]['sha256']==source['files']['scripts/p5/management.sh']['sha256']
                and obj(life/(name+'.exit.json'))==0 and obj(life/verdict)['passed'], 'typed Gate B differs')
        gate_hashes[name] = {'command':digest(life/(name+'.command.json')), 'exit':digest(life/(name+'.exit.json')),
                             'verdict':digest(life/verdict)}
    slot = journal[3]['clock']['wall']
    finalized = journal[4]['clock']['wall']
    collect = obj(rd/'audit-collection-intent.json')['clock']['wall']
    require(rule['slots_seconds'][0]<=slot-end and finalized-end<=rule['deadline_seconds']
            and 0<audit['evaluated']-collect<=rule['collection_seconds'], 'audit clock exceeds policy')
    timing = {'slot_from_power_s':round(slot-end,6), 'collection_through_evaluation_s':round(audit['evaluated']-collect,6),
              'finalization_from_power_s':round(finalized-end,6), 'finalized_utc':helpers['utc'](finalized)}
    parts = ['scripts/p4/preflight.sh','scripts/p4/preflight.py','scripts/p5/management.sh']
    gate = {'commands':gate_hashes,'source_sha256':{k:source['files'][k]['sha256'] for k in parts}}
    if ordinal==2:
        obs = root/'BOTH_GATE_B_PATHS_LIVE.json'
        require(digest(obs)=='981d0ab21470e7fe60e244a187cb70e27fe2c8bc07e92a8270641f042d4c89bb','runtime readback changed')
        seen = obj(obs)
        require(seen['candidate']==p['candidate'] and bound(seen['plan'])==bound(q['plan'])
                and bound(seen['gate_b'])==life/'gate-b.json'
                and bound(seen['normal_gate_exit'])==life/'startup.exit.json'
                and bound(seen['refresh_exit'])==life/'startup-refresh.exit.json'
                and seen['project_runtime_members_checked']==q['project_modules_matched']
                and seen['additional_project_bytecode']==0, 'live Gate B and runtime readback mismatch')
        gate['bytecode_observation'] = {'at_utc':seen['observed_at'], 'additional_files':seen['additional_project_bytecode'],
                                         'runtime_members_checked':seen['project_runtime_members_checked'],'sha256':digest(obs)}
    else:
        inventory = stage/'READINESS_CLOSURE_MISSING_01.json'
        require(digest(inventory)=='a2634f6928cdd8ccd3c97f8d450c9ac8a2af6d32d0adae4ee4f387403236bb2e','old extras inventory differs')
        failed = stage/'failure-01/FAILURE.json'
        require(digest(failed)=='99cbe12429de2b1f01e1fe76ccf80847daeac253ca744987d516f57137f63827','failure changed')
        failure = obj(failed)
        require(bound(failure['extra_runtime_files'])==inventory and bound(failure['normal_lifecycle'])==receipt
                and bound(failure['settlement_accounting'])==run/'LIFECYCLE_ACCOUNTING_01.json'
                and failure['zero_research_campaigns'] and failure['cells']==failure['native_requests']==0
                and obj(bound(failure['failed_result']))['exit_code']!=0,'failed research entry differs')
        extras = obj(inventory)
        require(len(extras)==len({e['rel'] for e in extras})==21 and
                all(digest(stage/'failure-01/generated-caches'/e['rel'])==e['sha256'] for e in extras),
                'archived bytecode members differ')
        gate['bytecode_observation'] = {'archived_additional_files':len(extras),'sha256':digest(inventory),'failed_entry_sha256':digest(failed)}
    hashes = {'plan':q['plan']['sha256'],'authority':p['task_budget']['authority']['sha256'],'wheel':q['wheel']['sha256'],
              'source_freeze':q['source']['sha256'],'preactivation':digest(qpath),'test_execution':q['test_execution']['sha256'],
              'test_log':q['test_log']['sha256'],'admission':digest(receipt),'independent_replay':digest(run/'LIFECYCLE_REPLAY_01.json'),
              'original_power':digest(life/'power-proof/power.json'),'shutdown':digest(life/'shutdown-prospective.json'),
              'settled_accounting':digest(run/'LIFECYCLE_ACCOUNTING_01.json'),'audit_round':digest(rd/'audit.json'),
              'journal_terminal':a['journal_sha256'],'native_command_rows_canonical':sha256(helpers['canonical'](native)).hexdigest()}
    return {'ordinal':ordinal,'candidate_sha256':q['candidate'],'source_commit':source['commit'],
            'passed_unique':len(test['passed']),'skipped_historical':len(test['skipped']),'skipped_tests':sorted(test['skipped']),'suite_seconds':float(duration[2]),
            'normal_lifecycle_admitted':True,'model_requests':0,'evaluated_cells':0,'gate_b':gate,
            'original_power_utc':helpers['utc'](end),'original_settled_seconds':settled,
            'cumulative_startups':complete['cumulative_startups'],'cumulative_running_seconds':complete['running_seconds'],
            'audit':timing | {'entry_pages':entry['entry_pages'],'final_pages':pages,'primary_reads':len(native),
                             'supplemental_queries':0,'shared_page_ceiling':rule['shared_activity_pages']},'sha256':hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',type=Path)
    parser.add_argument('first_exporter',type=Path)
    parser.add_argument('new_output',type=Path)
    args = parser.parse_args()
    require(digest(args.first_exporter)=='7f3077302e04ca2a20d95d8aba54eb93c3e2ff2379f895081fcfa9ce59cfcf46','first exporter changed')
    helpers = runpy.run_path(str(args.first_exporter))
    anchors = [('','production-01c',1,'0b45426df1a2f110c7b897894b1df02dceba5c30d3989a923c90f0ea83b5f2f3'),
               ('prep-ordinal-02','production-02',2,'f154a94f7a3fca3d673bf192d2a01539f62ea2a14797b58a6bd5d16e1db6ec46')]
    rows = [summary(args.stage.resolve(),*entry,helpers) for entry in anchors]
    require(rows[0]['skipped_tests']==rows[1]['skipped_tests'],'historical skip membership changed')
    require(all(r['audit']['primary_reads']==11 and r['audit']['final_pages']==r['audit']['entry_pages'] for r in rows),
            'reported native loads differ')
    args.new_output.mkdir(mode=0o700)
    (args.new_output/'lifecycles.json').write_text(json.dumps({'schema':'m2-doc-completion-normal-lifecycles-v1','rows':rows},sort_keys=True,indent=2)+'\n')
    text = """# Two independently admitted normal lifecycles

Each candidate completed one zero-model normal lifecycle, including independent shutdown, original-power settlement and a complete first-slot audit. These lifecycles allocated zero research cells.

| Candidate | Production tests, passed / skipped | Post-Gate B bytecode | Settled running time | Audit pages, resource / node group | Audit collection | Final audit after original power proof |
| --- | ---: | --- | ---: | --- | ---: | ---: |
"""
    for r in rows:
        audit=r['audit']
        pages=audit['final_pages']
        change=r['gate_b']['bytecode_observation']
        observed = (f"{change['archived_additional_files']} added" if r['ordinal']==1 else
                    f"{change['additional_files']} added across {change['runtime_members_checked']} checked members")
        text += (f"| {r['ordinal']} | {r['passed_unique']} / {r['skipped_historical']} | {observed} | "
                 f"{r['original_settled_seconds']:,.3f} s | {pages['activity']} / {pages['node-activity']} | "
                 f"{audit['collection_through_evaluation_s']:.3f} s | +{audit['finalization_from_power_s']:.3f} s |\n")
    text += f"""
All skips were historical fixtures. The test counts apply separately to each qualification and include repeated coverage across candidates. Both audits used 11 primary reads and zero supplemental queries, with complete activity pagination and independent Succeeded/Stopped and VMSS-zero observations. Both used the frozen 16-page shared ceiling.

Candidate 1's added bytecode appeared during normal startup Gate B. Its subsequent research launcher rejected the changed closure before a research campaign or cell was allocated. Candidate 2's normal and refresh Gate B both exited successfully. The runtime readback at {rows[1]['gate_b']['bytecode_observation']['at_utc']} found 113 project members and zero additional bytecode files.

The original power proofs were dated {rows[0]['original_power_utc']} and {rows[1]['original_power_utc']}, respectively. At the second settlement, cumulative exposure was {rows[1]['cumulative_startups']} startups and {rows[1]['cumulative_running_seconds']:,.3f} running seconds. The audit clock begins at the end of the running interval. [Machine-readable comparison and receipt hashes](lifecycles.json)
"""
    (args.new_output/'README.md').write_text(text)


if __name__=='__main__':
    main()
