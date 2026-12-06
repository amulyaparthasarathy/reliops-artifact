"""Qualify installed M2 inputs and actual commands before any paid dispatch."""
import argparse
import json
import os
import pathlib
import subprocess
import sys
import time
import zipfile
from decimal import Decimal
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from m12_plan import ROOT,bound,need,digest,load
from production_preactivation import controller_commands,unused_batch_root,ref,save,qualification_clock


def test_selection(modules):
    historical={'test_m2_protocol','test_m12_failed_closeout','test_m1_failed_cycle'}
    return [{'module':name,**ref(ROOT/('tests/analysis' if name=='test_m2_doc' else 'tests/p7' if name in historical else 'tests/m12')/(name+'.py'))}
            for name in modules]


def typed_launchers(plan, path):
    from m2_recovery_contract import all_campaigns, route
    commands = []
    for campaign in all_campaigns(plan):
        kind, batch = route(plan, campaign)
        modes = ('lifecycle',) if kind == 'lifecycle' else ('provider-readiness', 'campaign')
        for mode in modes:
            commands.append({'kind': kind, 'batch': batch, 'argv': [
                plan['python'], '-B', str(ROOT/'scripts/m2/launch.py'), mode, str(path), campaign]})
    need(len(commands) == 10, 'typed launcher path coverage')
    return commands


def completion_tests(output, modules):
    """Use unittest's result events so printed child output cannot masquerade as a passing test."""
    import unittest

    class Result(unittest.TextTestResult):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.passed_ids = []

        def addSuccess(self, test):
            self.passed_ids.append(test.id())
            super().addSuccess(test)

    suite = unittest.defaultTestLoader.loadTestsFromNames(modules)
    result = unittest.TextTestRunner(verbosity=2, resultclass=Result).run(suite)
    if not result.wasSuccessful():
        return 1
    record = {'passed': result.passed_ids, 'skipped': [test.id() for test, _ in result.skipped],
              'tests_run': result.testsRun}
    verify_test_execution(record)
    save(output, record)
    return 0


def verify_test_execution(record):
    passed = record['passed']
    ids = passed + record['skipped']
    need(len(set(ids)) == len(ids) == record['tests_run'], 'duplicate or missing qualification test')
    required = {
        'test_production_selection.ProductionSelection.test_actual_production_suite_loaded_every_declared_file',
        'test_m2_doc_runtime.DocumentedStage.test_actual_plan_has_separate_authority_and_complete_read_reservations',
        'test_m2_recovery_entry.Entry.test_actual_activation_on_disposable_stage',
        'test_completion_production.CompletionProduction.test_actual_installed_plan_and_typed_launchers',
        'test_m2_final_closeout.FinalCloseout.test_actual_old_rejection_and_prospective_full_gate_are_separate',
        'test_m2_completion_history.CompletionEntryHistory.test_real_initial_prefix_and_research_history_once',
        'test_m2_completion_bytecode.CompletionBytecode.test_cold_gate_b_shells_preserve_closure',
        'test_m2_completion_successor.Successor.test_actual_qualified_candidate_entry',
        'test_m2_completion_audit.CompletionAudit.test_real_authority_fresh_growth_timing_and_rejection',
        'test_m2_completion_audit.CompletionAudit.test_both_slots_and_failed_closeout_use_selected_reducer',
        'test_m2_completion_audit.CompletionAudit.test_concrete_delayed_policy_two_pages_reservation_receipts_and_effect_grade',
    }
    need(required <= set(passed), 'concrete production qualification gate skipped or absent')
    need(any(name.startswith('test_m2_completion_audit.') for name in passed)
         and not any(name.startswith('test_m2_completion_audit.') for name in record['skipped']),
         'completion audit path missing or skipped')


