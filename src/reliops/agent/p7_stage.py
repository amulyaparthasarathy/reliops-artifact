"""Append-only P7 stage authority and cash holds, independent of retired stages."""
from decimal import Decimal
from pathlib import Path
from .accounting import Ledger
from .p7_policy import POLICY, AUTHORITY_SHA256, RECEIPT, ORDER, need


class Stage(Ledger):
    def __init__(self,path):
        super().__init__(path)
        try:
            if self.events:
                from .p7_audit import replay
                replay(self.events,verify_files=False)
        except BaseException:
            self.close();raise

    def policy(self):
        need(self.events and self.events[0]['event']=='p7_stage_policy','p7_stage_missing')
        p=self.events[0]['contract']
        need(p['version']=='p7-stage-v1' and p['policy']==POLICY and
             p['authority_sha256']==AUTHORITY_SHA256 and p['receipt_utc']==RECEIPT,'p7_stage_authority')
        need(p['prior_startups']>=10 and p['prior_running_seconds']>=14519.582608699799 and
             Decimal(p['prior_model_commitment_usd'])>=Decimal('6.352953110') and
             len(p['predecessor_sha256'])==64,'p7_predecessor_consumption')
        return p

    def bind(self,contract):
        need(not self.events,'p7_stage_already_bound')
        self.append('p7_stage_policy',contract=contract);self.policy()

    def open(self):
        self.policy();need(not any(e['event']=='p7_stage_retired' for e in self.events),'p7_stage_retired')

    def batches(self):return [e for e in self.events if e['event']=='p7_batch']

    def qualify_candidate(self,candidate,plan_sha256,qualification):
        self.open();rows=[e for e in self.events if e['event']=='p7_qualified_candidate']
        need(len(rows)<3 and not any(e['candidate']==candidate for e in rows),'p7_qualified_candidate_ceiling_or_reuse')
        need(len(candidate)==len(plan_sha256)==len(qualification['sha256'])==64,'p7_qualification_binding')
        return self.append('p7_qualified_candidate',candidate=candidate,plan_sha256=plan_sha256,qualification=qualification)

    def require_batch(self,batch,candidate):
        self.open();rows=self.batches()
        need(rows and rows[-1]['batch']==batch and rows[-1]['candidate']==candidate,'p7_active_batch')
        need(not any(e['event']=='p7_batch_closed' and e['batch']==batch for e in self.events),'p7_batch_closed')

    def require_campaign(self,batch,campaign):
        rows=self.campaigns(batch)
        need(rows and rows[-1]['campaign']==campaign and not any(e['event']=='p7_campaign_closed' and
             e['batch']==batch and e['campaign']==campaign for e in self.events),'p7_active_campaign')

    def activate(self,batch,candidate,plan_sha256,qualification_sha256,successor=None):
        self.open();old=self.batches()
        qualified=[e for e in self.events if e['event']=='p7_qualified_candidate']
        need(qualified and qualified[-1]['candidate']==candidate and qualified[-1]['plan_sha256']==plan_sha256 and
             qualified[-1]['qualification']['sha256']==qualification_sha256,'p7_latest_qualified_candidate_required')
        need(batch==len(old)+1 and batch<=3,'p7_batch_ceiling')
        if old:
            closes=[e for e in self.events if e['event']=='p7_batch_closed' and e['batch']==batch-1]
            need(len(closes)==1 and closes[0]['reason']=='verified_engineering_defect' and successor and
                 successor.get('verified') is True and successor.get('predecessor')==old[-1]['candidate'],
                 'p7_engineering_successor_required')
            need(candidate!=old[-1]['candidate'],'p7_successor_not_distinct')
        need(not self.unsettled_starts(),'p7_unsettled_exposure')
        return self.append('p7_batch',batch=batch,candidate=candidate,plan_sha256=plan_sha256,
                           qualification_sha256=qualification_sha256,successor=successor)

    def campaigns(self,batch=None):
        return [e for e in self.events if e['event']=='p7_campaign' and (batch is None or e['batch']==batch)]

    def campaign(self,batch,candidate,ordinal,path):
        self.require_batch(batch,candidate);old=self.campaigns(batch)
        need(ordinal==len(old)+1 and ordinal<=4 and len(self.campaigns())<12,'p7_campaign_ceiling')
        cells=[e for e in self.events if e['event']=='p7_setup' and e['batch']==batch]
        need(len(cells)<4,'p7_no_eligible_cell')
        need(not self.unsettled_starts(),'p7_unsettled_exposure')
        if old:
            need(any(e['event']=='p7_campaign_closed' and e['batch']==batch and e['campaign']==ordinal-1 and
                     e['admitted'] is True for e in self.events),'p7_previous_campaign_incomplete')
        return self.append('p7_campaign',batch=batch,campaign=ordinal,candidate=candidate,path=path)

    def setup(self,batch,candidate,campaign,slot,namespace):
        self.require_batch(batch,candidate);self.require_campaign(batch,campaign)
        rows=[e for e in self.events if e['event']=='p7_setup' and e['batch']==batch]
        need(slot==len(rows)+1 and slot<=4,'p7_setup_slot_consumed')
        need(len([e for e in self.events if e['event']=='p7_setup'])<12,'p7_stage_attempt_ceiling')
        need(len([e for e in self.events if e['event']=='p7_setup' and e['slot']==slot])<3,'p7_cell_ceiling')
        need(any(e['event']=='p7_start' and e['batch']==batch and e['campaign']==campaign for e in self.events),
             'p7_setup_without_start')
        return self.append('p7_setup',batch=batch,campaign=campaign,slot=slot,namespace=namespace,
                           mechanism=ORDER[slot-1][0],condition=ORDER[slot-1][1])

    def start(self,batch,candidate,campaign,*,plan,path,clock):
        self.require_batch(batch,candidate);self.require_campaign(batch,campaign)
        need(self.campaigns(batch)[-1]['path']==path,'p7_start_campaign_path')
        starts=[e for e in self.events if e['event']=='p7_start']
        need(len(starts)<12 and sum(e['batch']==batch for e in starts)<4 and
             not any(e['batch']==batch and e['campaign']==campaign for e in starts),'p7_start_ceiling_or_reuse')
        need(not self.unsettled_starts(),'p7_unsettled_exposure')
        return self.append('p7_start',batch=batch,campaign=campaign,candidate=candidate,plan=plan,path=path,clock=clock,
                           reserved_running_seconds=9000,uncertain_until_proof=True)

    def unsettled_starts(self):
        settled={(e['batch'],e['campaign']) for e in self.events if e['event']=='p7_running_settlement'}
        return [e for e in self.events if e['event']=='p7_start' and (e['batch'],e['campaign']) not in settled]

    def committed(self):
        settled={e['invocation']:Decimal(e['gross_usd']) for e in self.events if e['event']=='p7_model_settlement'}
        return sum((settled.get(e['invocation'],Decimal(e['reserved_usd'])) for e in self.events
                    if e['event']=='p7_model_hold'),Decimal(0))

    def reserve(self,*,batch,candidate,campaign,slot,invocation,amount,input_hash,batch_ledger,purpose):
        self.require_batch(batch,candidate);self.require_campaign(batch,campaign)
        rows=[e for e in self.events if e['event']=='p7_model_hold']
        need(not any(e['invocation']==invocation for e in rows),'p7_invocation_reuse')
        need(len(rows)<408 and sum(e['batch']==batch for e in rows)<136,'p7_stage_call_ceiling')
        own=[e for e in rows if e['batch']==batch]
        if purpose=='preflight':
            need(slot==0 and sum(e['purpose']=='preflight' for e in rows)<24 and
                 sum(e['purpose']=='preflight' for e in own)<8 and
                 sum(e['purpose']=='preflight' and e['campaign']==campaign for e in own)<2,'p7_readiness_ceiling')
        else:
            need(purpose=='episode' and 1<=slot<=4 and sum(e['purpose']=='episode' for e in rows)<384 and
                 sum(e['purpose']=='episode' for e in own)<128 and
                 sum(e['purpose']=='episode' and e['slot']==slot for e in own)<32,'p7_episode_ceiling')
            need(any(e['event']=='p7_setup' and e['batch']==batch and e['campaign']==campaign and e['slot']==slot
                     for e in self.events),'p7_request_without_allocation')
        need(amount>0 and self.committed()+amount<=Decimal('20') and
             Decimal(self.policy()['prior_model_commitment_usd'])+self.committed()+amount<=Decimal('100'),
             'p7_stage_cash_ceiling')
        return self.append('p7_model_hold',batch=batch,campaign=campaign,slot=slot,purpose=purpose,
                           invocation=invocation,reserved_usd=str(amount),input_sha256=input_hash,
                           batch_ledger=str(batch_ledger),candidate=candidate,billing=None)

    def settle(self,invocation,amount,batch_ledger,settlement_hash,native_hash):
        hold,=[e for e in self.events if e['event']=='p7_model_hold' and e['invocation']==invocation]
        need(not any(e['event']=='p7_model_settlement' and e['invocation']==invocation for e in self.events),
             'p7_duplicate_settlement')
        need(0<=amount<=Decimal(hold['reserved_usd']) and hold['batch_ledger']==str(batch_ledger) and
             len(settlement_hash)==len(native_hash)==64,'p7_settlement_binding')
        return self.append('p7_model_settlement',invocation=invocation,gross_usd=str(amount),
                           batch_ledger=str(batch_ledger),settlement_sha256=settlement_hash,
                           native_sha256=native_hash,billing=None)
