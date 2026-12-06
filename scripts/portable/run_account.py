"""One fresh, non-transferable allowance; never credit an uncertain call back."""
import os
import re
import time
from decimal import Decimal

from reliops.agent.accounting import Blocked, Ledger
from reliops.agent.direct_profile import selected_model
from reliops.gateway.contract import digest


def require(value, message):
    if not value:
        raise Blocked(message)


def sync_directory(path):
    descriptor = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class Allowance(Ledger):
    def bind(self, policy):
        require(not self.events, 'allowance already bound; no retry')
        self.append('fresh_policy', policy=policy)
        sync_directory(self.path.parent)

    def policy(self):
        require(self.events and self.events[0]['event'] == 'fresh_policy', 'missing fresh allowance')
        return {'policy': {'workload_estimate': 65536}, **self.events[0]['policy']}

    def start(self, seconds):
        require(not any(event['event'] == 'direct_actor_start' for event in self.events), 'actor already started')
        now = time.monotonic()
        return self.append('direct_actor_start', attempt=1, clock={'monotonic': now}, deadline=now + seconds)

    def pending(self):
        closed = {event['invocation'] for event in self.events if event['event'] == 'dispatch_closed'}
        return [event for event in self.events if event['event'] == 'dispatch_intent' and event['invocation'] not in closed]

    def reserve_direct(self, invocation, input_hash, *, purpose, candidate, price_hash, estimate, seconds, attempt):
        policy = self.policy()
        require(not self.pending(), 'inflight_or_interrupted_dispatch')
        require(purpose == policy['purpose'] and attempt == 1 and candidate == policy['source_commit'] and
                price_hash == digest(policy['terms']) and re.fullmatch(r'p6_[a-f0-9]{32}', invocation), 'reservation binding')
        prior = [event for event in self.events if event['event'] == 'dispatch_intent']
        require(not any(event['invocation'] == invocation for event in prior), 'duplicate invocation')
        require(len(prior) < policy['request_limit'], 'model_call_limit')
        require(0 < seconds <= 45 and type(estimate) is int and 0 <= estimate <= 65536, 'dispatch bound')
        hold = Decimal(policy['terms']['request_hold_usd'])
        require((len(prior) + 1) * hold <= Decimal(policy['terms']['allocated_usd']), 'task_call_or_cost_limit')
        remaining = policy['expires_at'] - time.time()
        require(remaining > 0, 'authorization expired')
        return self.append('dispatch_intent', invocation=invocation, purpose=purpose, input_sha256=input_hash,
                           estimate=estimate, reserved_usd=str(hold), deadline_monotonic=time.monotonic()+min(seconds, remaining))

    def verify_result(self, invocation, result):
        response = result['response']
        require(result.get('native_dispatches') == 1 and result.get('provider') == 'OpenAI' and
                result.get('client_request_id') == invocation and result.get('request_id') and
                result.get('provider_response_id') == response.get('id') and response.get('id') and
                selected_model(response.get('model')) and response.get('service_tier') == 'default',
                'provider identity or dispatch count differs')

    def usage(self, invocation, response, prices):
        require(prices == self.policy()['terms'] and [item['invocation'] for item in self.pending()] == [invocation],
                'usage binding differs')
        usage = response.get('usage') or {}
        self.append('usage_observed', invocation=invocation, usage=usage, confirmed_debit_usd=None)
        if response.get('id'):
            tokens = [usage.get(key) for key in ('input_tokens', 'output_tokens', 'total_tokens')]
            require(all(type(value) is int and value >= 0 for value in tokens) and
                    sum(tokens[:2]) == tokens[2] and tokens[1] <= 4096 and
                    tokens[0] <= prices.get('maximum_input_tokens',1050000), 'missing, excessive or inconsistent provider usage')

    def close_dispatch(self, invocation, *, response_recorded, status):
        require(response_recorded and status == 'response_recorded' and
                [item['invocation'] for item in self.pending()] == [invocation], 'dispatch closure differs')
        self.append('dispatch_closed', invocation=invocation, status=status)