def qualify(plan,path,output):
    from m2_plan import validate,validate_bindings,cells
    from task_budget import state,audit
    from handoff_wait import verify_budget
    from managed_lifecycle import handoff
    from trusted_env import build
    from reliops.agent.m2_policy import price,charge,treatment
    from reliops.agent.m2_profiles import protocol
    selected=protocol(plan['shared_a']['profile'])
    request,validate_request=selected.request,selected.validate_request
    from m12_audit import completion
    completing = completion(plan)
    recovery = completing or plan['task_budget']['version'] == 'm2-doc-recovery-task-budget-v1'
    documented = recovery or plan['task_budget']['version'] == 'm2-doc-task-budget-v1'
    if completing:
        from m12_audit import contract as audit_contract
        audit_contract(plan)
        need(plan.get('system_release_snapshot_policy') == 'system-helm-adjacent-snapshot-v1'
             and plan.get('terminal_publication_policy') == 'm2-doc-native-stop-parent-publication-v3',
             'completion snapshot or terminal publication policy differs')
    from reliops.agent.accounting import workload_estimate,Ledger
    from reliops.agent.protocol import CONTROL_FRAME
    from reliops.gateway.contract import encode
    from reliops.agent.shared_a_calendar import plan_remaining,epoch
    from reliops.experiments.m12_stage import Stage
    from reliops.agent.sandbox import command
    need(sys.executable==plan['python'],'M2 qualification interpreter')
    from m2_credential_ack import require_fresh_entry
    require_fresh_entry(plan)
    if documented:
        if recovery:from m2_recovery_contract import previous
        else:from m2_doc_contract import previous
        from m2_doc_history import replay
        old,history=previous(plan)
        if recovery:
            from m2_recovery_history import replay as recovery_replay
            actual=recovery_replay(plan,old,history,output.parent/(output.name+'-original-replay.json'))
        else:
            actual=replay(plan['m2_doc']['historical_source'],history['anchors']['plan'],
                          output.parent/(output.name+'-original-replay.json'))
        need(actual['admission']==json.loads(bound(history['anchors']['admission']).read_bytes()),
             'M2-DOC independent original admission changed')
    validate(plan)
    # validate() already performs every binding check. Keep the historical
    # route intact; the new stage does not replay M1 twice in the same call.
    if not documented and plan['task_budget']['version'] != 'm2-successor-task-budget-v1':validate_bindings(plan)
    orchestration=plan['m2']['orchestration']
    for reference in orchestration.values():
        bound(reference)
        need(plan['closure'].get(reference['path'],{}).get('sha256')==reference['sha256'],
             'M2 orchestration outside executable closure')
    orchestration_evidence=json.loads(bound(orchestration['qualification']).read_bytes())
    need(orchestration_evidence['version']=='m2-serial-orchestration-qualification-v1' and
         orchestration_evidence['passed'] is True and orchestration_evidence['external_dispatches']==0 and
         orchestration_evidence['mode']=='ordinary' and orchestration_evidence['automatic_failure_retries']==0 and
         orchestration_evidence['program']==orchestration['program'] and
         orchestration_evidence['tests']==orchestration['tests'], 'M2 orchestration evidence binding')
    bound(orchestration_evidence['log'])
    need(json.loads(bound(plan['production_qualification']['source_freeze']).read_bytes())['clean'] is True,'M2 clean source freeze')
    counts=audit(plan);current,_=state(plan)
    need(plan['task_activation']==len(current['activations'])+1,'M2 next ordinal')
    if plan['task_budget']['version']=='m2-successor-task-budget-v1' and current['activations']:
        from m2_prestartup_successor import bind_plan,predecessor
        replacement=predecessor(bind_plan(plan))
        need(replacement['previous_candidate']==current['activations'][-1]['candidate'],
             'M2 replacement is not the latest failed activation')
    unused_batch_root(plan['batch_root'])
    need(all(not pathlib.Path(p).exists() for p in plan['campaign_paths']) and
         not pathlib.Path(plan['shared_a']['task_ledger']).exists(),'M2 used execution paths')
    c=plan['shared_a'];prices=price(json.loads(pathlib.Path(c['price_inventory']).read_bytes()))
    approval=json.loads(pathlib.Path(c['readiness']).read_bytes())
    if completing:
        from reliops.agent.m2_policy import authorization, DOC_POLICY
        need(authorization(approval)['policy'] == c['policy'] == DOC_POLICY,
             'completion actor budget changed')
    plan_remaining(plan,'campaign');now=time.time()
    need(min(epoch(approval['expires_at']),epoch(prices['valid_until']))-now>=7200,'M2 full price/authority campaign reserve')
    from m2_handoff_replay import SCOPE,independently_verify
    h=(independently_verify(plan) if plan.get('handoff_replay_policy')==SCOPE else handoff(plan))[1]
    need(now>=h['earliest_successor_entry'],'M2 cold-entry cooldown')
    environment=build(plan,path,output,{'HOME':plan['azure_context']['home'],'AZURE_CONFIG_DIR':plan['azure_context']['path']})
    with patch.dict(os.environ,environment,clear=True):
        load('m2_qualification_supervisor',ROOT/'scripts/m2/supervisor.py').verify_closure(plan)
        commands=controller_commands(plan)
    need(len(commands)==13*c['policy']['campaigns_per_batch'],'M2 generated command/constructor coverage')
    launcher_commands = typed_launchers(plan, path) if recovery else []
    wheel=bound(plan['production_qualification']['wheel']);site=pathlib.Path(plan['python']).parent.parent/'lib/python3.12/site-packages'
    matched=[]
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if name.startswith('reliops/') and name.endswith('.py'):
                need(archive.read(name)==(site/name).read_bytes()==(ROOT/'src'/name).read_bytes(),'M2 source/wheel/install mismatch')
                matched.append(name)
    roles={'actor':command(c['actor_runtime'],'actor'),
           'provider':command(c['provider_runtime'],'provider',credential=c['credential'],profile=c['profile'])}
    need(c['credential'] not in roles['actor'] and roles['provider'].count(c['credential'])==1 and
         '--unshare-net' in roles['actor'] and 'reliops.agent.m2_worker' in roles['provider'],'M2 credential/worker isolation')
    fits=[]
    histories=[([],[])]
    # Saved development histories are used solely as byte-bound workload tests,
    # never as M2 episode history or comparative controls.
    for reference in plan['m2']['fit_histories']:
        events=[json.loads(line) for line in bound(reference).read_bytes().splitlines()]
        for event in events:
            if event['event']=='provider_input':
                history=event['body']['input'];caps=[4096 for item in history if item.get('type')=='reasoning']
                histories.append((history,caps))
    need(len(histories)>1,'M2 actual production history fit evidence required')
    for slot,cell in enumerate(cells(plan),1):
        on,memory=treatment(approval,slot)
        measured=[]
        for history,caps in histories:
            body=request(history,on,memory);validate_request(body,on,memory)
            estimate=workload_estimate(body,caps,direct=True,m2_treatment=(on,memory),m2_estimate_ceiling=c['policy']['workload_estimate'],m2_profile=c['profile'])
            need(len(encode(body))<=CONTROL_FRAME-1024,'M2 actual-input frame')
            measured.append((estimate,len(encode(body))))
        fits.append({'cell_id':cell['cell_id'],'memory_sha256':cell['memory_sha256'],
                     'history_cases':len(histories),'maximum_estimate':max(x[0] for x in measured),
                     'maximum_frame_bytes':max(x[1] for x in measured)})
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        p=stage.policy();settled={e['invocation']:Decimal(e['usd']) for e in stage.events if e['event']=='m12_model_settled'}
        committed=sum((settled.get(e['invocation'],Decimal(e['usd'])) for e in stage.events if e['event']=='m12_model_hold'),Decimal(0))
        need(committed+charge(prices)<=25 and Decimal(p['predecessor']['model_usd'])+committed+charge(prices)<=100,'M2 full native financial hold cannot fit')
    finally:stage.close()
    output.mkdir(mode=0o700);save(output/'controller-commands.json',commands);save(output/'memory-fit.json',fits)
    if recovery:save(output/'launcher-commands.json',launcher_commands)
    qualification_clock(environment,output)
    modules=['test_m2_coordinator','test_m2_flow','test_m2_bindings','test_m2_launcher','test_m2_protocol','test_delayed_write','test_recovery',
             'test_controller','test_native','test_redis','test_reentry','test_m12_failed_closeout','test_m1_failed_cycle',
             'test_retired_replay','test_retirement_wait','test_result_publication','test_handoff_replay_scope',
             'test_production_selection']
    if documented:modules.extend(['test_m2_doc','test_m2_doc_runtime','test_m2_doc_pause'])
    if recovery:modules.extend(['test_m2_recovery_budget','test_m2_recovery_routes','test_m2_recovery_effects','test_m2_recovery_native','test_m2_recovery_access','test_m2_recovery_entry','test_m2_recovery_policy_capture','test_attribution_containment'])
    if plan.get('seven_record_acceptance'):modules.append('test_m2_seven_resume')
    if plan.get('terminal_publication_policy')=='m2-doc-native-stop-parent-publication-v3':
        modules.extend(['test_m2_stop_parent','test_terminal_publication','test_terminal_parent'])
    if plan.get('system_release_snapshot_policy')=='system-helm-adjacent-snapshot-v1':
        modules.append('test_m2_final_closeout')
    if plan.get('m2_doc',{}).get('api_access_rebind'):modules.append('test_m2_doc_access')
    if plan.get('handoff_replay_policy')==SCOPE:
        modules.append('test_m2_historical_replay')
    if 'm2_engineering_replacement' in plan:
        modules.append('test_m2_prestartup_successor')
    if 'engineering_successor' in plan:
        version=json.loads(bound(plan['engineering_successor']).read_bytes())['version']
        if version=='m2-retired-stage-successor-v1':
            modules.extend(['test_terminal_publication','test_terminal_parent','test_campaign_successor',
                            'test_handoff_ordinals','test_m2_retired_successor','test_m2_composed_entry'])
            if 'm2_activity_acknowledgement' in plan:modules.append('test_m2_credential_ack')
        elif version=='m2-terminal-parent-successor-v1':
            modules.extend(['test_terminal_publication','test_terminal_parent','test_m2_successor','test_campaign_successor','test_handoff_ordinals'])
        elif version=='m12-terminal-publication-successor-v1':modules.extend(['test_terminal_publication','test_terminal_successor','test_handoff_ordinals'])
        else:modules.append('test_result_successor' if version=='m12-result-publication-successor-v1' else 'test_engineering_successor')
    if completing:
        modules.extend(['test_completion_production', 'test_m2_completion_audit', 'test_m2_completion_reads',
                        'test_m2_completion_retirement', 'test_m2_completion_history', 'test_m2_completion_bytecode',
                        'test_m2_completion_successor'])
        modules = list(dict.fromkeys(modules))
    selection=output/'test-selection.json';save(selection,test_selection(modules))
    legacy_plan=plan
    if documented:
        legacy_plan=old
    if plan['task_budget']['version']=='m2-successor-task-budget-v1':
        retired=json.loads(bound(plan['engineering_successor']).read_bytes())
        legacy_plan=json.loads(bound(retired['undispatched_plan']).read_bytes())
    if documented:
        retired=json.loads(bound(old['engineering_successor']).read_bytes())
        legacy_plan=json.loads(bound(retired['undispatched_plan']).read_bytes())
    env=environment|{'PYTHONPATH':os.pathsep.join(str(ROOT/p) for p in ('tests/m12','tests/p7','tests/shared_a','tests/analysis','scripts/p5')),
        'PYTHONDONTWRITEBYTECODE':'1','SHARED_A_RUNTIME_ROOT':str(pathlib.Path(plan['python']).parent.parent.parent),
        'M2_QUALIFICATION_PLAN':str(path),
        'M2_QUALIFICATION_TEST_SELECTION':str(selection),
        'M2_COORDINATOR':str(bound(orchestration['program'])),
        'M12_REENTRY_ROOT':str(bound(legacy_plan['handoff_budget_amendment']).parent),
        'M12_SCIENTIFIC_SUCCESSOR':str(bound(plan['m12']['write_contract']['successor']))}
    predecessor=json.loads(bound(plan['m12']['write_contract']['successor']).read_bytes())
    if plan['task_budget']['version']=='m2-successor-task-budget-v1':
        env['M2_RETIRED_SUCCESSOR']=str(bound(plan['engineering_successor']))
        if 'm2_activity_acknowledgement' in plan:
            env['M2_CREDENTIAL_ACK']=str(bound(plan['m2_activity_acknowledgement']))
    if 'engineering_successor' in legacy_plan:
        env['M12_ENGINEERING_SUCCESSOR']=str(bound(legacy_plan['engineering_successor']))
        if json.loads(bound(legacy_plan['engineering_successor']).read_bytes())['version']=='m12-terminal-publication-successor-v1':
            env['M12_TERMINAL_PREDECESSOR']=env['M12_ENGINEERING_SUCCESSOR']
            env['M12_HANDOFF_ORDER_REPRODUCTION']=str(bound(plan['production_qualification']['handoff_window_order_reproduction']))
        elif json.loads(bound(legacy_plan['engineering_successor']).read_bytes())['version']=='m2-terminal-parent-successor-v1':
            env['M2_TERMINAL_SUCCESSOR']=env['M12_ENGINEERING_SUCCESSOR']
            replay=plan['production_qualification']['campaign_guard_reproduction']
            packet=json.loads(bound(replay).read_bytes())
            for reference in [replay,*[packet[k] for k in ('original_stage','stage_prefix','verified','successor',
                                                          'source_failure','source_inventory','program')]]:
                bound(reference)
                need(plan['closure'].get(reference['path'],{}).get('sha256')==reference['sha256'],
                     'M2 campaign guard reproduction outside closure')
            env['M2_CAMPAIGN_FAILURE_RECORD']=str(bound(replay))
            m1=json.loads(bound(plan['m2']['m1']['plan']).read_bytes())
            env['M12_ENGINEERING_SUCCESSOR']=str(bound(m1['engineering_successor']))
            env['M12_TERMINAL_PREDECESSOR']=env['M12_ENGINEERING_SUCCESSOR']
            env['M12_HANDOFF_ORDER_REPRODUCTION']=str(bound(plan['production_qualification']['handoff_window_order_reproduction']))
    if recovery:env['M2_RECOVERY_EVIDENCE']=plan['m2_recovery']['qualification_evidence_root']
    if plan.get('seven_record_acceptance'):
        env['M2_SEVEN_EVIDENCE']=str(bound(plan['seven_record_acceptance']).parent)
    if completing:
        owner_path = bound(plan['task_budget']['authority'])
        env['M2_COMPLETION_EVIDENCE'] = str(owner_path.parent)
        env['M2_COMPLETION_AUTHORITY'] = str(owner_path)
        env['M2_SEVEN_EVIDENCE'] = str(bound(json.loads(owner_path.read_bytes())['acceptances']['seven']).parent)
    env['M1_CONTINUATION_ROOT']=str(pathlib.Path(predecessor['campaign']).parents[1])
    log=output/'focused.log'
    with log.open('xb') as stream:
        # Offline independent predecessor replay grows with preserved history.
        # This process limit is not a live command, Gate A or campaign deadline.
        invocation = ([plan['python'], '-B', __file__, '--completion-tests', str(output/'test-execution.json'), *modules]
                      if completing else [plan['python'], '-B', '-m', 'unittest', '-v', *modules])
        result=subprocess.run(invocation, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT,
                              timeout=900 if documented or plan['task_budget']['version']=='m2-successor-task-budget-v1' else 600)
    need(result.returncode==0,'M2 actual production tests failed; retained '+str(log))
    from readiness_policy import forecast
    receipt={'version':'m2-production-preactivation-v1','passed':True,'plan':ref(path),'candidate':plan['candidate'],
        'program':ref(__file__),'source':plan['production_qualification']['source_freeze'],'wheel':ref(wheel),
        'project_modules_matched':len(matched),'controller_commands':ref(output/'controller-commands.json'),
        'memory_fit':ref(output/'memory-fit.json'),'test_log':ref(log),'test_modules':modules,
        'test_selection_version':'m2-qualified-test-selection-v1','test_selection':ref(selection),
        'role_commands':roles,'handoff':h,'handoff_budget':verify_budget(plan),'accounting':counts,
        'financial':forecast(plan,now=time.time()),'stage_model_commitment_usd':str(committed),
        'full_request_reservation_usd':str(charge(prices)),'external_operational_dispatches':0,
        'live_readiness_substituted':False,'source_runtime_closure_verified':True}
    if completing:
        receipt['test_execution'] = ref(output/'test-execution.json')
        receipt['audit_policy'] = plan['prospective']['audit']
    if recovery:receipt['launcher_commands']=ref(output/'launcher-commands.json')
    save(path.parent/'PREACTIVATION.json',receipt)
    stage=Stage(plan['m12']['stage_ledger'])
    try:stage.qualify(plan['candidate'],ref(path.parent/'PREACTIVATION.json'))
    finally:stage.close()
    return receipt


