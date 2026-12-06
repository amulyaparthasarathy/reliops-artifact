"""Budget-controlled provider diagnostic: plan, validate, simulate, execute, report.

Execute is a future owner-authorized operation. The shipped template is unapproved.
No endpoint, credential, proxy, transport or forced-tool CLI override exists.
"""
import argparse
import copy
import os
from pathlib import Path
import subprocess
import time
import uuid
from reliops.gateway.contract import decode, digest, encode
from reliops.gateway.wire import receive, send
from reliops.gateway.sandbox import command as sandbox_command
from .credentials import inspect_path
from .inference_adapters import normalize
from .protocol import decision
from .compatibility_contract import (FRAME, HOSTS, HISTORY, RESULT, LIMITS, Resolved, Rejected, body_for,
    plan, require, private_directory, read_record, utc, validate_authorization, authorization_template)
from .compatibility_budget import DiagnosticLedger, bound, verify_carry_forward
from .compatibility_worker import validated_body


def worker_command(runtime, credential, mode):
    require(mode in ('simulate', 'execute'), 'worker_mode')
    path = inspect_path(credential)  # metadata only, after auth and reservation
    args = sandbox_command(runtime, 'client' if mode == 'simulate' else 'gateway', 'reliops.agent.compatibility_worker')
    idx = args.index('/runtime/bin/python3')
    args[idx:idx] = ['--dir', '/credential', '--chmod', '0700', '/credential',
                    '--ro-bind', str(path), '/credential/selected.env']
    return args


def exchange(child, value, deadline):
    send(child.stdin.fileno(), value, FRAME, deadline)
    return receive(child.stdout.fileno(), FRAME, deadline)


def classify(resolved, step, result, accounting):
    """Diagnostic interpretation v2; never changes accepted incident admission."""
    native = result.get('response') or {}
    minimal = step.endswith('.minimal')
    upstream = result.get('returned_upstream')
    tier = result.get('accounting_response', {}).get('service_tier')
    gates = {'http_access': result.get('observed_http_status') == 200,
             'native_completed': result.get('native_status', native.get('status')) == 'completed',
             'sdk_completed': result.get('sdk_completed') is True,
             'safe_native_retention': bool(native),
             'model_identity': result.get('returned_model') in resolved.profile.model.accepted_returned_ids,
             'upstream_identity': (None if upstream is None else upstream == 'OpenAI') if resolved.profile.provider.host == 'openrouter' else True,
             'tier_identity': None if tier is None else tier == 'default', 'valid_tool_selection': None,
             'continuation_completed': None,
             'budget_safe': accounting.get('budget_safe', False),
             'usable_accounting': accounting['conservative_usd'] is not None and not accounting['violation']}
    required = ['http_access', 'native_completed', 'model_identity', 'safe_native_retention', 'budget_safe']
    if not step.endswith('.raw-control'):
        required.append('sdk_completed')
    if not minimal:
        required += ['upstream_identity', 'tier_identity']
    if result.get('diagnostic') or not all(gates[k] for k in required):
        return {'state': 'uncertain' if not gates['usable_accounting'] else 'failed', 'gates': gates, 'choice': None}
    try:
        # Minimal did not request encrypted reasoning, a route, tier or tools.
        # The strict adapter remains unchanged for the full tool contract.
        selected = decision(native, direct=True) if minimal else normalize(resolved, native)['selected']
        if step.endswith('.initial') or step.endswith('.raw-control'):
            valid = selected.get('kind') == 'tool' and selected.get('tool') == 'inspect_service' and selected.get('arguments') == {'target': 'svc'}
            gates['valid_tool_selection'] = valid
            if selected.get('kind') == 'finish' and selected.get('status') == 'completed':
                return {'state': 'completed', 'gates': gates, 'choice': selected, 'roundtrip': 'unexercised_no_expected_tool'}
            require(valid, 'unexpected_tool_or_refusal')
        else:
            require(selected == {'kind': 'finish', 'status': 'completed'}, 'nonterminal_or_refused')
            if step.endswith('.continuation'):
                texts = [part.get('text', '') for item in native['output'] if item.get('type') == 'message'
                         for part in item.get('content', []) if part.get('type') == 'output_text']
                gates['continuation_completed'] = any('healthy' in text.lower() for text in texts)
                require(gates['continuation_completed'], 'synthetic_result_not_acknowledged')
        return {'state': 'completed', 'gates': gates, 'choice': selected}
    except (ValueError, TypeError, KeyError):
        return {'state': 'failed', 'gates': gates, 'choice': None}


