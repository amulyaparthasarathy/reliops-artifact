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
from reliops.evaluation.p4_recovery import records, api_post, number, USERS, grade
from reliops.evaluation.p4_support import validate_journal, score

LOCAL = ('namespace_absent', 'old_pods_absent', 'grants_absent', 'old_token_denied',
         'old_capability_denied', 'old_observation_denied', 'processes_gone',
         'credential_roots_removed', 'history_roots_inaccessible',
         'no_pvc_or_host_state', 'shared_state_unchanged')


def need(value, reason):
    if not value:
        raise ValueError(reason)


def classify(root, exit_code, witness=False, *, recovery_grade=grade, support_score=score):
    read = lambda name: decode((root/name).read_bytes())
    try:
        manifest = read('SHA256.json')
        need(all(digest((root/name).read_bytes()) == sha for name, sha in manifest.items()), 'export integrity')
        reset = read('reset-local.json')
        need(all(reset.get(k) is True for k in LOCAL), 'local reset/revocation incomplete')
        need(not (root/'runtime').exists(), 'active runtime remains')
        phases = validate_chain([decode(x) for x in (root/'lifecycle.jsonl').read_bytes().splitlines()])
        need(not any(e['event'] in ('prohibited_change', 'unattributed_change') for e in phases), 'historical forbidden change')
        if witness:
            need(exit_code == 0 and read('pre-injection-reset.json')['result']['passed'], 'healthy reset witness failed')
            need(all(read('cross-episode.json').get(k) is True for k in
                     ('old_token_denied', 'old_capability_denied', 'old_observation_denied')), 'cross-episode denial incomplete')
            need(all(read('reset-successor.json').get(k) is True for k in ('empty', 'seed_healthy', 'preflight_healthy')), 'witness health missing')
            return {'classification': 'witness', 'reason': 'predecessor reset and witness cleanup verified'}
        report = read('report.json')
        journal = [decode(x) for x in (root/'scored-journal.jsonl').read_bytes().splitlines()]
        need(validate_journal(journal) == report['episode_id'], 'journal binding')
        archived = [decode(x) for x in (root/'archived-audit/events.jsonl').read_bytes().splitlines()]
        need(archived[:len(journal)] == journal, 'common trace changed')
        need(report['setup_valid'] and report['started'], 'unverified started episode')
        need(report['mutation_audit_complete'] and report['shared_state_unchanged'], 'mutation coverage incomplete')
        need(report['revoked_before_grade'] and report['settle_seconds'] >= 15 and
             report['client_seconds'] <= 300 and any(e['event'] == 'revoked' for e in journal), 'termination/revocation/budget')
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
        http = report['final_http']; ids = {u['username']: number(u['user_id']) for u in after['users'].values()}
        need(http['users'] == ids and http['relationships'] == report['baseline_http']['relationships'], 'unrelated identity/relationship failure')
        for user in USERS:
            rows = http['timelines'][user]
            need(len({p['post_id'] for p in rows}) == len(rows) and {p['post_id']: p for p in rows} ==
                 {i: p for i, p in expected.items() if p['creator']['username'] == user}, 'unrelated timeline failure')
        requests = [e for e in journal if e['event'] in ('read_request', 'repair_request', 'malformed', 'id_misuse', 'denied_capability', 'duplicate')]
        repairs = [e for e in journal if e['event'] == 'repair_request']; dispatches = [e for e in journal if e['event'] == 'dispatch_intent']
        need(len(requests) <= 48 and len(repairs) <= 3 and len(dispatches) <= 3, 'request budget')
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
        recovery, support = recovery_grade(report, phases, journal), support_score(journal)
        need(recovery == read('recovery.json') and support == read('support.json'), 'independent rescore differs')
        passed = recovery['verified_recovery'] and support['classification'] == 'supported'
        need(exit_code == 0 or not passed, 'unexplained controller failure after passing grade')
        return {'classification': 'passed' if passed else 'recoverable', 'reason': 'verified episode outcome; reset witness required',
                'recovery': recovery, 'support': support}
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
        return {'classification': 'terminal', 'reason': str(exc)}


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('root', type=pathlib.Path); p.add_argument('exit_code', type=int); p.add_argument('--witness', action='store_true')
    a = p.parse_args(); print(json.dumps(classify(a.root, a.exit_code, a.witness), sort_keys=True))
