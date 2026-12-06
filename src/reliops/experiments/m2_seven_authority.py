"""Exact supplemental decision and immutable suspended-prefix resume bindings.

This module performs no dispatch. It is shared by installed ledger consumers;
per-effect scientific/operational proof is independently replayed by the reader.
"""
import json
from collections import Counter
from pathlib import Path
from reliops.memory.verified import checked_bytes
from reliops.gateway.contract import digest
from reliops.experiments.m2_successor_policy import need

DECISION = 'dd2f73505bc7de6a3decde59ede8c1fa193ef5963e4947037581c6df898567fd'
PROPOSAL = '6ca4396a3f53ae945efbfab1db9bb05badba4e658ee8d59d43ac1e756543be7c'
REVIEW = '859dd9740f9790af9318f3257ce83491807ae630664d0dcc9c95ad36be2ecc8e'
PREFIX = '8bdb7767077257fb45d2edd49349f89ef56cd7b015ba2fbcb0645e28ed8cf0fc'
ACCOUNTING = '956cc8ab1a579d099fb105d95ed3b91840581e4c9403eb4e26aa1e007d9565ce'
ACCEPTANCE = 'm2-doc-seven-acceptance-v1'
RESUME = 'm2-doc-seven-resume-v1'


def read(reference):
    return json.loads(checked_bytes(reference))


def acceptance(reference):
    from .m2_recovery_policy import authority
    a=read(reference);owner=read(a['decision'])
    need(a['version']==ACCEPTANCE and a['owner_approved'] is True and a['synthetic'] is False
         and a['historical_audit_recertified'] is False and a['transient_effects_proved'] is False,
         'seven-record acceptance scope')
    authority(a['authority'])
    need(owner['version']=='m2-doc-seven-owner-receipt-v1' and owner['source']=='actual user submission'
         and owner['verbatim'] is True and owner['synthetic'] is False
         and owner['received_at']=='withheld-utc-34'
         and owner['message']['sha256']==DECISION
         and len(checked_bytes(owner['message']))==owner['utf8_bytes']==18182,
         'seven-record actual decision differs')
    need(a['proposal']['sha256']==PROPOSAL and a['operation_review']['sha256']==REVIEW,
         'seven-record exact proposal/review differs')
    proposal=read(a['proposal']);review=read(a['operation_review'])
    need(proposal['owner_approved'] is False and proposal['execution_enabled'] is False
         and proposal['operation']==a['operation_review']
         and a['event_hashes']==proposal['event_hashes'] and len(a['event_hashes'])==7
         and a['records']==proposal['records'], 'seven-record disposition substituted')
    need(len(review['events'])==21 and {k:digest(e) for k,e in review['events'].items()}==review['event_hashes']
         and {x['event_id']:x['event_sha256'] for x in review['records']}==review['event_hashes']
         and {x['event_id']:x['event_sha256'] for x in review['records'] if not x['supported']}==a['event_hashes']
         and review['supported_subset_count']==14 and review['unresolved_count']==7
         and review['full_stream']['admitted'] is False and review['historical_acceptance_extended'] is False,
         'seven-record complete membership/proof split differs')
    for key in ('plan','intent','readback','collection','initial_group'):
        checked_bytes(review[key])
    for ref in review['dependencies'].values():checked_bytes(ref)
    before=read(review['initial_group'])
    need(all(review['event_hashes'].get(k)==h for k,h in before['event_hashes'].items()),
         'seven-record original publication changed')
    receipt=read(review['readback'])
    need(receipt['intent']==review['intent'] and receipt['effects_admitted'] is False,
         'seven-record native receipt binding differs')
    for ref in receipt['files'].values():checked_bytes(ref)
    original=read(review['plan'])
    need(original['task_budget']['authority']==a['authority'],'seven-record original stage differs')
    return a,review,original


def resume(reference, prefix):
    """Verify before append, and again at its exact position on every replay."""
    from .m2_recovery_policy import POLICY,CALENDAR
    r=read(reference);a,review,original=acceptance(r['acceptance'])
    need(r['version']==RESUME and r['authority']==a['authority'] and r['decision']==a['decision']
         and r['policy']==POLICY and r['calendar']==CALENDAR
         and r['qualified_candidate'] is False and r['activation'] is False
         and r['suspended_prefix']['sha256']==PREFIX,'verified resume authority/prefix differs')
    saved=[json.loads(line) for line in checked_bytes(r['suspended_prefix']).splitlines()]
    need(saved==prefix and len(saved)==161 and saved[-1]['event']=='m2_recovery_suspended'
         and saved[0]['authority']==r['authority'] and saved[-1]['evidence']==r['suspension'],
         'verified resume stale, changed or omitted suspended history')
    suspension=read(r['suspension'])
    need(suspension['operation_review']==a['operation_review'] and suspension['unsigned_proposal']==a['proposal']
         and suspension['unused_authority_retired'] is False and suspension['expiry_unchanged'] is True,
         'verified resume suspension scope differs')
    counts=dict(Counter(e['event'] for e in saved))
    need(r['prefix_counters']==counts and counts['m12_qualified']==counts['m12_activation']==counts['m12_campaign']==2
         and counts['m12_start']==counts['m2_recovery_access_intent']==1
         and counts['m2_recovery_window']==6 and counts['m2_recovery_read']==128,
         'verified resume consumed counters changed')
    need(r['accounting']['sha256']==ACCOUNTING,'verified resume accounting changed')
    accounting=read(r['accounting'])
    need(accounting['task_audit']['cumulative_startups']==27
         and accounting['task_audit']['running_seconds']==51405.44543027878
         and accounting['forecast_remaining_full_reservations']['aggregate_bound_usd']==372.501089
         and accounting['outstanding_native_holds']==0,'verified resume financial history differs')
    tasks=r['task_prefix'];need(len(tasks)==4,'verified resume task prefix incomplete')
    previous='0'*64
    for i,ref in enumerate(tasks,1):
        item=read(ref)
        need(Path(ref['path'])==Path(original['task_budget']['root'])/('event-%04d.json'%i)
             and item['sequence']==i and item['previous']==previous
             and digest({k:v for k,v in item.items() if k!='sha256'})==item['sha256'],
             'verified resume task ledger binding differs')
        previous=item['sha256']
    inventories=r['failed_campaigns']
    need({x['sha256'] for x in inventories}=={
        '25ee1ec5b0bb246c9f67a362013955770109f1486f167a42d78d322b3cdc1b4a',
        '5be4f8bfb96d94bd9f3ff2d4845c6931f96e9a33ba983393cb5c78d54b920a49'},
        'verified resume omitted failed history')
    for ref in inventories:
        inventory=read(ref);root=Path(inventory['root'])
        for name,item in inventory['files'].items():
            need(not Path(name).is_absolute() and '..' not in Path(name).parts,'failed inventory escaped')
            checked_bytes({'path':str(root/name),'sha256':item['sha256']})
    return r