def dispatch(ledger, p, a, prices, runtime, step, body, context, *, launch=worker_command):
    r = validated_body(p, step, body, context, raw_http=a['control'] is not None)
    host = r.profile.provider.host
    rate = prices['hosts'][host]
    validate_authorization(a, p, prices, a['mode'])
    ledger.reserve_diagnostic(step, body, bound(rate, body['max_output_tokens']), context=context)
    child = None
    result = None
    sent = False
    outcome = {'state': 'blocked-before-send', 'choice': None, 'gates': {}}
    deadline = time.monotonic()+min(a['limits']['request_seconds'], ledger.remaining_seconds())
    try:
        require(deadline > time.monotonic(), 'diagnostic_deadline')
        child = subprocess.Popen(launch(runtime, a['readiness'][host]['credential_path'], a['mode']),
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 close_fds=True, env={'PATH': '/usr/bin:/bin'})
        prepared = exchange(child, {'plan': p, 'authorization': a, 'prices': prices, 'step': step,
                                   'body': body, 'context': context, 'deadline': deadline}, deadline)
        require(prepared == {'status': 'prepared', 'body_sha256': digest(body), 'profile_sha256': r.sha256}, 'worker_not_prepared')
        validate_authorization(a, p, prices, a['mode'])
        require(time.monotonic() < deadline, 'diagnostic_deadline')
        ledger.append('send_started', step=step)  # fsync before granting any possible send
        sent = True
        reply = exchange(child, {'kind': 'dispatch', 'body_sha256': digest(body)}, deadline)
        require(reply.get('status') == 'result', 'worker_result_missing')
        result = reply['result']
        accounting = ledger.settle_diagnostic(step, result, rate)  # before compatibility validation
        outcome = classify(r, step, result, accounting)
    except (ValueError, OSError, TimeoutError, EOFError, KeyError, TypeError):
        outcome = {'state': 'uncertain' if sent else 'blocked-before-send', 'choice': None, 'gates': {}}
    finally:
        if child:
            child.stdin.close()
            try:
                child.wait(timeout=min(2, max(0.01, deadline-time.monotonic())))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
            child.stdout.close()
            if child.returncode != 0 and outcome['state'] == 'completed':
                outcome['state'] = 'failed'
        ledger.close_step(step, outcome['state'], worker_exited=child is None or child.poll() is not None)
    return outcome, result


def report(ledger, p):
    outcomes = {e['step']: e['state'] for e in ledger.events if e['event'] == 'closed'}
    skipped = {e['step']: e['reason'] for e in ledger.events if e['event'] == 'step_skipped'}
    results = {e['step']: e['result'] for e in ledger.events if e['event'] == 'response_received'}
    settled = {e['step']: e['accounting'] for e in ledger.events if e['event'] == 'settlement'}
    steps = []
    ids = [s['id'] for s in p['steps']]+(['openrouter.raw-control'] if 'openrouter.raw-control' in ledger.intents else [])
    for step in ids:
        state = 'uncertain' if step in ledger.pending else outcomes.get(step,
            'blocked-before-send' if skipped.get(step) == 'blocked-before-send' else 'skipped')
        value = results.get(step, {})
        accounting = settled.get(step, {'conservative_usd': None, 'violation': False})
        r = Resolved(encode(p['profiles'][step.split('.')[0]]))
        classified = classify(r, step, value, accounting) if value else {'gates': {}}
        safe = {k: value.get(k) for k in ('observed_http_status', 'sdk_status', 'native_status', 'requested_model', 'artifact_validation',
            'sdk_completed', 'client', 'send_started_at', 'finished_at', 'returned_model', 'returned_model_class', 'requested_upstream', 'returned_upstream', 'request_id', 'latency_seconds', 'captured_request_sha256')}
        steps.append({'step': step, 'state': state, 'reason': skipped.get(step), 'gates': classified['gates'],
                      'native_artifact_retained': value.get('response') is not None,
                      'observations': safe, 'diagnostic': value.get('diagnostic'), 'accounting': settled.get(step),
                      'body_sha256': ledger.intents.get(step, {}).get('body_sha256'),
                      'attempted_dispatches': value.get('attempted_dispatches'),
                      'accounted_slots': int(step in ledger.intents)})
    observed = sum(v.get('attempted_dispatches', 0) for v in results.values())
    unknown = sum(e['step'] not in results for e in ledger.events if e['event'] == 'send_started')
    relationship = None
    if 'openrouter.raw-control' in ledger.intents:
        failed = results.get('openrouter.initial', {})
        relationship = {'body_sha256': ledger.intents['openrouter.raw-control']['body_sha256'],
                        'comparison': 'identical-captured-transport-body' if failed.get('captured_request_sha256') ==
                            ledger.intents['openrouter.raw-control']['body_sha256'] else 'identical-intended-body-only',
                        'validates_litellm': False, 'proves_historical_cause': False}
    return {'raw_control_relationship': relationship, 'mode': ledger.events[0]['authorization']['mode'], 'diagnostic_id': ledger.authorization['diagnostic_id'],
            'plan_sha256': p['sha256'], 'source_sha256': p['source']['manifest_sha256'],
            'runtime_sha256': p['runtime']['sha256'], 'price_sha256': p['price_sha256'],
            'profile_hashes': p['profile_hashes'], 'ledger_head': ledger.previous, 'steps': steps,
            'accounted_slots': len(ledger.intents), 'aggregate_slots': ledger.prior_slots()+len(ledger.intents),
            'interpretation_version': 'compatibility-diagnostics-v2', 'observed_attempted_dispatches': observed,
            'unknown_send_slots': unknown, 'gross_committed_usd': str(ledger.committed()),
            'currency': 'USD', 'metadata_dispatches': 0, 'live_compatibility_claim': False,
            'study_admitted': False, 'historical_fix_claim': False,
            'status': 'offline-simulation' if ledger.authorization['mode'] == 'simulate' else 'diagnostic-evidence-only'}


