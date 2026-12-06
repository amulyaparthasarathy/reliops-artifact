"""Finite, durable shared-A commitments; no historical amendment or retry lane."""
import time
from decimal import Decimal
from reliops.gateway.contract import digest
from .accounting import Ledger, Blocked
from .direct_accounting import clock, elapsed
from .shared_a_policy import POLICY, RESEARCH_POLICY, valid_policy, PROFILE, need, authorization, price, charge


class SharedLedger(Ledger):
    def reserve(self,*args,**kwargs):raise Blocked('historical_reservation_forbidden')
    def metadata_reserve(self,*args,**kwargs):raise Blocked('shared_metadata_forbidden')
    def reserve_catalog(self,*args,**kwargs):raise Blocked('shared_metadata_forbidden')

    def bind(self, approval, prices, *, live=True):
        authorization(approval,live=live);price(prices,live=live)
        need(approval['price_sha256']==digest(prices),'shared_price_changed')
        need(not self.events,'shared_ledger_already_bound')
        return self.append('shared_policy',approval=approval,prices=prices,policy=approval['policy'])

    def policy(self):
        need(self.events and self.events[0]['event']=='shared_policy' and
             valid_policy(self.events[0]['policy']) and self.events[0]['policy']==self.events[0]['approval']['policy'],'shared_policy_missing')
        entry=self.events[0]
        authorization(entry['approval'],live=False);price(entry['prices'],live=False)
        need(entry['approval']['price_sha256']==digest(entry['prices']),'shared_price_changed')
        need(not any(e['event'] in ('direct_policy_amendment','reservation','shared_stop') for e in self.events),
             'shared_task_stopped_or_foreign_policy')
        return entry

    def unfinished(self):
        need(not any(e['event']=='shared_complete' for e in self.events),'shared_authority_retired')

    def complete(self, evidence):
        self.policy();self.unfinished()
        closed=[e for e in self.events if e['event']=='shared_episode_closed']
        need(len(closed)==2 and all(e['disposition']=='valid' and e['reset_complete'] is True for e in closed)
             and not self.pending() and evidence,'shared_completion_incomplete')
        return self.append('shared_complete',evidence=evidence,execution_authority_ended=True,
                           model_commitment_upper_usd=str(self.committed()),billing=None)

    def committed(self, mechanism=None):
        settled={e['invocation']:Decimal(e['gross_usd']) for e in self.events if e['event']=='shared_settlement'}
        return sum((settled.get(e['invocation'],Decimal(e['reserved_usd'])) for e in self.events
                    if e['event']=='direct_dispatch_intent' and (mechanism is None or e['mechanism']==mechanism)),Decimal(0))

    def pending(self):
        closed={e['invocation'] for e in self.events if e['event']=='direct_dispatch_closed'}
        return [e for e in self.events if e['event']=='direct_dispatch_intent' and e['invocation'] not in closed]

    def window_remaining(self, *, now=None):
        starts=[e for e in self.events if e['event']=='shared_readiness_start']
        return max(0,120-elapsed(starts[0]['clock'],now or clock())) if starts else 120

    def admit_attempt(self, attempt, candidate, namespace, **_):
        p=self.policy();self.unfinished();old=[e for e in self.events if e['event']=='direct_attempt_intent']
        need(type(attempt) is int and attempt==len(old)+1 and attempt<=2,'shared_mechanism_slot_consumed')
        need(candidate==p['approval']['candidate'] and namespace and
             not any(e['namespace']==namespace for e in old),'shared_attempt_binding')
        need(any(e['event']=='direct_readiness' and e.get('passed') is True and e['candidate']==candidate for e in self.events),
             'shared_readiness_required')
        if old:
            need(any(e['event']=='shared_local_cleanup' and e['attempt']==old[-1]['attempt'] and e.get('evidence') for e in self.events),'shared_prior_cleanup_required')
        return self.append('direct_attempt_intent',attempt=attempt,candidate=candidate,namespace=namespace,
                           mechanism=POLICY['mechanisms'][attempt-1])

    def start_actor(self, attempt, candidate, deadline):
        self.policy();self.unfinished()
        need(any(e['event']=='direct_attempt_intent' and e['attempt']==attempt and e['candidate']==candidate for e in self.events) and
             not any(e['event']=='direct_actor_start' and e['attempt']==attempt for e in self.events), 'shared_actor_not_admitted')
        if attempt>1:
            need(any(e['event']=='shared_episode_closed' and e['attempt']==attempt-1 and e['reset_complete'] is True
                     for e in self.events),'shared_prior_reset_required')
        need(0<deadline-time.monotonic()<=600,'shared_actor_deadline')
        return self.append('direct_actor_start',attempt=attempt,candidate=candidate,deadline=deadline,clock=clock())

    def close_episode(self, attempt, *, disposition, reset_complete, evidence):
        self.policy()
        need(any(e['event']=='direct_attempt_intent' and e['attempt']==attempt for e in self.events) and
             not any(e['event']=='shared_episode_closed' and e['attempt']==attempt for e in self.events), 'shared_episode_close')
        need(disposition in ('valid','invalid_setup','incomplete') and evidence,'shared_episode_disposition')
        self.append('shared_episode_closed',attempt=attempt,disposition=disposition,reset_complete=reset_complete,evidence=evidence)
        if disposition!='valid' or reset_complete is not True:self.append('shared_stop',reason='incomplete_episode_or_reset')

    def reserve_direct(self, invocation, body_hash, *, purpose, candidate, price_hash,
                       estimate, seconds, attempt=0, now=None, **_):
        p=self.policy();self.unfinished();now=now or clock();approval=p['approval']
        if not approval['synthetic']:
            from .shared_a_policy import dispatch_seconds
            dispatch_seconds(approval,p['prices'],purpose,seconds,now=now['wall'])
        need(candidate==approval['candidate'] and price_hash==approval['price_sha256'],'shared_dispatch_binding')
        need(not self.pending(),'inflight_or_interrupted_dispatch')
        need(not any(e.get('invocation')==invocation for e in self.events),'invocation_reused')
        need(type(estimate) is int and 0<=estimate<=32768,'workload_estimate_exceeded')
        need(type(seconds) in (int,float) and 0<seconds<=45,'provider_deadline')
        calls=[e for e in self.events if e['event']=='direct_dispatch_intent']
        need(len(calls)<66,'task_call_or_cost_limit')
        if purpose=='preflight':
            need(sum(e['purpose']=='preflight' for e in calls)<2 and not any(e['event']=='direct_attempt_intent' for e in self.events),
                 'shared_readiness_call_limit')
            need(self.window_remaining(now=now)>=seconds,'shared_readiness_deadline')
            mechanism='readiness'
            if not any(e['event']=='shared_readiness_start' for e in self.events):self.append('shared_readiness_start',clock=now)
        else:
            need(purpose=='episode' and type(attempt) is int and attempt in (1,2),'shared_purpose')
            starts=[e for e in self.events if e['event']=='direct_actor_start' and e['attempt']==attempt]
            need(len(starts)==1,'actor_time_limit')
            seconds=min(seconds,starts[0]['deadline']-now['monotonic'],600-elapsed(starts[0]['clock'],now))
            need(seconds>0,'actor_time_limit')
            need(not any(e['event']=='shared_episode_closed' and e['attempt']==attempt for e in self.events),'shared_episode_closed')
            need(sum(e['attempt']==attempt and e['purpose']=='episode' for e in calls)<32,'model_call_limit')
            mechanism=POLICY['mechanisms'][attempt-1]
        bound=charge(p['prices'])
        need(self.committed()+bound<=Decimal(p['policy']['ceiling_usd']),'task_call_or_cost_limit')
        if p['policy']==RESEARCH_POLICY:
            from .research_accounting import reserve
            reserve(approval['research_budget'],invocation,bound,approval['candidate'],str(self.path),body_hash)
        return self.append('direct_dispatch_intent',invocation=invocation,purpose=purpose,profile=PROFILE,provider='OpenAI',
            candidate=candidate,price_sha256=price_hash,input_sha256=body_hash,attempt=attempt,mechanism=mechanism,
            reserved_usd=str(bound),local_workload_estimate=estimate,timeout_seconds=seconds,
            deadline_monotonic=now['monotonic']+seconds,clock=now)

    def verify_result(self, invocation, result):
        from .direct_profile import selected_model
        response=result.get('response',{})
        need(result.get('native_dispatches')==1 and result.get('provider')=='OpenAI' and
             result.get('client_request_id')==invocation and result.get('request_id') and
             result.get('provider_response_id')==response.get('id') and response.get('id') and
             selected_model(response.get('model')) and response.get('service_tier')=='default',
             'shared_provider_identity_incomplete')

    def usage(self, invocation, response, prices):
        p=self.policy();need(digest(prices)==digest(p['prices']),'shared_price_changed')
        intents=[e for e in self.events if e['event']=='direct_dispatch_intent' and e['invocation']==invocation]
        need(len(intents)==1 and not any(e['event']=='shared_settlement' and e['invocation']==invocation for e in self.events),
             'shared_settlement_without_unique_intent')
        usage=response.get('usage');amount=None
        recorded=[e['result'] for e in self.events if e['event']=='provider_result' and e['invocation']==invocation]
        identified=(len(recorded)==1 and recorded[0].get('provider')=='OpenAI' and
                    recorded[0].get('native_dispatches')==1 and recorded[0].get('client_request_id')==invocation and
                    recorded[0].get('provider_response_id')==response.get('id') and recorded[0].get('response')==response)
        if identified:
            try:self.verify_result(invocation,recorded[0])
            except Blocked:identified=False
        if identified and isinstance(usage,dict) and response.get('id'):
            i,o,t=[usage.get(k) for k in ('input_tokens','output_tokens','total_tokens')]
            if all(type(x) is int and x>=0 for x in (i,o,t)) and t==i+o:
                try:amount=charge(prices,i,o)
                except Blocked:
                    self.append('shared_stop',reason='provider_usage_bound');raise
        if amount is not None:
            need(amount<=Decimal(intents[0]['reserved_usd']),'shared_settlement_exceeds_reservation')
            receipt=self.append('shared_settlement',invocation=invocation,gross_usd=str(amount),response_id=response['id'],
                        accounting='conservative_usage_upper_bound_not_invoice')
            if p['policy']==RESEARCH_POLICY:
                from .research_accounting import settle
                native,=[e for e in self.events if e['event']=='provider_result' and e['invocation']==invocation]
                settle(p['approval']['research_budget'],invocation,amount,str(self.path),receipt['sha256'],native['sha256'])
        return self.append('direct_usage',invocation=invocation,accounting={'estimate_usd':str(amount) if amount is not None else None,
                    'uncertainty':'conservative_usage_bound' if amount is not None else 'full_reservation_retained'},confirmed_billing_debit=None)

    def close_dispatch(self, invocation, *, response_recorded=False, worker_exited=False, status):
        need(any(e['invocation']==invocation for e in self.pending()),'dispatch_not_pending')
        need(worker_exited or (response_recorded and any(e['event']=='provider_result' and e['invocation']==invocation for e in self.events)),
             'failed_worker_exit_unverified')
        return self.append('direct_dispatch_closed',invocation=invocation,response_recorded=response_recorded,
                           worker_exited=worker_exited,status=status)
