#!/usr/bin/env python3
"""Non-authorizing offline replay of sealed readiness, never a live entrypoint.

Only the named JSON evidence files are opened. Network/subprocess audit events
are refused. Output goes to a new directory, never into the source evidence.
"""
import argparse
import copy
import json
import pathlib
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
import readiness_policy as policy

LABELS=('account','user','rg','node-rg','resources','node-resources','locks','node-locks',
        'activity','node-activity','vmss','lb','public-ip','aks-before','billing','collection')


def block_dispatch(event,args):
    if event in ('subprocess.Popen','os.system','os.posix_spawn','socket.connect','socket.getaddrinfo'):
        raise RuntimeError('offline retrospective adapter blocks dispatch')


def replay(plan,reads,interval,revision=2):
    low,high=interval;policy.need(low<=high,'invalid historical evaluation interval')
    old=[];new=[];v2=policy.activity_module()
    policy.need(revision in (2,3),'unsupported retrospective revision')
    plan_version,rule=(v2.PLAN,v2.VERSION) if revision==2 else (v2.PLAN5,v2.REVISION3)
    for now in (low,high):
        try:policy.gate(plan,reads.__getitem__,now,plan['activity_anchor_epoch']);original={'rejected':False}
        except (ValueError,KeyError,TypeError) as exc:original={'rejected':True,'reason':str(exc)}
        old.append(original)
        projected=copy.deepcopy(plan);projected.update(version=plan_version,activity_policy=rule)
        data=copy.deepcopy(reads)
        for label in ('activity','node-activity'):data[label]['version']=rule
        # Explicit non-authorizing version projection. The first captured event
        # observation is used, never an invented earlier observation time.
        data['stop-observation']=copy.deepcopy(reads['activity'])
        projected['stop_observation']={'digest':v2.digest(data['stop-observation'])}
        report=v2.report(projected,data.__getitem__,now,plan['activity_anchor_epoch'],policy)
        independent=[]
        def check(name,fn):
            try:fn();independent.append({'predicate':name,'status':'passed'})
            except (ValueError,KeyError,TypeError) as exc:independent.append({'predicate':name,'status':'blocked','reason':str(exc)})
        check('hosting',lambda:policy.hosting(projected,data['account'],data['user'],data['aks-before']))
        check('inventory-locks-network',lambda:policy.inventory(projected,data.__getitem__))
        def current():
            r=data['collection']
            policy.need(r['started']<=min(data[n]['end'] for n in ('activity','node-activity')) and
                max(data[n]['finished'] for n in ('activity','node-activity'))<=r['readback_at']<=r['finished']<=now and
                0<=now-r['readback_at']<=120,'current readback time/ordering')
        check('readback-freshness-local-clock',current)
        check('forecast-expiry',lambda:policy.forecast(projected,data['billing'],now=now))
        check('recorded-exclusive-session-fields',lambda:policy.need(all(projected.get(k) is True for k in
            ('offline_gate_passed','no_active_operator_or_experiment','local_shared_session_records_verified')),'session review fields missing'))
        new.append({'evaluation_bound':now,'activity':report,'independent':independent})
    return {'version':'p5-activity-retrospective-v'+str(revision),'retrospective_only':True,'authorizes_dispatch':False,
            'exact_evaluation_time':None,'evaluation_interval':interval,'original_policy':old,'proposed_policy':new,
            'projection':plan_version+'/'+rule+' contract tags only; first captured terminal observation as reference; no altered timestamps, claims, pages or source events',
            'result':('blocked' if any(x['activity']['blocked'] or any(y['status']=='blocked' for y in x['independent']) for x in new) else 'retrospective predicates satisfied'),'fresh_gate':'not evaluated','current_ownership':'not evaluated'}


def main():
    p=argparse.ArgumentParser();p.add_argument('input',type=pathlib.Path);p.add_argument('output',type=pathlib.Path);p.add_argument('--revision',type=int,choices=(2,3),default=2);a=p.parse_args()
    sys.addaudithook(block_dispatch)
    policy.need(not a.output.exists() and a.input.resolve() not in a.output.resolve().parents,'output must be new and outside saved bundle')
    manifest=json.loads((a.input/'PRIVATE_ORIGINALS_SHA256.json').read_text())
    def read(name):
        path=a.input/name;policy.need(not path.is_symlink(),'symlink input refused')
        raw=path.read_bytes();policy.need(policy.sha(raw)==manifest[name],'sealed input mismatch: '+name);return json.loads(raw)
    plan=read('LIVE_PLAN.approved.json');reads={n:read('readiness-1/'+n+'.json') for n in LABELS}
    invocation=read('readiness-result.json');interval=[reads['collection']['finished'],invocation['finished_epoch']]
    result=replay(plan,reads,interval,a.revision)
    result['inputs']={n:manifest[n] for n in ['LIVE_PLAN.approved.json','readiness-result.json']+['readiness-1/'+n+'.json' for n in LABELS]}
    a.output.mkdir(mode=0o700)
    (a.output/'RETROSPECTIVE.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    print('Retrospective blocked; no authorization or live receipt created.')


if __name__=='__main__':main()