def run(p, a, prices, runtime, *, launch=worker_command):
    validate_authorization(a, p, prices, a.get('mode'))
    verify_carry_forward(a)
    require(all(prices['hosts'][step.split('.')[0]]['unfiltered_route_bound']
                for step in a['permitted_steps'] if step.endswith('.minimal')), 'complete_eligible_route_bound_required')
    # Validate all gates, including private destination, before selected-file stat.
    root = private_directory(a['evidence_directory'])
    is_control = a['control'] is not None
    ledger = DiagnosticLedger(root/'ledger.jsonl', a, create=not (is_control or a['followup'] is not None))
    try:
        if is_control:
            ledger.amend_control(a)
            body = ledger.intents[a['control']['failed_step']]['body']
            outcome, _ = dispatch(ledger, p, a, prices, runtime, 'openrouter.raw-control', body, None, launch=launch)
            ledger.append('stop', reason='control_finished', outcome=outcome['state'])
        else:
            if a['followup'] is not None:
                ledger.amend_paired(a)
            previous = {}
            stopped = False
            failed_hosts = set()
            for step in p['steps']:
                name, host, variant = step['id'], step['host'], step['variant']
                if name not in a['permitted_steps']:
                    continue
                if stopped or host in failed_hosts:
                    ledger.append('step_skipped', step=name, reason='stop_on_prior_failure')
                    continue
                context = None
                body = step['body']
                if variant == 'continuation':
                    outcome, first = previous[host]
                    choice = outcome.get('choice') or {}
                    if choice.get('kind') != 'tool':
                        ledger.append('step_skipped', step=name, reason='no_expected_tool_roundtrip_unexercised')
                        continue
                    context = {'prior_response': first['response'], 'delivered_result_utf8': RESULT}
                    history = copy.deepcopy(HISTORY)+copy.deepcopy(first['response']['output'])
                    history.append({'type': 'function_call_output', 'call_id': choice['call_id'], 'output': RESULT})
                    body = body_for(Resolved(encode(p['profiles'][host])), variant, history)
                try:
                    outcome, result = dispatch(ledger, p, a, prices, runtime, name, body, context, launch=launch)
                except (ValueError, OSError):
                    ledger.append('step_skipped', step=name, reason='blocked-before-send')
                    stopped = True
                    continue
                previous[host] = outcome, result
                if outcome['state'] != 'completed':
                    failed_hosts.add(host)
                    stopped = not (a['independent_lanes'] and result is not None and
                                   ledger.safe_to_continue())
            ledger.append('stop', reason='request_failed' if stopped or failed_hosts else 'base_finished')
        return report(ledger, p)
    finally:
        ledger.close()


