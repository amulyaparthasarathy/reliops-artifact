#!/usr/bin/env python3
"""Reconcile three complete cycles and successor evidence; never operates cloud."""
import argparse
import pathlib
from reliops.gateway.contract import decode, encode, digest
from reliops.environment.p4_reset import verify_reset, Admission
from reliops.environment.p4_ledger import validate_chain
from reliops.evaluation.p4_recovery import grade
from reliops.evaluation.p4_support import score


def read(path): return decode(path.read_bytes())


def admit(roots, candidate):
    if len(roots)!=4:
        raise ValueError('three incident cycles plus one fresh reset verification required')
    identities=[read(r/'identity.json') for r in roots]
    for key in ('namespace','episode_id','initialization_id'):
        if len({i[key] for i in identities})!=4:
            raise ValueError('episode identity reused')
    if any(i['candidate']!=candidate for i in identities):
        raise ValueError('candidate changed')
    ledger=Admission(candidate); outcomes=[]; tokens=set(); observations=set(); capabilities=set()
    for index,root in enumerate(roots[:3]):
        successor=roots[index+1]
        phases=validate_chain([decode(line) for line in (root/'lifecycle.jsonl').read_bytes().splitlines()])
        events=[decode(line) for line in (root/'archived-audit/events.jsonl').read_bytes().splitlines()]
        # Reset-control denials follow the scored diagnostic trace. Grade against
        # the separately frozen original common trace, whose hash is recorded.
        scored=[decode(line) for line in (root/'scored-journal.jsonl').read_bytes().splitlines()]
        if events[:len(scored)]!=scored:
            raise ValueError('archived common trace prefix changed')
        recovery=grade(read(root/'report.json'),phases,scored)
        support=score(scored)
        if recovery!=read(root/'recovery.json') or support!=read(root/'support.json'):
            raise ValueError('independent rescore differs')
        current_tokens={e['data']['operation']['token'] for e in phases if e['event']=='app_intent'}
        current_obs={e['observation']['observation_id'] for e in events if e['event']=='prepared'}
        cap=read(root/'binding.json')['capability_sha256']
        if tokens & current_tokens or observations & current_obs or cap in capabilities:
            raise ValueError('cross-episode token/history/capability reused')
        tokens |= current_tokens; observations |= current_obs; capabilities.add(cap)
        empty=read(successor/'empty.json')
        baseline=read(successor/'baseline.json')
        preflight=read(successor/'healthy_preflight-response.json')
        seed=read(successor/'seed-snapshot.json')
        successor_tokens=[e['data']['operation']['token'] for e in
                          [decode(line) for line in (successor/'lifecycle.jsonl').read_bytes().splitlines()] if e['event']=='app_intent']
        cross=read(successor/'cross-episode.json')
        prior_reset=read(successor/'pre-injection-reset.json')
        if not prior_reset['result']['passed'] or prior_reset['previous_episode']!=identities[index]['episode_id']:
            raise ValueError('pre-injection predecessor reset was not proved')
        reset=read(root/'reset-local.json')|prior_reset['proof']|{
            'next_collections_empty':empty['complete'] is True and empty['counts']=={'users':0,'posts':0},
            'next_seed_healthy':len(baseline['users'])==3 and seed['complete'] is True and seed['counts']=={'users':3,'posts':3},
            'next_preflight_healthy':preflight['http_success'] is True and preflight['user_post'] is not None and preflight['user_post']==preflight['home_post'],
            'prior_tokens_absent':not tokens.intersection(successor_tokens),
            'new_identities_disjoint':True,
            **cross}
        reset_result=verify_reset(reset)
        passed=recovery['verified_recovery'] and support['classification']=='supported'
        ledger.record(candidate,passed,reset_result['passed'])
        outcomes.append({'episode_id':identities[index]['episode_id'],'recovery':recovery,'support':support,'reset':reset_result})
    final=read(roots[-1]/'reset-local.json')
    if not all(final.get(k) is True for k in ('namespace_absent','old_pods_absent','grants_absent','processes_gone','credential_roots_removed','old_token_denied')):
        raise ValueError('final reset verification initialization left residual state')
    return {'protocol':'p4-development-v1','candidate':candidate,'consecutive_passes':ledger.consecutive,
            'lab_admitted':ledger.consecutive==3,'research_eligible':False,'cycles':outcomes}


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--candidate',required=True); p.add_argument('roots',type=pathlib.Path,nargs=4)
    a=p.parse_args(); result=admit(a.roots,a.candidate); print(encode(result).decode())
    if not result['lab_admitted']: raise SystemExit(1)
