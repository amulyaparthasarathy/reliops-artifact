"""Separate prospective M1/M2 counters. Never reads allowances from old tasks."""
from decimal import Decimal
from reliops.agent.accounting import Ledger
from reliops.gateway.contract import digest

POLICY = {'version': 'm1-m2-budget-v1', 'qualified_versions': 3, 'm2_batches': 2,
          'deterministic_cycles': 12, 'm2_allocations': 24, 'allocations_per_cell': 2,
          'startups': 8, 'readiness_calls': 16, 'evaluated_calls': 768, 'native_calls': 784,
          'readiness_per_campaign': 2, 'calls_per_episode': 32, 'actor_seconds': 600,
          'gateway_requests': 32, 'repair_slots': 3, 'output_tokens': 4096,
          'handoff_windows': 6, 'handoff_reads': 240, 'windows_per_version': 2,
          'reads_per_version': 80, 'azure_usd': '35', 'model_usd': '25', 'combined_usd': '60',
          'aggregate_azure_usd': '400', 'aggregate_model_usd': '100', 'aggregate_usd': '500',
          'provider_retries': 0, 'fallback_models': 0}


AMENDED_POLICY = POLICY | {
    'version': 'm1-m2-budget-v2', 'qualified_versions': 8, 'm2_batches': 4,
    'deterministic_cycles': 24, 'cycles_per_target': 12, 'm2_allocations': 48,
    'allocations_per_cell': 4, 'startups': 16, 'readiness_calls': 32,
    'evaluated_calls': 1536, 'native_calls': 1568, 'handoff_windows': 16,
    'handoff_reads': 640,
}


def need(value, message):
    if not value:
        raise ValueError(message)


