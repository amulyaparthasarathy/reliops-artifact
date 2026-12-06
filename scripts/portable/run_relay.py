"""Fresh admission with the historical documented transcript, actor and serial relay."""
import time
from contextlib import closing
from pathlib import Path

from reliops.agent.accounting import Ledger, workload_estimate
from reliops.agent.diagnostics import ProviderFailure, diagnostic, worker_result
from reliops.agent.m2_doc_protocol import M2DocTranscript, request
from reliops.agent.protocol import CONTROL_FRAME, decision
from reliops.agent.relay import run
from reliops.gateway.contract import digest
from reliops.gateway.wire import receive, send

from run_account import Allowance, require


def model_loop(directory, policy, session, exchange):
    with closing(Allowance(directory/'allowance.jsonl')) as account, closing(Ledger(directory/'trace.jsonl')) as trace:
        account.bind(policy)
        stop = min(600, policy['expires_at'] - time.time())
        require(stop > 0, 'authorization expired')
        account.start(stop)
        transcript = M2DocTranscript(session['episode_id'], session['resources'], trace, True, b'')

        def provider(body, seconds, invocation):
            return worker_result(exchange('provider', {'body': body, 'seconds': seconds, 'invocation': invocation,
                                                        'originating_caps': transcript.originating_caps}))

        return run(lambda: exchange('actor_read', None), lambda value: exchange('actor_write', value),
                   lambda value: exchange('gateway', value), provider, transcript, account, session['capability'],
                   attempt=1, price_hash=digest(policy['terms']), seconds=stop, candidate=policy['source_commit'],
                   prices=policy['terms'])


def compatibility(directory, policy, exchange):
    import uuid
    from reliops.agent.m2_doc_protocol import PROFILE
    with closing(Allowance(directory/'allowance.jsonl')) as account:
        account.bind(policy)
        body = request([{'role': 'user', 'content': 'Use the inspect_service tool with target svc.'}], True, b'', compatibility=True)
        estimate = workload_estimate(body, [], direct=True, m2_treatment=(True, b''), m2_profile=PROFILE,
                                     m2_estimate_ceiling=65536, compatibility=True)
        invocation = 'p6_'+uuid.uuid4().hex
        intent = account.reserve_direct(invocation, digest(body), purpose='readiness', candidate=policy['source_commit'],
                                        price_hash=digest(policy['terms']), estimate=estimate, seconds=45, attempt=1)
        account.append('compatibility_input', invocation=invocation, body=body)
        try:
            result = worker_result(exchange('provider', {'body': body, 'seconds': intent['deadline_monotonic']-time.monotonic(),
                                                          'invocation': invocation, 'originating_caps': []}))
        except Exception as exc:
            detail = exc.detail if isinstance(exc, ProviderFailure) else diagnostic(exc, dispatch='unknown')
            account.append('provider_failure', invocation=invocation, diagnostic=detail)
            account.usage(invocation, detail.get('accounting_response', {}), policy['terms'])
            raise
        account.append('provider_result', invocation=invocation, result=result)
        account.verify_result(invocation, result)
        account.usage(invocation, result['response'], policy['terms'])
        account.close_dispatch(invocation, response_recorded=True, status='response_recorded')
        choice = decision(result['response'], direct=True)
        require(choice['kind'] == 'tool' and choice['tool'] == 'inspect_service' and choice['arguments'] == {'target':'svc'},
                'incompatible provider result')
        return {'compatible': True, 'calls': 1}


if __name__ == '__main__':
    end = time.monotonic()+615
    init = receive(0, CONTROL_FRAME, time.monotonic()+10)

    def exchange(role, value):
        send(1, {'role': role, 'value': value}, CONTROL_FRAME, min(end, time.monotonic()+5))
        return receive(0, CONTROL_FRAME, end)

    if init['policy']['purpose'] == 'readiness':
        outcome = compatibility(Path('/audit'), init['policy'], exchange)
    else:
        outcome = model_loop(Path('/audit'), init['policy'], init['session'], exchange)
    send(1, {'role':'done', 'value':outcome}, CONTROL_FRAME, time.monotonic()+5)
