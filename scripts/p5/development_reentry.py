"""Present clean initialization for a new development version, never old reset.

Trusted controller/admission only. No historical clock restart or cloud dispatch.
"""
import json
import pathlib
import readiness_policy as p
from operational_handoff import bound
from reliops.environment.p4_ledger import validate_chain

VERSION='p5-development-reentry-v1'
FILES=('identity.json','empty.json','seed-snapshot.json','healthy_preflight-response.json')


def contract(plan):
    record=plan['development_reentry'];source=bound({'reentry':record},'reentry')
    p.need(plan['managed_lifecycle']['version']=='p5-managed-lifecycle-v5' and
           plan['closure'].get(str(source),{}).get('sha256')==record['sha256'],'development reentry binding')
    r=json.loads(source.read_bytes());old_path=bound(r,'previous_plan');old=json.loads(old_path.read_bytes())
    handoff=json.loads(bound(plan['managed_lifecycle'],'handoff').read_bytes())
    p.need(r['version']==VERSION and handoff['failed_plan']==r['previous_plan'] and
           handoff['retirement']==r['retirement'] and old['owner']==plan['owner'] and
           old['candidate']!=plan['candidate'] and r['retired_credentials']==plan['retired_setup_credentials'],
           'development reentry predecessor/credential identity')
    retired=json.loads(bound(r,'retirement').read_bytes())
    p.need(set(r['attempts'])==set(retired['attempts']),'development predecessor attempt membership')
    expected_tokens=set()
    for name,entry in r['attempts'].items():
        root=pathlib.Path(name);identity=bound(entry,'identity');inventory=bound(entry,'inventory')
        p.need(identity==root/'identity.json' and inventory==root/'SHA256.json' and
               retired['attempts'][name]['terminal_inventory_sha256']==entry['inventory']['sha256'],
               'development old identity/inventory binding')
        meta=json.loads(identity.read_bytes());p.need(meta['owner']==plan['owner'] and meta['candidate']==old['candidate'],'development old owner')
        for scoped in (root,root/'trusted-gate-b'):
            tokens=list(scoped.glob('*-scoped-token.stdout'))
            p.need(len(tokens)<=1,'ambiguous retired role token')
            expected_tokens.update(str(f) for f in tokens)
    manifests=[json.loads(bound({'manifest':x},'manifest').read_bytes()) for x in r['retired_credentials']]
    p.need({x['token']['path'] for x in manifests}==expected_tokens and len(manifests)==len(expected_tokens),
           'development retired role coverage')
    return r


def evaluate(plan,root):
    r=contract(plan);root=pathlib.Path(root);read=lambda n:json.loads((root/n).read_bytes())
    identity=read('identity.json');empty=read('empty.json');seed=read('seed-snapshot.json');healthy=read('healthy_preflight-response.json')
    p.need(identity['owner']==plan['owner'] and identity['candidate']==plan['candidate'],'development fresh identity')
    phases=validate_chain([json.loads(x) for x in (root/'lifecycle.jsonl').read_bytes().splitlines()])
    # Regrading may occur after the fault. Only the fresh healthy phase contributes.
    intents=[x['data']['operation'] for x in phases if x['event']=='app_intent' and x['data']['operation']['phase']=='healthy_preflight']
    p.need(len(intents)==1,'development healthy phase intent')
    current_tokens={x['data']['operation']['token'] for x in phases if x['event']=='app_intent'}
    p.need(all(all(value.get(k)==identity[k] for k in ('namespace','episode_id','initialization_id'))
               for value in (empty,seed)), 'development snapshot identity differs')
    for name,entry in r['attempts'].items():
        old=json.loads(bound(entry,'identity').read_bytes())
        p.need(all(identity[k]!=old[k] for k in ('namespace','episode_id','initialization_id')),'development identity reused')
        old_events=validate_chain([json.loads(x) for x in (pathlib.Path(name)/'lifecycle.jsonl').read_bytes().splitlines()])
        old_tokens={x['data']['operation']['token'] for x in old_events if x['event']=='app_intent'}
        p.need(not old_tokens&current_tokens,'development application token reused')
    p.need(empty['complete'] and empty['counts']=={'users':0,'posts':0} and
           seed['complete'] and seed['counts']=={'users':3,'posts':3} and
           healthy['http_success'] and healthy['user_post'] is not None and healthy['user_post']==healthy['home_post'],
           'development fresh clean initialization incomplete')
    return {'version':VERSION,'candidate':plan['candidate'],'reentry_manifest_sha256':plan['development_reentry']['sha256'],
            'files':{n:p.sha((root/n).read_bytes()) for n in FILES},'fresh_namespace':identity['namespace'],
            'clean_initialization':True,'disjoint_identities_and_phase_tokens':True,'historical_reset_admitted':False}


def record(cycle,plan):
    from recovery_stop import save
    result=evaluate(plan,cycle.root)
    save(cycle.root/'development-reentry.json',result)
    cycle.ledger.append('development_reentry_verified',receipt_sha256=p.sha((cycle.root/'development-reentry.json').read_bytes()))
    return result


def verify(plan,root):
    root=pathlib.Path(root);result=evaluate(plan,root)
    p.need(json.loads((root/'development-reentry.json').read_bytes())==result,'development reentry receipt changed')
    events=validate_chain([json.loads(x) for x in (root/'lifecycle.jsonl').read_bytes().splitlines()])
    proofs=[x for x in events if x['event']=='development_reentry_verified'];faults=[x for x in events if x['event']=='fault_intent']
    p.need(len(proofs)==1 and (not faults or proofs[0]['sequence']<faults[0]['sequence']) and
           proofs[0]['data']['receipt_sha256']==p.sha((root/'development-reentry.json').read_bytes()),
           'development clean reentry absent or after fault')
    return result