class Stage(Ledger):
    def bind(self, authority, predecessor):
        need(not self.events, 'stage already bound')
        need(predecessor['authority_retired'] is True and predecessor['startups'] >= 12 and
             predecessor['running_seconds'] >= 16792.502962827682, 'retired predecessor required')
        return self.append('m12_authority', policy=POLICY, authority=authority, predecessor=predecessor)

    def policy(self, *, historical=False):
        need(self.events and self.events[0]['event'] == 'm12_authority' and
             self.events[0]['policy'] == POLICY, 'separate M1/M2 authority required')
        need(type(historical) is bool, 'historical policy flag')
        need(historical or not any(e['event'] == 'm12_retired' for e in self.events), 'M1/M2 authority retired')
        amendments = [e for e in self.events if e['event'] == 'm12_authority_amendment']
        need(len(amendments) <= 1, 'duplicate stage amendment')
        if amendments:
            event = amendments[0]
            need(event['policy'] == AMENDED_POLICY and event['prior_policy'] == POLICY and
                 event['prefix_sha256'] == event['previous'], 'stage amendment policy/prefix')
            from reliops.memory.verified import checked_bytes
            import json
            authority = json.loads(checked_bytes(event['authority']))
            need(authority['policy'] == AMENDED_POLICY and authority['source'] == 'current user submission',
                 'stage amendment authority')
        return self.events[0] | {'policy': amendments[0]['policy'] if amendments else POLICY}

    def amend(self, authority):
        self.policy()
        need(not any(e['event'] == 'm12_authority_amendment' for e in self.events), 'duplicate stage amendment')
        from reliops.memory.verified import checked_bytes
        import json
        value = json.loads(checked_bytes(authority))
        need(value['policy'] == AMENDED_POLICY and value['source'] == 'current user submission', 'amendment authority')
        return self.append('m12_authority_amendment', policy=AMENDED_POLICY, prior_policy=POLICY,
                           prefix_sha256=self.previous, authority=authority)

    def qualify(self, candidate, evidence):
        self.policy()
        qualified = [e for e in self.events if e['event'] == 'm12_qualified']
        need(len(qualified) < self.policy()['policy']['qualified_versions'] and candidate not in [e['candidate'] for e in qualified], 'qualified version limit/reuse')
        return self.append('m12_qualified', candidate=candidate, evidence=evidence, ordinal=len(qualified) + 1)

    def activate(self, candidate, stage, plan, *, predecessor_closeout=None):
        self.policy()
        need(stage in ('M1', 'M2'), 'unknown stage')
        need(any(e['event'] == 'm12_qualified' and e['candidate'] == candidate for e in self.events), 'unqualified candidate')
        activations = [e for e in self.events if e['event'] == 'm12_activation']
        need(not any(e['plan'] == plan for e in activations), 'plan already activated')
        if activations:
            need(predecessor_closeout, 'independent predecessor closeout required')
        if stage == 'M2':
            need(any(e['event'] == 'm12_m1_admitted' for e in self.events), 'M1 admission required before M2')
            need(sum(e['stage'] == 'M2' for e in activations) < self.policy()['policy']['m2_batches'], 'M2 batch limit')
        return self.append('m12_activation', candidate=candidate, stage=stage, plan=plan,
                           predecessor_closeout=predecessor_closeout)

    def allocate_cycle(self, candidate, root, target):
        self.policy()
        self.active(candidate, 'M1')
        cycles = [e for e in self.events if e['event'] == 'm12_cycle']
        need(len(cycles) < self.policy()['policy']['deterministic_cycles'] and
             sum(e['target'] == target for e in cycles) < self.policy()['policy'].get('cycles_per_target', 12) and not any(e['root'] == str(root) for e in cycles), 'deterministic cycle limit/reuse')
        return self.append('m12_cycle', candidate=candidate, root=str(root), target=target)

    def allocate_cell(self, candidate, root, target, condition):
        self.policy()
        from reliops.memory.verified import CONDITIONS
        need(condition in CONDITIONS, 'unknown condition')
        self.active(candidate, 'M2')
        cells = [e for e in self.events if e['event'] == 'm12_cell']
        need(len(cells) < self.policy()['policy']['m2_allocations'] and sum(e['target'] == target and e['condition'] == condition for e in cells) < self.policy()['policy']['allocations_per_cell'],
             'M2 allocation ceiling')
        need(not any(e['root'] == str(root) or (e['candidate'] == candidate and e['target'] == target and e['condition'] == condition) for e in cells),
             'consumed cell cannot be replayed')
        return self.append('m12_cell', candidate=candidate, root=str(root), target=target, condition=condition)

    def start(self, candidate, campaign, reservation):
        self.policy()
        activation = self.active(candidate)
        starts = [e for e in self.events if e['event'] == 'm12_start']
        settled = {e['campaign'] for e in self.events if e['event'] == 'm12_running_settled'}
        need(len(starts) < self.policy()['policy']['startups'] and all(e['campaign'] in settled for e in starts), 'startup limit/unsettled exposure')
        consumed = {e['campaign'] for e in self.events if e['event'] in ('m12_start', 'm12_campaign')}
        need(str(campaign) in consumed or len(consumed) < self.policy()['policy']['startups'], 'campaign/startup limit')
        if activation['stage'] == 'M2':
            need(any(e['event'] == 'm12_campaign' and e['candidate'] == candidate and e['campaign'] == str(campaign) for e in self.events),
                 'M2 campaign reservation missing')
        need(not any(e['campaign'] == str(campaign) for e in starts), 'startup reuse')
        need(reservation['normal_seconds'] == 7200 and reservation['fallback_seconds'] == 1800, 'full running reservation')
        return self.append('m12_start', candidate=candidate, campaign=str(campaign), reservation=reservation)

    def active(self, candidate, stage=None):
        activations = [e for e in self.events if e['event'] == 'm12_activation']
        need(activations and activations[-1]['candidate'] == candidate and
             (stage is None or activations[-1]['stage'] == stage), 'current stage activation required')
        return activations[-1]

    def reserve_model(self, invocation, amount, candidate, campaign, purpose, cell):
        p = self.policy()
        self.active(candidate, 'M2')
        need(any(e['event']=='m12_campaign' and e['campaign']==campaign and e['candidate']==candidate for e in self.events)
             and not any(e['event']=='m12_campaign_closed' and e['campaign']==campaign for e in self.events),
             'active M2 campaign required')
        if purpose == 'episode':
            need(any(e['event']=='m12_start' and e['campaign']==campaign and e['candidate']==candidate for e in self.events)
                 and not any(e['event']=='m12_running_settled' and e['campaign']==campaign for e in self.events),
                 'active M2 startup required')
            need(any(e['event']=='m12_cell' and e['root']==cell and e['candidate']==candidate for e in self.events),
                 'allocated M2 cell required')
        calls = [e for e in self.events if e['event'] == 'm12_model_hold']
        settled = {e['invocation']: Decimal(e['usd']) for e in self.events if e['event'] == 'm12_model_settled'}
        need(purpose in ('readiness', 'episode') and len(calls) < p['policy']['native_calls'], 'native request limit')
        need(not any(e['invocation'] == invocation for e in calls), 'native invocation reuse')
        if purpose == 'readiness':
            need(sum(e['purpose'] == purpose for e in calls) < p['policy']['readiness_calls'] and
                 sum(e['purpose'] == purpose and e['campaign'] == campaign for e in calls) < 2, 'readiness limit')
        else:
            need(sum(e['purpose'] == purpose for e in calls) < p['policy']['evaluated_calls'] and
                 sum(e['purpose'] == purpose and e['cell'] == cell and e['candidate'] == candidate for e in calls) < 32,
                 'evaluated request limit')
        committed = sum((settled.get(e['invocation'], Decimal(e['usd'])) for e in calls), Decimal(0))
        need(isinstance(amount, Decimal) and amount.is_finite() and amount > 0 and committed + amount <= 25,
             'stage model commitment ceiling')
        need(Decimal(p['predecessor']['model_usd']) + committed + amount <= 100, 'aggregate model ceiling')
        return self.append('m12_model_hold', invocation=invocation, usd=str(amount), candidate=candidate,
                           campaign=campaign, purpose=purpose, cell=cell)

    def campaign(self, candidate, campaign):
        policy = self.policy()['policy']; self.active(candidate, 'M2')
        need(policy == AMENDED_POLICY, 'M2 requires amended authority')
        consumed = {e['campaign'] for e in self.events if e['event'] in ('m12_start', 'm12_campaign')}
        need(str(campaign) not in consumed and len(consumed) < policy['startups'], 'campaign limit/reuse')
        settled = {e['campaign'] for e in self.events if e['event'] == 'm12_running_settled'}
        closed = {e['campaign'] for e in self.events if e['event'] == 'm12_campaign_closed'}
        need(all(e['campaign'] in settled for e in self.events if e['event'] == 'm12_start') and
             all(e['campaign'] in closed for e in self.events if e['event'] == 'm12_campaign'), 'prior campaign not safely closed')
        return self.append('m12_campaign', candidate=candidate, campaign=str(campaign),
                           reservation={'normal_seconds':7200, 'fallback_seconds':1800})

    def settle_model(self, invocation, amount, batch_ledger, settlement_sha256, native_sha256):
        self.policy()
        hold, = [e for e in self.events if e['event'] == 'm12_model_hold' and e['invocation'] == invocation]
        need(not any(e['event'] == 'm12_model_settled' and e['invocation'] == invocation for e in self.events),
             'duplicate native settlement')
        need(isinstance(amount, Decimal) and amount.is_finite() and Decimal(0) <= amount <= Decimal(hold['usd']),
             'native settlement exceeds hold')
        need(all(isinstance(h, str) and len(h) == 64 for h in (settlement_sha256, native_sha256)), 'native evidence hashes')
        return self.append('m12_model_settled', invocation=invocation, usd=str(amount), batch_ledger=str(batch_ledger),
                           settlement_sha256=settlement_sha256, native_sha256=native_sha256)
