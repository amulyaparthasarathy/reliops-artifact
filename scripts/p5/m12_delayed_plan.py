"""Opt-in prospective common contract. Historical plans retain old dispatch."""
import json
from m12_plan import bound, digest, need, ROOT
from reliops.environment.delayed_write import VERSION
from reliops.environment.write_retirement import VERSION as RETIREMENT
from reliops.evaluation.delayed_write_recovery import VERSION as RECOVERY


def enabled(plan):
    return 'write_contract' in plan.get('m12',{})


def validate(plan, *, historical_m2=False):
    if plan['task_budget']['version'] in ('m2-doc-recovery-task-budget-v1','m2-doc-completion-task-budget-v1'):
        from m2_recovery_contract import scientific_contract
        return scientific_contract(plan)
    if plan['task_budget']['version']=='m2-doc-task-budget-v1':
        from m2_doc_contract import scientific_contract
        return scientific_contract(plan)
    need(not historical_m2 or 'm2' in plan,'historical policy replay is M2-only')
    if 'terminal_publication_policy' in plan:
        from terminal_publication import VERSION as TERMINAL,PARENT_VERSION
        need(plan['terminal_publication_policy'] in (TERMINAL,PARENT_VERSION),'unknown terminal publication policy')
    if 'handoff_replay_policy' in plan:
        from handoff_replay_scope import VERSION as REPLAY
        from m2_handoff_replay import SCOPE
        need(plan['handoff_replay_policy']==REPLAY or
             (plan['handoff_replay_policy']==SCOPE and
              plan['task_budget']['version']=='m2-successor-task-budget-v1'),
             'unknown handoff replay scope')
    c=plan['m12']['write_contract']
    need(set(c)=={'version','authority','successor','retirement','recovery'} and
         c['version']==VERSION and c['retirement']==RETIREMENT and c['recovery']==RECOVERY,
         'unknown prospective common write contract')
    a=json.loads(bound(c['authority']).read_bytes())
    successor=plan['task_budget']['version']=='m2-successor-task-budget-v1'
    scientific_plan=plan
    if successor:
        record=json.loads(bound(plan['engineering_successor']).read_bytes())
        scientific_plan=json.loads(bound(record['undispatched_plan']).read_bytes())
    need(a['version']=='m12-delayed-write-owner-transcription-v1' and
         a['policy']==scientific_plan['m12']['policy'] and a['calendar']==scientific_plan['m12']['calendar'] and
         a['predecessor_authority']==scientific_plan['task_budget']['authority'],
         'scientific amendment changes cumulative authority')
    record=json.loads(bound(c['successor']).read_bytes())
    retired=record['cycle']
    if 'engineering_successor' in plan:
        engineering=json.loads(bound(plan['engineering_successor']).read_bytes())
        if engineering['version']=='m2-retired-stage-successor-v1':
            from m2_retired_successor import bind_plan
        elif engineering['version']=='m2-terminal-parent-successor-v1':
            from m2_terminal_successor import bind_plan
        elif engineering['version']=='m12-terminal-publication-successor-v1':
            from m12_terminal_successor import bind_plan
        elif engineering['version']=='m12-result-publication-successor-v1':
            from m12_result_successor import bind_plan
        else:
            from m12_engineering_successor import bind_plan
        retired=bind_plan(plan)
    need(record['authority']==c['authority'] and ('m2' in plan or plan.get('m1',{}).get('retired_failed_cycle')==retired),
         'scientific successor/old-access binding differs')
    from m12_scientific_successor import VERSION as SUCCESSOR
    need(record['version']==SUCCESSOR,'scientific successor version required')
    if 'reentry_acknowledgement' in plan:
        from m12_reentry_ack import bind_plan
        manifest=json.loads(bound(plan['managed_lifecycle']['handoff']).read_bytes())
        bind_plan(plan,manifest)
    if 'handoff_budget_amendment' in plan:
        from m12_handoff_amendment import bind_plan
        bind_plan(plan)
    for ref in (c['authority'],c['successor']):
        need(plan['closure'].get(ref['path'],{}).get('sha256')==ref['sha256'],'scientific receipt outside closure')
    for directory in ('scripts/m12','tests/m12'):
        for p in (ROOT/directory).glob('*.py'):
            need(plan['closure'].get(str(p),{}).get('sha256')==digest(p.read_bytes()),'prospective source outside closure')
    for name in ('configs/m12/development-v1.json',
                 'src/reliops/environment/delayed_write.py',
                 'src/reliops/environment/delayed_write_ledger.py',
                 'src/reliops/environment/terminal_store.py',
                 'src/reliops/environment/write_retirement.py',
                 'src/reliops/evaluation/delayed_write_recovery.py',
                 'scripts/p5/m12_scientific_successor.py'):
        p=ROOT/name
        need(plan['closure'].get(str(p),{}).get('sha256')==digest(p.read_bytes()),'prospective schema/grader outside closure')
    from reliops.experiments.m12_stage import Stage
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        stage.policy(historical=historical_m2)
        if successor:
            need(stage.events[0]['prerequisites']['m1']==plan['m2']['m1']['admission'] and
                 stage.events[0]['prerequisites']['assignments']==plan['m2']['assignments'] and
                 stage.events[0]['prerequisites']['sources']==plan['m2']['sources'] and
                 stage.events[0]['prerequisites']['retired_successor']==plan['engineering_successor'],
                 'M2 successor prerequisites differ')
            return c
        revisions=[e for e in stage.events if e['event']=='m12_scientific_revision']
        need(len(revisions)==1 and revisions[0]['authority']==c['authority'] and
             revisions[0]['contract']==VERSION and revisions[0]['prefix_sha256']==revisions[0]['previous'],
             'scientific stage prefix binding')
    finally:stage.close()
    return c


def controller_path(plan):
    return ROOT/('scripts/m12/controller.py' if enabled(plan) else 'scripts/m1/controller.py')


def retired_path(plan):
    return plan['m1']['retired_failed_cycle' if enabled(plan) else 'retired_witness']
