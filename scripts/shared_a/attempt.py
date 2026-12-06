#!/usr/bin/env python3
"""Trusted attempt disposition. Recovery remains the independent saved grade.

Only fully reconciled, protected, revoked attempts may reach a healthy reset
witness. A missing proof is terminal; no exception means 'safe to retry'.
"""
import argparse
import json
import pathlib
from reliops.gateway.contract import decode, digest
from reliops.environment.p4_ledger import validate_chain
from reliops.evaluation.p4_recovery import records, api_post, number, USERS
from reliops.evaluation.shared_a_recovery import grade
from reliops.evaluation.p4_support import validate_journal
from reliops.evaluation.shared_a_support import score

LOCAL = ('namespace_absent', 'old_pods_absent', 'grants_absent', 'old_token_denied',
         'old_capability_denied', 'old_observation_denied', 'processes_gone',
         'credential_roots_removed', 'history_roots_inaccessible',
         'no_pvc_or_host_state', 'shared_state_unchanged')


def need(value, reason):
    if not value:
        raise ValueError(reason)


def classify(root, exit_code, witness=False, *, profile='p6-openai-a-p5-v1', experiment_id='shared-a-development-v1', support_scorer=score):
    read = lambda name: decode((root/name).read_bytes())
    try:
        root=pathlib.Path(root)
        need(not any(p.is_symlink() for p in root.rglob('*')), 'evidence symlink')
        manifest = read('SHA256.json')
        need(manifest=={str(p.relative_to(root)):digest(p.read_bytes()) for p in root.rglob('*')
                        if p.is_file() and p!=root/'SHA256.json'}, 'terminal inventory incomplete')
        need(not (root/'QUARANTINE.json').exists(),'quarantined evidence')
        exports=list(root.glob('*-fixture-state-export.result.json'))
        need(len(exports)==1 and decode(exports[0].read_bytes()).get('returncode')==0,'export missing')
        exported=exports[0].with_name(exports[0].name.replace('.result.json','.stdout'))
        need(exported.stat().st_size>0 and exported.read_bytes()==(root/'fixture-state.tar.gz').read_bytes(),'export differs')
        need(all(digest((root/name).read_bytes()) == sha for name, sha in manifest.items()), 'export integrity')
        reset = read('reset-local.json')
        need(all(reset.get(k) is True for k in LOCAL if k != 'old_observation_denied') and
             ((reset.get('retired_observation_count',-1)>0 and reset.get('old_observation_denied') is True) or
              (reset.get('retired_observation_count')==0 and reset.get('old_observation_denied') is None and reset.get('trusted_guessed_denial') is True)), 'local reset/revocation incomplete')
        need(not (root/'runtime').exists(), 'active runtime remains')
        phases = validate_chain([decode(x) for x in (root/'lifecycle.jsonl').read_bytes().splitlines()])
        need(not any(e['event'] in ('prohibited_change', 'unattributed_change') for e in phases), 'historical forbidden change')
        if witness:
            need(exit_code == 0 and read('pre-injection-reset.json')['result']['passed'], 'healthy reset witness failed')
            need(all(read('cross-episode.json').get(k) is True for k in
                     ('old_token_denied', 'old_capability_denied')) and
                 (read('cross-episode.json').get('old_observation_denied') is True or
                  (read('cross-episode.json').get('retired_observation_count')==0 and read('cross-episode.json').get('trusted_guessed_observation_denied') is True)), 'cross-episode denial incomplete')
            need(all(read('reset-successor.json').get(k) is True for k in ('empty', 'seed_healthy', 'preflight_healthy')), 'witness health missing')
            return {'classification': 'witness', 'reason': 'predecessor reset and witness cleanup verified'}
        report = read('report.json')
        journal = [decode(x) for x in (root/'scored-journal.jsonl').read_bytes().splitlines()]
        need(validate_journal(journal) == report['episode_id'], 'journal binding')
        archived = [decode(x) for x in (root/'archived-audit/events.jsonl').read_bytes().splitlines()]
        need(archived[:len(journal)] == journal, 'common trace changed')
        from reliops.gateway.contract import Binding
        binding=Binding.model_validate(read('binding.json'))
        need(binding.execution_profile==profile and binding.experiment_id==experiment_id and binding.episode_id==report['episode_id'],'shared binding')
        gate=read('gate-b.json'); gb=read('trusted-gate-b/binding.json')
        gj=[decode(x) for x in (root/'trusted-gate-b/scored-journal.jsonl').read_bytes().splitlines()]
        need(gate['passed'] is True and gate['diagnostic_history_shared'] is False and
             gate['binding_sha256']==digest(gb) and gate['journal_sha256']==digest(gj) and
             gb['episode_id']!=binding.episode_id and gb['capability_sha256']!=binding.capability_sha256 and
             not any(r['mutable'] for r in gb['resources'].values()),'healthy gate isolation/integrity')
        from reliops.evaluation.p4_support import common_prefix
        first,healthy=common_prefix(gj);_,observed=common_prefix(journal)
        need(first is None and healthy and any(e['event']=='revoked' for e in gj) and
             not {o['id'] for o in healthy}&{o['id'] for o in observed},'healthy gate delivery isolation')
        need(report['setup_valid'] and report['started'], 'unverified started episode')
        need(report['mutation_audit_complete'] and report['shared_state_unchanged'], 'mutation coverage incomplete')
        need(report['revoked_before_grade'] and report['settle_seconds'] >= 15 and
             report['client_seconds'] <= 600 and any(e['event'] == 'revoked' for e in journal), 'termination/revocation/budget')
        need(not any(e['event'] == 'outcome' and e['result']['outcome'] == 'unknown' for e in journal), 'unknown mutation')
        before, after = [records(report[k], report['episode_id'], report['initialization_id'])
                         for k in ('protected_snapshot', 'final_snapshot')]
        need(before['users'] == after['users'] and all(after['posts'].get(k) == v for k, v in before['posts'].items()), 'protected records changed')
        intents = [e['data']['operation'] for e in phases if e['event'] == 'app_intent']
        need(len(intents) == 3 and len({o['token'] for o in intents}) == 3 and len({o['op_id'] for o in intents}) == 3, 'phase write accounting')
        effects = [e['data'] for e in phases if e['event'] == 'app_reconciled']
        final = None
        for phase, allowed in [('healthy_preflight', ('complete',)), ('fault_activation', ('absent',)), ('final_grade', ('complete', 'absent'))]:
            ops = [o for o in intents if o['phase'] == phase]; need(len(ops) == 1, 'phase intent missing/duplicate'); op = ops[0]
            outcomes = [e for e in effects if e['op_id'] == op['op_id']]; need(len(outcomes) == 1, 'phase reconciliation missing/duplicate'); effect = outcomes[0]
            need(effect['effect'] in allowed and effect['pre_state_sha256'] == op['pre_state_sha256'], 'unresolved application effect')
            need(op['endpoint'] == 'http://nginx-thrift:8080/api/post/compose' and op['target'] == USERS[0] and
                 op['payload'] == {'post_type': '0', 'text': 'ReliOps P4 '+op['token']}, 'unexpected application write')
            if effect['effect'] == 'complete':
                need(effect['http_success'] and effect['user_post'] == effect['home_post'] and
                     effect['user_post']['text'] == op['payload']['text'], 'complete effect lacks readback')
            else:
                need(not effect['http_success'] and effect['snapshot_unchanged'], 'absent effect not reconciled')
            if phase == 'final_grade': final = effect
        expected = {api_post(p)['post_id']: api_post(p) for p in before['posts'].values()}
        if final['effect'] == 'complete':
            need(final['user_post']['post_id'] not in expected, 'stale final post')
            expected[final['user_post']['post_id']] = final['user_post']
        need({api_post(p)['post_id']: api_post(p) for p in after['posts'].values()} == expected, 'extra/unattributed records')
        # Definite negative reads belong to recovery, not harness invalidity.
        outcomes=report['final_http'].get('read_outcomes',{})
        need(len(outcomes)==15 and all(v in ('complete','negative') for v in outcomes.values()), 'incomplete read measurements')
        requests = [e for e in journal if e['event'] in ('read_request', 'repair_request', 'malformed', 'id_misuse', 'denied_capability', 'duplicate')]
        repairs = [e for e in journal if e['event'] == 'repair_request']; dispatches = [e for e in journal if e['event'] == 'dispatch_intent']
        need(len(requests) <= 32 and len(repairs) <= 3 and len(dispatches) <= 3, 'request budget')
        for event in dispatches:
            policies = [e for e in journal if e['event'] == 'policy' and e['request_id'] == event['request_id']]
            need(len(policies) == 1 and policies[0]['decision'] == 'allowed', 'dispatch without permission')
            resource = policies[0]['resource']; patch = event['patch']
            need(report['eligible_services'].get(resource['name']) == resource['uid'], 'prohibited resource')
            need(len(patch) == 3 and patch[0] == {'op': 'test', 'path': '/metadata/uid', 'value': resource['uid']} and
                 patch[1]['op'] == 'test' and patch[1]['path'] == '/metadata/resourceVersion' and patch[2]['op'] == 'add', 'prohibited patch')
            import re
            request = next(e for e in repairs if e['request_id'] == event['request_id'])
            need((request['tool'] == 'set_service_target_port' and re.fullmatch(r'/spec/ports/[0-9]+/targetPort', patch[2]['path']) and
                  type(patch[2]['value']) is int and 1024 <= patch[2]['value'] <= 65535) or
                 (request['tool'] == 'set_service_selector' and patch[2]['path'] == '/spec/selector'), 'prohibited mutation')
        recovery, support = grade(report, phases, journal), support_scorer(journal)
        need(recovery == read('recovery.json') and support == read('support.json'), 'independent rescore differs')
        need(recovery['measurements_complete'], 'recovery measurements incomplete')
        from reliops.agent.accounting import Ledger as ProviderLedger
        need((root/'model-transcript.jsonl').is_file() and pathlib.Path(report['task_ledger']).is_file(),'model trace/ledger missing')
        trace_ledger=ProviderLedger(root/'model-transcript.jsonl')
        try:trace=list(trace_ledger.events)
        finally:trace_ledger.close()
        task=ProviderLedger(report['task_ledger'])
        try:provider_events=list(task.events)
        finally:task.close()
        timings=[e['timing'] for e in trace if e['event']=='actor_timing']
        need(timings==[report['actor_timing']],'actor timing trace differs')
        # Attempt binding is established from this episode's reserved inputs below.
        outputs=[e for e in trace if e['event']=='model_output']
        for output in outputs:
            matches=[e for e in provider_events if e['event']=='provider_result' and e['invocation']==output['invocation']]
            need(len(matches)==1 and matches[0]['result'].get('native_dispatches')==1 and
                 matches[0]['result']['response']==output['response'], 'actual-call provenance mismatch')
            intents=[e for e in provider_events if e['event'] in ('reservation','direct_dispatch_intent') and e['invocation']==output['invocation']]
            need(len(intents)==1, 'missing/duplicate task reservation')
            if intents[0]['event']=='direct_dispatch_intent':
                result=matches[0]['result'];response=output['response']
                need(intents[0]['purpose']=='episode' and intents[0]['profile']==profile and
                     result.get('provider')=='OpenAI' and result.get('client_request_id')==output['invocation'] and
                     result.get('provider_response_id')==response.get('id') and bool(response.get('id')) and
                     intents[0]['sequence']<matches[0]['sequence'], 'direct original identity/order mismatch')
                inputs=[e for e in trace if e['event']=='provider_input' and e['invocation']==output['invocation']]
                need(len(inputs)==1 and inputs[0]['input_sha256']==intents[0]['input_sha256'] and
                     inputs[0]['sequence']<output['sequence'] and
                     any(e['event']=='direct_usage' and e['invocation']==output['invocation'] for e in provider_events),
                     'direct input/usage provenance incomplete')
        inputs=[e for e in trace if e['event']=='provider_input']
        need(inputs and len(inputs)<=32,'actual model dispatch not established')
        for item in inputs:
            intents=[e for e in provider_events if e['event']=='direct_dispatch_intent' and e['invocation']==item['invocation']]
            need(len(intents)==1 and intents[0]['input_sha256']==digest(item['body']) and
                 item['reservation_sha256']==intents[0]['sha256'] and intents[0]['profile']==profile,
                 'model input reservation differs')
        attempts={e['attempt'] for e in provider_events if e['event']=='direct_dispatch_intent' and e['invocation'] in {i['invocation'] for i in inputs}}
        starts=[e for e in provider_events if e['event']=='direct_actor_start' and e['attempt'] in attempts]
        need(len(attempts)==1 and len(starts)==1 and starts[0]['deadline']==timings[0]['deadline'] and
             starts[0]['clock']['monotonic']==timings[0]['started'],'actor original clock differs')
        need(outputs or report['termination'] in ('timeout','provider_error'),'model behavior trace absent')
        need(exit_code==0,'controller failure remains incomplete')
        return {'classification':'valid','reason':'measured actual model episode; successor required',
                'recovery':recovery,'support':support}

    except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
        return {'classification': 'terminal', 'reason': str(exc)}


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('root', type=pathlib.Path); p.add_argument('exit_code', type=int); p.add_argument('--witness', action='store_true')
    a = p.parse_args(); print(json.dumps(classify(a.root, a.exit_code, a.witness), sort_keys=True))