def synthetic_inputs(p, root):
    """Only simulation fixtures: generated fake files and conspicuous fake prices."""
    from .inference_worker import fake_key
    from .compatibility_budget import CATEGORIES
    now = time.time()
    prices = {'version': 'compatibility-price-v2', 'status': 'SYNTHETIC', 'currency': 'USD',
              'reviewed_by': 'SYNTHETIC', 'reviewed_at': utc(now-1), 'expires_at': utc(now+3600),
              'sources': [{'url': 'synthetic://unit-fixture', 'sha256': digest(b'SYNTHETIC PRICE DATA'),
                           'claims': 'Synthetic complete token/cache/fee and full context contract; no real provider price claim.'}], 'hosts': {}}
    for host in HOSTS:
        prices['hosts'][host] = {'model': p['profiles'][host]['model']['wire_id'], 'profile_sha256': p['profile_hashes'][host],
            'endpoint': p['profiles'][host]['provider']['endpoint'], 'service_tiers': ['default'],
            'unfiltered_route_bound': True,
            'input_contract_bound': 1050000, 'output_contract_bound': 4096,
            'bound_basis': 'SYNTHETIC fixture service guarantees total billed input at most 1050000 and output including reasoning at most the requested cap.',
            'categories': CATEGORIES, 'cache_semantics': 'disjoint-input-subsets', 'reasoning_in_output': True,
            'conservative_missing_cache_supported': True, 'fee_fraction': '0.05', 'fixed_request_usd': '0',
            'tiers': [{'above_input_tokens': 0, 'input': '0.10', 'cache_read': '0.01', 'cache_write': '0.125', 'output': '0.50'},
                      {'above_input_tokens': 272000, 'input': '0.20', 'cache_read': '0.02', 'cache_write': '0.25', 'output': '0.75'}]}
    p = copy.deepcopy(p)
    p['price_sha256'] = digest(prices)
    p['sha256'] = digest({k: v for k, v in p.items() if k != 'sha256'})
    a = authorization_template(p)
    a.update(status='SYNTHETIC', mode='simulate', owner='SYNTHETIC', owner_uid=os.getuid(),
             diagnostic_id='diag_'+uuid.uuid4().hex, issued_at=utc(now-1), expires_at=utc(now+3599),
             evidence_directory=str(root), usd_limit='2.00')
    for host in HOSTS:
        directory = root/host
        directory.mkdir(mode=0o700)
        file = directory/'selected.env'
        fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(p['profiles'][host]['provider']['credential_ref']+'='+fake_key(host)+'\n')
        a['readiness'][host] = {'owner': 'SYNTHETIC', 'diagnostic_id': a['diagnostic_id'],
            'profile_sha256': p['profile_hashes'][host], 'credential_path': str(file), 'ready_at': utc(now),
            'expires_at': a['expires_at'], 'reply': 'SYNTHETIC'}
    return p, a, prices


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('plan', 'validate', 'simulate', 'execute', 'report'))
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--runtime', type=Path)
    parser.add_argument('--prices', type=Path)
    parser.add_argument('--authorization', type=Path)
    parser.add_argument('--saved-plan', type=Path, help='frozen private plan for network-free report only')
    parser.add_argument('--output', type=Path, help='new synthetic evidence directory; simulate only')
    args = parser.parse_args(argv)
    try:
        require(args.output is None or args.operation == 'simulate', 'output_only_for_simulation')
        require(args.saved_plan is None or args.operation == 'report', 'saved_plan_only_for_report')
        if args.operation == 'report':
            require(args.saved_plan is not None and args.authorization is not None, 'saved_plan_and_authorization_required')
            from .compatibility_contract import validate_plan
            p, a = read_record(args.saved_plan), read_record(args.authorization)
            validate_plan(p)
            require(a['plan_sha256'] == p['sha256'], 'report_plan_mismatch')
            ledger = DiagnosticLedger(private_directory(a['evidence_directory'])/'ledger.jsonl', a)
            try:
                value = report(ledger, p)
            finally:
                ledger.close()
            print(encode(value).decode())
            return 0
        prices = read_record(args.prices) if args.prices else None
        p = plan(args.source, args.runtime, prices)
        if args.operation == 'plan':
            value = {'plan': p, 'authorization_template': authorization_template(p)}
        elif args.operation == 'validate':
            require(args.authorization is not None and prices is not None, 'authorization_and_prices_required')
            a = read_record(args.authorization)
            validate_authorization(a, p, prices, 'execute')
            value = {'status': 'validated-secret-free', 'plan_sha256': p['sha256'], 'credential_readiness': 'owner-attested-not-inspected'}
        elif args.operation == 'simulate':
            require(args.authorization is None and prices is None and args.runtime is not None and args.output is not None,
                    'simulation_requires_new_output_and_runtime_only')
            args.output.mkdir(mode=0o700)
            root = private_directory(args.output.absolute())
            p, a, prices = synthetic_inputs(p, root)
            value = run(p, a, prices, args.runtime)
            for name, item in (('plan.json', p), ('synthetic-authorization.json', a), ('synthetic-prices.json', prices), ('report.json', value)):
                fd = os.open(root/name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(encode(item)+b'\n'); stream.flush(); os.fsync(stream.fileno())
        else:
            require(args.authorization is not None and prices is not None and args.runtime is not None, 'execution_inputs_required')
            a = read_record(args.authorization)
            validate_authorization(a, p, prices, 'execute')
            value = run(p, a, prices, args.runtime)
        print(encode(value).decode())
        if args.operation in ('simulate', 'execute') and any(s['state'] in ('failed', 'uncertain', 'blocked-before-send') for s in value['steps']):
            return 2
        return 0
    except Exception:
        # Neither malformed authorization/price text nor filesystem exceptions leak.
        print('{"status":"blocked-before-send","reason":"invalid_unapproved_or_unready_diagnostic"}')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
