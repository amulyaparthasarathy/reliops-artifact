"""Qualify frozen six-cycle M1 production inputs with external clients mocked."""
import argparse
import datetime
import json
import os
import pathlib
import subprocess
import sys
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from m12_plan import ROOT, bound, need, validate_m1
from production_preactivation import controller_commands, ref, save, unused_batch_root, qualification_clock
from reliops.experiments.m12_stage import Stage


def qualify(plan, path, output):
    need(sys.executable == plan['python'], 'M1 qualification interpreter')
    source = json.loads(bound(plan['production_qualification']['source_freeze']).read_bytes())
    need(source['clean'] is True, 'M1 production requires a clean committed source freeze')
    validate_m1(plan)
    from task_budget import state
    from handoff_wait import verify_budget
    from managed_lifecycle import handoff
    from trusted_env import build
    import readiness_policy
    current, _ = state(plan)
    need(plan['task_activation'] == len(current['activations']) + 1 and
         all(x['campaign'] in current['settlements'] for x in current['starts']), 'M1 production ordinal/unsettled predecessor')
    unused_batch_root(plan['batch_root'])
    need(all(not pathlib.Path(x).exists() for x in plan['campaign_paths']), 'M1 campaign path reused')
    wheel = bound(plan['production_qualification']['wheel'])
    site = pathlib.Path(plan['python']).parent.parent / 'lib/python3.12/site-packages'
    matched = []
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if name.startswith('reliops/') and name.endswith('.py'):
                need(archive.read(name) == (site / name).read_bytes() == (ROOT / 'src' / name).read_bytes(),
                     'source/wheel/install mismatch ' + name)
                matched.append(name)
    environment = build(plan, path, output, {'HOME': plan['azure_context']['home'],
                                            'AZURE_CONFIG_DIR': plan['azure_context']['path']})
    with patch.dict(os.environ, environment, clear=True):
        commands = controller_commands(plan)
    need(len(commands) == 7 * len(plan['campaign_paths']), 'M1 six-cycle/campaign argv coverage')
    budgets = verify_budget(plan)
    output.mkdir(mode=0o700)
    qualification_clock(environment, output)
    save(output / 'controller-commands.json', commands)
    amended = plan['task_budget']['version'] == 'm1-m2-task-budget-v2'
    tests = [('tests/p7', ['test_m1_boundaries', 'test_memory_delivery', 'test_m1_production'] +
                         (['test_m12_amendment', 'test_m12_owner_observation', 'test_m12_successor', 'test_m2_protocol'] if amended else [])),
             ('tests/p5', ['test_lifecycle', 'test_startup_budget', 'test_prospective_v7',
                           'test_managed_lifecycle', 'test_handoff_prefix', 'test_stop_v3.ShutdownBudget'])]
    delayed = bool(plan.get('m12',{}).get('write_contract'))
    if delayed:
        tests[0][1].extend(['test_m12_failed_closeout','test_m1_failed_cycle'])
        tests.append(('tests/m12',['test_delayed_write','test_recovery','test_controller','test_successor','test_native','test_redis','test_handoff_publication','test_activity_boundary']))
        if 'handoff_budget_amendment' in plan: tests[-1][1].extend(['test_reentry','test_m2_flow','test_retired_replay','test_retirement_wait','test_result_publication','test_handoff_replay_scope'])
        if 'engineering_successor' in plan:
            version=json.loads(bound(plan['engineering_successor']).read_bytes())['version']
            if version=='m12-terminal-publication-successor-v1':
                tests[-1][1].extend(['test_terminal_publication','test_terminal_successor','test_handoff_ordinals'])
            else:tests[-1][1].append('test_result_successor' if version=='m12-result-publication-successor-v1' else 'test_engineering_successor')
    results = []
    for index, (directory, modules) in enumerate(tests):
        log = output / ('focused-%d.log' % index)
        env = environment | {'PYTHONPATH': os.pathsep.join((str(ROOT / directory), str(ROOT / 'scripts/p5'),str(ROOT/'tests/shared_a'))), 'M1_QUALIFICATION_PLAN': str(path),
                             **({'M1_FAILED_ROOT': str(bound(plan['task_budget']['predecessor_task_plan']).parents[2])} if amended else {}),
                             'PYTHONDONTWRITEBYTECODE': '1', 'P3_CLIENT_RUNTIME': plan['client_runtime'],
                             'P3_GATEWAY_RUNTIME': plan['gateway_runtime']}
        if delayed:
            successor=json.loads(bound(plan['m12']['write_contract']['successor']).read_bytes())
            previous=json.loads(bound(successor['plan']).read_bytes())
            env.update(M12_SCIENTIFIC_SUCCESSOR=str(bound(plan['m12']['write_contract']['successor'])),
                       M1_CONTINUATION_ROOT=str(pathlib.Path(successor['campaign']).parents[1]),
                       M1_FAILED_ROOT=str(bound(previous['task_budget']['predecessor_task_plan']).parents[2]))
        if 'handoff_budget_amendment' in plan:
            env['M12_REENTRY_ROOT']=str(bound(plan['handoff_budget_amendment']).parent)
            env['M12_PUBLICATION_REPLAY']=str(bound(plan['production_qualification']['historical_publication_replay']))
        if 'engineering_successor' in plan:
            env['M12_ENGINEERING_SUCCESSOR']=str(bound(plan['engineering_successor']))
            if json.loads(bound(plan['engineering_successor']).read_bytes())['version']=='m12-terminal-publication-successor-v1':
                env['M12_TERMINAL_PREDECESSOR']=env['M12_ENGINEERING_SUCCESSOR']
                env['M12_HANDOFF_ORDER_REPRODUCTION']=str(bound(plan['production_qualification']['handoff_window_order_reproduction']))
        with log.open('xb') as stream:
            run = subprocess.run([plan['python'], '-B', '-m', 'unittest', '-v', *modules],
                                 cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=240)
        results.append({'modules': modules, 'log': ref(log), 'exit_code': run.returncode})
        need(run.returncode == 0, 'M1 focused production test failed; retained ' + str(log))
    result = {'version': 'm1-production-preactivation-v1', 'passed': True,
              'recorded_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'plan': ref(path), 'candidate': plan['candidate'], 'program': ref(__file__),
              'controller_commands': ref(output / 'controller-commands.json'), 'tests': results,
              'project_modules_matched': len(matched), 'wheel': ref(wheel),
              'handoff_budget': budgets, 'handoff': handoff(plan)[1],
              'financial': readiness_policy.forecast(plan, now=__import__('time').time()),
              'source_runtime_closure_verified': True, 'external_operational_dispatches': 0,
              'live_readiness_substituted': False, 'review': 'automated qualification; not human review or CI'}
    receipt = path.parent / 'PREACTIVATION.json'
    save(receipt, result)
    stage = Stage(plan['m12']['stage_ledger'])
    try:
        stage.qualify(plan['candidate'], ref(receipt))
    finally:
        stage.close()
    return result


def verify_receipt(plan, path):
    receipt = pathlib.Path(path).parent / 'PREACTIVATION.json'
    value = json.loads(receipt.read_bytes())
    need(value['version'] == 'm1-production-preactivation-v1' and value['passed'] is True and
         value['plan'] == ref(path) and value['candidate'] == plan['candidate'] and value['program'] == ref(__file__) and
         value['source_runtime_closure_verified'] is True and value['external_operational_dispatches'] == 0 and
         value['live_readiness_substituted'] is False, 'M1 qualification binding')
    for key in ('controller_commands', 'wheel'):
        bound(value[key])
    for test in value['tests']:
        bound(test['log']); need(test['exit_code'] == 0, 'M1 qualification tests failed')
    return ref(receipt)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('plan', type=pathlib.Path)
    parser.add_argument('output', type=pathlib.Path)
    args = parser.parse_args()
    result = qualify(json.loads(args.plan.read_bytes()), args.plan, args.output)
    print(json.dumps({'passed': result['passed'], 'candidate': result['candidate']}))