def verify_receipt(plan,path):
    path=pathlib.Path(path);receipt=path.parent/'PREACTIVATION.json';v=json.loads(receipt.read_bytes())
    need(v['version']=='m2-production-preactivation-v1' and v['passed'] is True and v['plan']==ref(path) and
         v['candidate']==plan['candidate'] and v['program']==ref(__file__) and v['external_operational_dispatches']==0 and
         v['source_runtime_closure_verified'] is True and v['live_readiness_substituted'] is False and
         v['test_selection_version']=='m2-qualified-test-selection-v1','M2 qualification binding')
    for key in ('source','wheel','controller_commands','memory_fit','test_log','test_selection'):bound(v[key])
    from m12_audit import completion
    if completion(plan):
        from m12_audit import contract as audit_contract
        need(v['audit_policy'] == audit_contract(plan), 'qualification audit policy differs')
        need(json.loads(bound(v['launcher_commands']).read_bytes()) == typed_launchers(plan, path),
             'typed production launchers differ')
        verify_test_execution(json.loads(bound(v['test_execution']).read_bytes()))
        from reliops.experiments.m12_stage import Stage
        stage = Stage(plan['m12']['stage_ledger'])
        try:
            match = [event['evidence'] for event in stage.events if event['event'] == 'm12_qualified'
                     and event['candidate'] == plan['candidate']]
            need(match == [ref(receipt)], 'completion qualification differs from its stage allocation')
        finally:
            stage.close()
    elif plan['task_budget']['version']=='m2-doc-recovery-task-budget-v1':bound(v['launcher_commands'])
    need(json.loads(bound(v['test_selection']).read_bytes())==test_selection(v['test_modules']),
         'M2 qualified test identities changed')
    return ref(receipt)


if __name__=='__main__':
    if sys.argv[1:2] == ['--completion-tests']:
        raise SystemExit(completion_tests(pathlib.Path(sys.argv[2]), sys.argv[3:]))
    p=argparse.ArgumentParser();p.add_argument('plan',type=pathlib.Path);p.add_argument('output',type=pathlib.Path)
    a=p.parse_args();result=qualify(json.loads(a.plan.read_bytes()),a.plan,a.output)
    print(json.dumps({'passed':result['passed'],'candidate':result['candidate']}))
