"""Read-only logical replay of P7 authority, consumption and settled evidence."""
from decimal import Decimal
from pathlib import Path
from .p7_stage import Stage
from .p7_policy import need
from .accounting import Ledger
from reliops.gateway.contract import digest


def replay(events, *, verify_files=True):
    stage=object.__new__(Stage);stage.events=[]
    def append(event,**data):
        row={'event':event,**data};stage.events.append(row);return row
    stage.append=append
    for original in events:
        e={k:v for k,v in original.items() if k not in ('sequence','previous','sha256')}
        kind=e['event'];d={k:v for k,v in e.items() if k!='event'}
        if kind=='p7_stage_policy':stage.bind(d['contract'])
        elif kind=='p7_qualified_candidate':
            stage.qualify_candidate(**d)
            if verify_files:
                import json
                raw=Path(d['qualification']['path']).read_bytes();q=json.loads(raw)
                need(digest(raw)==d['qualification']['sha256'] and q['passed'] is True and
                     q['candidate']==d['candidate'] and q['plan']['sha256']==d['plan_sha256'],'P7 qualification evidence changed')
        elif kind=='p7_batch':stage.activate(**d)
        elif kind=='p7_campaign':stage.campaign(d['batch'],d['candidate'],d['campaign'],d['path'])
        elif kind=='p7_start':
            stage.start(d['batch'],d['candidate'],d['campaign'],plan=d['plan'],path=d['path'],clock=d['clock'])
        elif kind=='p7_setup':
            candidate=stage.batches()[-1]['candidate'];stage.setup(d['batch'],candidate,d['campaign'],d['slot'],d['namespace'])
        elif kind=='p7_model_hold':
            stage.reserve(**{k:d[k] for k in ('batch','candidate','campaign','slot','invocation','purpose','batch_ledger')},
                          amount=Decimal(d['reserved_usd']),input_hash=d['input_sha256'])
        elif kind=='p7_model_settlement':
            stage.settle(d['invocation'],Decimal(d['gross_usd']),d['batch_ledger'],d['settlement_sha256'],d['native_sha256'])
            if verify_files:
                ledger=Ledger(d['batch_ledger'])
                try:
                    settlement,=[x for x in ledger.events if x['sha256']==d['settlement_sha256']]
                    native,=[x for x in ledger.events if x['sha256']==d['native_sha256']]
                    need(settlement['event']=='shared_settlement' and native['event']=='provider_result' and
                         settlement['invocation']==native['invocation']==d['invocation'] and
                         settlement['gross_usd']==d['gross_usd'],'P7 settlement native evidence')
                finally:ledger.close()
        elif kind=='p7_running_settlement':
            start,=[x for x in stage.unsettled_starts() if (x['batch'],x['campaign'])==(d['batch'],d['campaign'])]
            need(0<=d['running_seconds']<=9000 and d['stopped_at']>=start['clock'],'P7 running exposure')
            if verify_files:need(digest(Path(d['proof']['path']).read_bytes())==d['proof']['sha256'],'P7 power proof changed')
            append(kind,**d)
        elif kind=='p7_witness':
            stage.require_campaign(d['batch'],d['campaign'])
            rows=[x for x in stage.events if x['event']==kind]
            need(len(rows)<12 and sum(x['batch']==d['batch'] for x in rows)<4 and
                 not any((x['batch'],x['campaign'])==(d['batch'],d['campaign']) for x in rows),'P7 witness replay')
            append(kind,**d)
        elif kind=='p7_campaign_closed':
            stage.require_campaign(d['batch'],d['campaign'])
            need(not stage.unsettled_starts() and d['admitted'] is True and
                 any(x['event']=='p7_witness' and (x['batch'],x['campaign'])==(d['batch'],d['campaign']) for x in stage.events),
                 'P7 closeout before settlement/witness')
            if verify_files:need(digest(Path(d['evidence']['path']).read_bytes())==d['evidence']['sha256'],'P7 admission changed')
            append(kind,**d)
        elif kind=='p7_batch_closed':
            stage.require_batch(d['batch'],stage.batches()[-1]['candidate'])
            need(not stage.unsettled_starts() and d['reason']=='verified_engineering_defect' and d['verified'] is True,
                 'P7 invalid engineering close')
            if verify_files:
                need(digest(Path(d['evidence']['path']).read_bytes())==d['evidence']['sha256'],'P7 failed predecessor changed')
            append(kind,**d)
        elif kind=='p7_stage_retired':
            stage.open();need(not stage.unsettled_starts() and d['execution_authority_ended'] is True and
                              d['no_transfer_to_later_stages'] is True,'P7 retirement')
            append(kind,**d)
        else:raise ValueError('unknown P7 stage event '+kind)
        need(stage.events[-1]==e,'P7 stage semantic replay differs')
    p=stage.policy()
    return {'qualified_candidates':sum(x['event']=='p7_qualified_candidate' for x in events),
            'batches':len(stage.batches()),'campaigns':len(stage.campaigns()),
            'setups':sum(x['event']=='p7_setup' for x in events),'starts':sum(x['event']=='p7_start' for x in events),
            'requests':sum(x['event']=='p7_model_hold' for x in events),'model_commitment_usd':str(stage.committed()),
            'cumulative_model_commitment_usd':str(Decimal(p['prior_model_commitment_usd'])+stage.committed()),
            'unsettled_starts':len(stage.unsettled_starts()),
            'retired':any(x['event']=='p7_stage_retired' for x in events)}
