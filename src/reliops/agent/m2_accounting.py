"""M2 uses the existing native accounting and a shared cumulative stage ledger."""
from decimal import Decimal
from pathlib import Path
from .shared_a_accounting import SharedLedger
from .direct_accounting import clock, elapsed
from .m2_policy import authorization, price, charge, need, PROFILE, dispatch_seconds
from reliops.experiments.m12_stage import Stage
from reliops.gateway.contract import digest


class M2Ledger(SharedLedger):
    def bind(self, approval, prices, *, live=True):
        authorization(approval, live=live); price(prices, live=live)
        need(not self.events and approval['price_sha256'] == digest(prices), 'm2_bind')
        return self.append('m2_policy', approval=approval, prices=prices, policy=approval['policy'])

    def policy(self):
        need(self.events and self.events[0]['event'] == 'm2_policy', 'm2_policy_missing')
        p = self.events[0]; authorization(p['approval'], live=False); price(p['prices'], live=False)
        need(p['policy'] == p['approval']['policy'] and p['approval']['price_sha256'] == digest(p['prices']), 'm2_policy_changed')
        need(not any(e['event'] in ('shared_stop', 'direct_policy_amendment', 'reservation') for e in self.events), 'm2_batch_stopped')
        return p

    def active_campaign(self):
        rows = [e for e in self.events if e['event'] == 'm2_readiness_intent']
        need(rows, 'm2_campaign_readiness_intent_missing')
        return rows[-1]['campaign']

    def begin_readiness(self, campaign):
        self.policy(); self.unfinished()
        rows = [e for e in self.events if e['event'] == 'm2_readiness_intent']
        need(campaign == len(rows) + 1 and campaign <= self.policy()['policy']['campaigns_per_batch'], 'm2_readiness_cycle_consumed')
        if rows:
            need(any(e['event'] == 'm2_campaign_closed' and e['campaign'] == campaign - 1 for e in self.events),
                 'm2_prior_campaign_not_closed')
        return self.append('m2_readiness_intent', campaign=campaign, clock=clock())

    def window_remaining(self, *, now=None):
        campaign = self.active_campaign()
        row, = [e for e in self.events if e['event'] == 'm2_readiness_intent' and e['campaign'] == campaign]
        return max(0, 120 - elapsed(row['clock'], now or clock()))

    def ready(self, campaign):
        return any(e['event'] == 'direct_readiness' and e.get('passed') is True and e['campaign'] == campaign for e in self.events)

    def admit_attempt(self, attempt, candidate, namespace, *, root, **_):
        p = self.policy(); self.unfinished()
        old = [e for e in self.events if e['event'] == 'direct_attempt_intent']
        need(type(attempt) is int and attempt == len(old) + 1 and attempt <= 12, 'm2_setup_slot_consumed')
        cell = p['approval']['cells'][attempt - 1]; campaign = self.active_campaign()
        need(candidate == p['approval']['candidate'] and namespace == cell['namespace'] and self.ready(campaign), 'm2_attempt_binding')
        need(str(Path(root).parent) == p['approval']['campaign_paths'][campaign - 1] and
             Path(root).name == 'incident-' + str(attempt), 'm2_attempt_root')
        if old:
            need(any(e['event'] == 'shared_local_cleanup' and e['attempt'] == attempt - 1 for e in self.events), 'm2_prior_cleanup')
        stage = Stage(p['approval']['stage_ledger'])
        try:
            need(any(e['event'] == 'm12_cell' and e['candidate'] == candidate and e['root'] == str(root) for e in stage.events),
                 'm2_setup_not_reserved')
        finally:
            stage.close()
        return self.append('direct_attempt_intent', attempt=attempt, candidate=candidate, namespace=namespace,
                           cell_id=cell['cell_id'], campaign=campaign, root=str(root))

    def reserve_direct(self, invocation, body_hash, *, purpose, candidate, price_hash, estimate, seconds,
                       attempt=0, now=None, **_):
        p = self.policy(); self.unfinished(); now = now or clock(); a = p['approval']; campaign = self.active_campaign()
        if not a['synthetic']:
            dispatch_seconds(a, p['prices'], purpose, seconds, now=now['wall'])
        need(candidate == a['candidate'] and price_hash == a['price_sha256'], 'm2_dispatch_binding')
        need(not self.pending() and not any(e.get('invocation') == invocation for e in self.events), 'm2_pending_or_reused_dispatch')
        need(type(estimate) is int and 0 <= estimate <= p['policy']['workload_estimate'], 'workload_estimate_exceeded')
        need(type(seconds) in (int, float) and 0 < seconds <= 45, 'provider_deadline')
        calls = [e for e in self.events if e['event'] == 'direct_dispatch_intent']
        need(len(calls) < 12 * 32 + 2 * p['policy']['campaigns_per_batch'], 'm2_batch_call_ceiling')
        if purpose == 'preflight':
            need(not any(e['event'] == 'direct_readiness' and e['campaign'] == campaign for e in self.events) and
                 sum(e['purpose'] == purpose and e['campaign'] == campaign for e in calls) < 2 and
                 self.window_remaining(now=now) >= seconds, 'm2_readiness_limit')
            cell_id = 'readiness'; root = None; attempt = 0
        else:
            need(purpose == 'episode' and type(attempt) is int and 1 <= attempt <= 12 and self.ready(campaign), 'm2_episode_purpose')
            start, = [e for e in self.events if e['event'] == 'direct_actor_start' and e['attempt'] == attempt]
            intent, = [e for e in self.events if e['event'] == 'direct_attempt_intent' and e['attempt'] == attempt]
            need(intent['campaign'] == campaign and not any(e['event'] == 'shared_episode_closed' and e['attempt'] == attempt for e in self.events),
                 'm2_closed_episode')
            seconds = min(seconds, start['deadline'] - now['monotonic'], 600 - elapsed(start['clock'], now))
            need(seconds > 0, 'actor_time_limit')
            need(sum(e['attempt'] == attempt and e['purpose'] == purpose for e in calls) < 32, 'model_call_limit')
            cell_id = intent['cell_id']; root = intent['root']
        amount = charge(p['prices'])
        need(self.committed() + amount <= Decimal('25'), 'm2_batch_cash')
        stage = Stage(a['stage_ledger'])
        try:
            hold = stage.reserve_model(invocation, amount, candidate, a['campaign_paths'][campaign - 1],
                                       'readiness' if purpose == 'preflight' else 'episode', root)
        finally:
            stage.close()
        return self.append('direct_dispatch_intent', invocation=invocation, purpose=purpose, profile=a['profile'], provider='OpenAI',
            candidate=candidate, price_sha256=price_hash, input_sha256=body_hash, attempt=attempt, mechanism=cell_id,
            cell_id=cell_id, campaign=campaign, reserved_usd=str(amount), local_workload_estimate=estimate,
            timeout_seconds=seconds, deadline_monotonic=now['monotonic'] + seconds, clock=now, stage_hold_sha256=hold['sha256'])

    def usage(self, invocation, response, prices):
        result = super().usage(invocation, response, prices)
        settlements = [e for e in self.events if e['event'] == 'shared_settlement' and e['invocation'] == invocation]
        if settlements:
            native, = [e for e in self.events if e['event'] == 'provider_result' and e['invocation'] == invocation]
            stage = Stage(self.policy()['approval']['stage_ledger'])
            try:
                stage.settle_model(invocation, Decimal(settlements[0]['gross_usd']), self.path, settlements[0]['sha256'], native['sha256'])
            finally:
                stage.close()
        return result

    def complete(self, evidence):
        self.policy(); self.unfinished()
        closed = [e for e in self.events if e['event'] == 'shared_episode_closed']
        need(len(closed) == 12 and all(e['disposition'] == 'valid' and e['reset_complete'] is True for e in closed) and
             not self.pending() and evidence, 'm2_completion_incomplete')
        return self.append('shared_complete', evidence=evidence, execution_authority_ended=True,
                           model_commitment_upper_usd=str(self.committed()), billing=None)
