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
    def bind_recovery(self, authority, predecessor, prerequisites):
        from .m2_recovery_policy import authority as verify, history, POLICY as selected
        from reliops.memory.verified import checked_bytes
        need(not self.events, 'M2 recovery stage already bound')
        verify(authority); history(predecessor)
        need(set(prerequisites) == {'m1', 'assignments', 'sources', 'admission'}, 'M2 recovery prerequisites')
        for reference in prerequisites.values(): checked_bytes(reference)
        return self.append('m2_recovery_authority', policy=selected, authority=authority,
                           predecessor=predecessor, prerequisites=prerequisites,
                           full_future_startup_reservation_seconds=180000)

    def bind_doc(self, authority, predecessor, prerequisites):
        from .m2_doc_policy import authority as verify, history, POLICY as selected
        from reliops.memory.verified import checked_bytes
        need(not self.events, 'M2-DOC stage already bound')
        verify(authority);history(predecessor)
        need(set(prerequisites)=={'m1','assignments','sources','admission'},'M2-DOC prerequisites')
        for reference in prerequisites.values():checked_bytes(reference)
        return self.append('m2_doc_authority',policy=selected,authority=authority,predecessor=predecessor,prerequisites=prerequisites)

    def bind_successor(self, authority, predecessor, prerequisites):
        from .m2_successor_policy import authority as verify_authority, history, POLICY as successor_policy
        need(not self.events, 'successor stage already bound')
        verify_authority(authority); history(predecessor)
        from reliops.memory.verified import checked_bytes
        need(set(prerequisites)=={'m1','assignments','sources','retired_successor'}, 'M2 successor prerequisites')
        for reference in prerequisites.values(): checked_bytes(reference)
        return self.append('m2_successor_authority', policy=successor_policy, authority=authority,
                           predecessor=predecessor, prerequisites=prerequisites)

    def bind(self, authority, predecessor):
        need(not self.events, 'stage already bound')
        need(predecessor['authority_retired'] is True and predecessor['startups'] >= 12 and
             predecessor['running_seconds'] >= 16792.502962827682, 'retired predecessor required')
        return self.append('m12_authority', policy=POLICY, authority=authority, predecessor=predecessor)

    def policy(self, *, historical=False):
        if self.events and self.events[0]['event'] == 'm2_completion_authority':
            from .m2_completion_policy import stage_policy
            return stage_policy(self.events, historical)
        if self.events and self.events[0]['event'] == 'm2_recovery_authority':
            from .m2_recovery_policy import stage_policy
            return stage_policy(self.events, historical)
        if self.events and self.events[0]['event']=='m2_doc_authority':
            from .m2_doc_policy import authority,history,POLICY as selected
            first=self.events[0];authority(first['authority']);history(first['predecessor'])
            need(type(historical) is bool and first['policy']==selected,'M2-DOC stage policy')
            need(historical or not any(e['event']=='m12_retired' for e in self.events),'M2-DOC authority retired')
            return first
        if self.events and self.events[0]['event']=='m2_successor_authority':
            from .m2_successor_policy import stage_policy
            return stage_policy(self.events, historical)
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
        policy = self.policy()['policy']
        need(stage in ('M1', 'M2'), 'unknown stage')
        need(any(e['event'] == 'm12_qualified' and e['candidate'] == candidate for e in self.events), 'unqualified candidate')
        activations = [e for e in self.events if e['event'] == 'm12_activation']
        if policy['version'] in ('m2-successor-stage-v1','m2-doc-stage-v1','m2-doc-recovery-stage-v1','m2-doc-completion-stage-v1'):
            need(stage=='M2' and len(activations)<policy['activations'] and
                 not any(e['candidate']==candidate for e in activations), 'M2 successor activation ceiling/reuse')
        need(not any(e['plan'] == plan for e in activations), 'plan already activated')
        if activations:
            need(predecessor_closeout, 'independent predecessor closeout required')
        if stage == 'M2':
            need((self.events[0]['event'] in ('m2_successor_authority','m2_doc_authority','m2_recovery_authority','m2_completion_authority') and self.events[0]['prerequisites']['m1']) or
                 any(e['event'] == 'm12_m1_admitted' for e in self.events), 'M1 admission required before M2')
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
        if self.events[0]['event'] in ('m2_recovery_authority','m2_completion_authority'):
            from .m2_recovery_policy import lifecycle_admitted
            lifecycle_admitted(self, candidate)
            campaigns = [e for e in self.events if e['event'] == 'm12_campaign' and e['candidate'] == candidate]
            need(campaigns and campaigns[-1]['kind'] == 'research'
                 and str(root).startswith(campaigns[-1]['campaign'] + '/'), 'cell outside research campaign')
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
        if self.events[0]['event'] == 'm2_completion_authority':
            need(not any(e['event'] == 'm2_completion_predispatch_failure' and e['candidate'] == candidate
                         for e in self.events), 'failed completion candidate cannot dispatch')
        return activations[-1]

    def reserve_model(self, invocation, amount, candidate, campaign, purpose, cell):
        p = self.policy()
        if self.events[0]['event'] in ('m2_recovery_authority','m2_completion_authority'):
            from .m2_recovery_policy import research_dispatch
            research_dispatch(self, candidate, campaign)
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

    def campaign(self, candidate, campaign, *, kind='research'):
        if self.events[0]['event'] in ('m2_recovery_authority','m2_completion_authority'):
            from .m2_recovery_policy import campaign as reserve
            return reserve(self, candidate, campaign, kind)
        need(kind == 'research', 'legacy campaign type changed')
        policy = self.policy()['policy']; self.active(candidate, 'M2')
        from .m2_successor_policy import POLICY as successor_policy
        from .m2_doc_policy import POLICY as doc_policy
        need(policy in (AMENDED_POLICY, successor_policy, doc_policy), 'M2 requires amended authority')
        if policy in (successor_policy,doc_policy):
            need(sum(e['event']=='m12_campaign' and e['candidate']==candidate for e in self.events)<4,
                 'M2 four campaigns per candidate')
        consumed = {e['campaign'] for e in self.events if e['event'] in ('m12_start', 'm12_campaign')}
        need(str(campaign) not in consumed and len(consumed) < policy['startups'], 'campaign limit/reuse')
        settled = {e['campaign'] for e in self.events if e['event'] == 'm12_running_settled'}
        closed = {e['campaign'] for e in self.events if e['event'] == 'm12_campaign_closed'}
        # A failed predecessor remains failed. Only the independently verified
        # successor activation may discharge this *entry* obligation, for this
        # candidate and this exact predecessor campaign.
        reconciled = {e['campaign'] for e in self.events
                      if e['event'] == 'm12_failed_campaign_successor'
                      and e['candidate'] == candidate}
        need(all(e['campaign'] in settled for e in self.events if e['event'] == 'm12_start') and
             all(e['campaign'] in closed | reconciled for e in self.events if e['event'] == 'm12_campaign'), 'prior campaign not safely closed')
        return self.append('m12_campaign', candidate=candidate, campaign=str(campaign),
                           reservation={'normal_seconds':7200, 'fallback_seconds':1800})

    def failed_campaign_successor(self, candidate, evidence, verified):
        """Record trusted independent successor verification, never admission."""
        import json
        from reliops.memory.verified import checked_bytes
        self.policy()
        activation = self.active(candidate, 'M2')
        record = json.loads(checked_bytes(evidence))
        need(record['version'] == verified['version'] == 'm2-terminal-parent-successor-v1' and
             record['classification'] == verified['classification'] == 'trusted_terminal_parent_publication_defect' and
             activation['predecessor_closeout'] == evidence, 'failed campaign successor binding')
        need(verified['fresh_handoff_verified'] is True and verified['predecessor_admitted'] is False and
             verified['failed_audit_recertified'] is False and verified['original_admission_failure_reproduced'] is True and
             verified['prior_reset_completed'] is True and verified['prior_final_witness_completed'] is True,
             'failed campaign successor incomplete')
        campaign = record['campaign']
        prior = [e for e in self.events if e['event'] == 'm12_campaign' and e['campaign'] == campaign]
        settled = [e for e in self.events if e['event'] == 'm12_running_settled' and e['campaign'] == campaign]
        need(len(prior) == len(settled) == 1 and prior[0]['candidate'] == verified['previous_candidate'] != candidate and
             settled[0]['running_seconds'] == verified['settlement']['running_seconds'] and
             settled[0]['proof'] == record['power'] and settled[0]['stopped_at'] == verified['power_verified_at'],
             'failed campaign predecessor/settlement differs')
        need(not any(e['event'] == 'm12_campaign_closed' and e['campaign'] == campaign for e in self.events) and
             not any(e['event'] == 'm12_failed_campaign_successor' and e['candidate'] == candidate
                     and e['campaign'] == campaign for e in self.events), 'failed campaign successor reuse')
        return self.append('m12_failed_campaign_successor', version='m12-failed-campaign-entry-v1',
                           candidate=candidate, campaign=campaign, evidence=evidence,
                           verification_sha256=digest(verified), predecessor_admitted=False,
                           historical_audit_recertified=False)

    def doc_failed_campaign_successor(self, candidate, evidence, verified):
        """Admit bounded remediation entry, never certify the old missing reset."""
        import json
        from reliops.memory.verified import checked_bytes
        need(self.policy()['policy']['version']=='m2-doc-stage-v1','M2-DOC successor authority')
        activation=self.active(candidate,'M2');record=json.loads(checked_bytes(evidence))
        need(record['version']==verified['version']=='m2-doc-observation-successor-v1' and
             record['classification']==verified['classification']=='trusted_common_observation_profile_omission' and
             activation['predecessor_closeout']==evidence and verified['predecessor_admitted'] is False and
             verified['historical_reset_completed'] is False and verified['historical_final_witness_completed'] is False and
             verified['cleanup_required']==record['cleanup'],'M2-DOC failed successor binding')
        campaign=record['campaign']
        prior=[e for e in self.events if e['event']=='m12_campaign' and e['campaign']==campaign]
        settled=[e for e in self.events if e['event']=='m12_running_settled' and e['campaign']==campaign]
        need(len(prior)==len(settled)==1 and prior[0]['candidate']==verified['previous_candidate']!=candidate and
             settled[0]['proof']==record['power'] and settled[0]['running_seconds']==verified['settlement']['running_seconds'] and
             settled[0]['stopped_at']==verified['power_verified_at'],'M2-DOC predecessor settlement')
        need(not any(e['event']=='m12_failed_campaign_successor' and e['candidate']==candidate for e in self.events),
             'M2-DOC successor reuse')
        return self.append('m12_failed_campaign_successor',version='m2-doc-remediation-entry-v1',candidate=candidate,
                           campaign=campaign,evidence=evidence,verification_sha256=digest(verified),
                           predecessor_admitted=False,historical_audit_recertified=False,
                           cleanup_required_before_gate_b=True)

    def doc_pause_successor(self, candidate, evidence, verified):
        """Prospective owner-approved entry; both predecessor campaigns stay failed."""
        import json
        from reliops.memory.verified import checked_bytes
        need(self.policy()['policy']['version']=='m2-doc-stage-v1','pause stage authority')
        activation=self.active(candidate,'M2');record=json.loads(checked_bytes(evidence))
        need(record['version']==verified['version']=='m2-doc-pause-successor-v1' and
             record['classification']==verified['classification']=='owner_approved_pause_recovery' and
             activation['predecessor_closeout']==evidence and verified['predecessor_admitted'] is False and
             verified['failed_audit_recertified'] is False and verified['allocated_cells']==0 and
             verified['cleanup_required']==record['cleanup'],'pause successor binding')
        expected=[(record['campaign'],record['power'],verified['settlement'],verified['previous_candidate']),
                  (verified['original_campaign'],verified['original_power'],
                   verified['retained_predecessor']['settlement'],verified['retained_predecessor']['previous_candidate'])]
        for campaign,power,settlement,previous in expected:
            prior=[e for e in self.events if e['event']=='m12_campaign' and e['campaign']==campaign]
            settled=[e for e in self.events if e['event']=='m12_running_settled' and e['campaign']==campaign]
            need(len(prior)==len(settled)==1 and prior[0]['candidate']==previous!=candidate and
                 settled[0]['proof']==power and settled[0]['running_seconds']==settlement['running_seconds'] and
                 settled[0]['stopped_at']==settlement['stopped_at'],'pause predecessor accounting differs')
            if campaign==record['campaign']:
                need(settled[0]['kind']=='m2-doc-full-reservation-v1' and settled[0]['running_seconds']==9000,
                     'pause full reservation absent')
            need(not any(e['event']=='m12_failed_campaign_successor' and e['candidate']==candidate
                         and e['campaign']==campaign for e in self.events),'pause successor reuse')
        for campaign,_,_,_ in expected:
            self.append('m12_failed_campaign_successor',version='m2-doc-pause-entry-v1',candidate=candidate,
                        campaign=campaign,evidence=evidence,verification_sha256=digest(verified),
                        predecessor_admitted=False,historical_audit_recertified=False,
                        cleanup_required_before_gate_b=True)

    def doc_access_successor(self, candidate, evidence, verified):
        """Carry three failed predecessors without reopening or admitting them."""
        import json
        from reliops.memory.verified import checked_bytes
        need(self.policy()['policy']['version']=='m2-doc-stage-v1','API access stage authority')
        activation=self.active(candidate,'M2');record=json.loads(checked_bytes(evidence))
        need(record['version']==verified['version']=='m2-doc-api-access-successor-v1' and
             record['classification']==verified['classification']=='host_egress_api_allowlist_mismatch' and
             activation['predecessor_closeout']==evidence and verified['predecessor_admitted'] is False and
             verified['failed_audit_recertified'] is False and verified['allocated_cells']==0 and
             verified['cleanup_required']==record['cleanup'],'API access successor binding')
        predecessors=verified['predecessors']
        need(len(predecessors)==len({p['campaign'] for p in predecessors})==3 and
             predecessors[0]['campaign']==record['campaign'] and predecessors[0]['power']==record['power'],
             'API access predecessor membership')
        for item in predecessors:
            campaign=item['campaign'];settlement=item['settlement']
            prior=[e for e in self.events if e['event']=='m12_campaign' and e['campaign']==campaign]
            settled=[e for e in self.events if e['event']=='m12_running_settled' and e['campaign']==campaign]
            need(len(prior)==len(settled)==1 and prior[0]['candidate']==item['candidate']!=candidate and
                 settled[0]['proof']==item['power'] and settled[0]['running_seconds']==settlement['running_seconds'] and
                 settled[0]['stopped_at']==settlement['stopped_at'],'API access predecessor accounting differs')
            need(not any(e['event']=='m12_failed_campaign_successor' and e['candidate']==candidate and
                         e['campaign']==campaign for e in self.events),'API access successor reused')
        for item in predecessors:
            self.append('m12_failed_campaign_successor',version='m2-doc-api-access-entry-v1',candidate=candidate,
                        campaign=item['campaign'],evidence=evidence,verification_sha256=digest(verified),
                        predecessor_admitted=False,historical_audit_recertified=False,
                        cleanup_required_before_gate_b=True)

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
