"""Four explicit cells, campaign readiness and stage-wide durable reservations."""
import time
from decimal import Decimal
from .shared_a_accounting import SharedLedger
from .direct_accounting import clock,elapsed
from .p7_policy import authorization,price,charge,need,POLICY,PROFILE,ORDER,dispatch_seconds
from .p7_stage import Stage
from reliops.gateway.contract import digest


class P7Ledger(SharedLedger):
    def bind(self,approval,prices,*,live=True):
        authorization(approval,live=live);price(prices,live=live)
        need(not self.events and approval['price_sha256']==digest(prices),'p7_bind')
        return self.append('p7_policy',approval=approval,prices=prices,policy=POLICY)

    def policy(self):
        need(self.events and self.events[0]['event']=='p7_policy','p7_policy_missing')
        p=self.events[0];authorization(p['approval'],live=False);price(p['prices'],live=False)
        need(p['policy']==POLICY and p['approval']['price_sha256']==digest(p['prices']),'p7_policy_changed')
        need(not any(e['event'] in ('shared_stop','direct_policy_amendment','reservation') for e in self.events),'p7_batch_stopped')
        return p

    def active_campaign(self):
        rows=[e for e in self.events if e['event']=='p7_readiness_intent']
        need(rows,'p7_campaign_readiness_intent_missing');return rows[-1]['campaign']

    def begin_readiness(self,campaign):
        p=self.policy();self.unfinished();rows=[e for e in self.events if e['event']=='p7_readiness_intent']
        need(campaign==len(rows)+1 and campaign<=4,'p7_readiness_cycle_consumed')
        if rows:
            need(any(e['event']=='p7_campaign_closed' and e['campaign']==campaign-1 for e in self.events),
                 'p7_prior_campaign_not_closed')
        return self.append('p7_readiness_intent',campaign=campaign,clock=clock())

    def window_remaining(self,*,now=None):
        campaign=self.active_campaign();row,=[e for e in self.events if e['event']=='p7_readiness_intent' and e['campaign']==campaign]
        return max(0,120-elapsed(row['clock'],now or clock()))

    def ready(self,campaign):
        return any(e['event']=='direct_readiness' and e.get('passed') is True and e['campaign']==campaign for e in self.events)

    def admit_attempt(self,attempt,candidate,namespace,**_):
        p=self.policy();self.unfinished();old=[e for e in self.events if e['event']=='direct_attempt_intent']
        need(type(attempt) is int and attempt==len(old)+1 and attempt<=4,'p7_setup_slot_consumed')
        cell=p['approval']['cells'][attempt-1];campaign=self.active_campaign()
        need(candidate==p['approval']['candidate'] and namespace==cell['namespace'] and self.ready(campaign),'p7_attempt_binding')
        if old:need(any(e['event']=='shared_local_cleanup' and e['attempt']==attempt-1 for e in self.events),'p7_prior_cleanup')
        stage=Stage(p['approval']['stage_ledger'])
        try:stage.setup(p['approval']['batch'],candidate,campaign,attempt,namespace)
        finally:stage.close()
        return self.append('direct_attempt_intent',attempt=attempt,candidate=candidate,namespace=namespace,
                           mechanism=cell['mechanism'],condition=cell['condition'],campaign=campaign)

    def reserve_direct(self,invocation,body_hash,*,purpose,candidate,price_hash,estimate,seconds,attempt=0,now=None,**_):
        p=self.policy();self.unfinished();now=now or clock();a=p['approval'];campaign=self.active_campaign()
        if not a['synthetic']:dispatch_seconds(a,p['prices'],purpose,seconds,now=now['wall'])
        need(candidate==a['candidate'] and price_hash==a['price_sha256'],'p7_dispatch_binding')
        need(not self.pending() and not any(e.get('invocation')==invocation for e in self.events),'p7_pending_or_reused_dispatch')
        need(type(estimate) is int and 0<=estimate<=32768,'workload_estimate_exceeded')
        need(type(seconds) in (int,float) and 0<seconds<=45,'provider_deadline')
        calls=[e for e in self.events if e['event']=='direct_dispatch_intent'];need(len(calls)<136,'p7_batch_call_ceiling')
        if purpose=='preflight':
            need(not any(e['event']=='direct_readiness' and e['campaign']==campaign for e in self.events) and
                 sum(e['purpose']=='preflight' and e['campaign']==campaign for e in calls)<2 and
                 self.window_remaining(now=now)>=seconds,'p7_readiness_limit')
            mechanism='readiness';condition='B';attempt=0
        else:
            need(purpose=='episode' and type(attempt) is int and 1<=attempt<=4 and self.ready(campaign),'p7_episode_purpose')
            start,=[e for e in self.events if e['event']=='direct_actor_start' and e['attempt']==attempt]
            intent,=[e for e in self.events if e['event']=='direct_attempt_intent' and e['attempt']==attempt]
            need(intent['campaign']==campaign and not any(e['event']=='shared_episode_closed' and e['attempt']==attempt for e in self.events),'p7_closed_episode')
            seconds=min(seconds,start['deadline']-now['monotonic'],600-elapsed(start['clock'],now))
            need(seconds>0,'actor_time_limit');need(sum(e['attempt']==attempt and e['purpose']=='episode' for e in calls)<32,'model_call_limit')
            mechanism,condition=ORDER[attempt-1]
        amount=charge(p['prices']);need(self.committed()+amount<=Decimal('20'),'p7_batch_cash')
        stage=Stage(a['stage_ledger'])
        try:hold=stage.reserve(batch=a['batch'],candidate=candidate,campaign=campaign,slot=attempt,
                              invocation=invocation,amount=amount,input_hash=body_hash,batch_ledger=self.path,purpose=purpose)
        finally:stage.close()
        return self.append('direct_dispatch_intent',invocation=invocation,purpose=purpose,profile=PROFILE,provider='OpenAI',
            candidate=candidate,price_sha256=price_hash,input_sha256=body_hash,attempt=attempt,mechanism=mechanism,
            condition=condition,campaign=campaign,reserved_usd=str(amount),local_workload_estimate=estimate,
            timeout_seconds=seconds,deadline_monotonic=now['monotonic']+seconds,clock=now,stage_hold_sha256=hold['sha256'])

    def usage(self,invocation,response,prices):
        result=super().usage(invocation,response,prices)
        settlements=[e for e in self.events if e['event']=='shared_settlement' and e['invocation']==invocation]
        if settlements:
            native,=[e for e in self.events if e['event']=='provider_result' and e['invocation']==invocation]
            stage=Stage(self.policy()['approval']['stage_ledger'])
            try:stage.settle(invocation,Decimal(settlements[0]['gross_usd']),self.path,settlements[0]['sha256'],native['sha256'])
            finally:stage.close()
        return result

    def complete(self,evidence):
        self.policy();self.unfinished();closed=[e for e in self.events if e['event']=='shared_episode_closed']
        need(len(closed)==4 and all(e['disposition']=='valid' and e['reset_complete'] is True for e in closed) and
             not self.pending() and evidence,'p7_completion_incomplete')
        return self.append('shared_complete',evidence=evidence,execution_authority_ended=True,
                           model_commitment_upper_usd=str(self.committed()),billing=None)
