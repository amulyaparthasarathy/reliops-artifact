"""Versioned audit extension around the unchanged P5 finite campaign reducer."""
import copy
from reliops.environment.p5_campaign import initial as old_initial,advance as old_advance,elapsed,need
from prospective import AUDIT,SLOTS,AUDIT_DEADLINE
from m12_audit import VERSION as M12_AUDIT, COMPLETION

FAILED_CLOSEOUT = 'm12-failed-closeout-audit-v1'


def failed_closeout(state):
    """A separately frozen future policy; never enables another experiment."""
    return (state.get('failed_closeout_audit') == FAILED_CLOSEOUT and
            state.get('audit_version') in (M12_AUDIT, COMPLETION) and state['closed'])


def initial(candidate,owner,audit=False):
    s=old_initial(candidate,owner)
    if audit:s['audit_version']=AUDIT
    return s


def advance(state,action,*,clock,reducer=old_advance,**data):
    if state.get('audit_version') not in (AUDIT,M12_AUDIT,COMPLETION):return reducer(state,action,clock=clock,**data)
    s=copy.deepcopy(state)
    if action == 'fail' and failed_closeout(s) and s['campaigns'] and s['campaigns'][-1].get('audit_status')=='pending':
        s['campaigns'][-1].update(audit_status='incomplete',audit_failure=data['reason'])
        return s
    if action == 'shutdown' and failed_closeout(s):
        need(s['campaigns'] and not s['campaigns'][-1]['shutdown_verified'],
             'failed campaign shutdown already recorded or absent')
        c=s['campaigns'][-1]
        need(data['independent_verified'] is True and data.get('evidence'),
             'independent failed-campaign shutdown absent')
        need(data['audit_status'] in ('pending','finalized') and
             elapsed(c['anchor'],data['power_anchor']) < 7200,
             'failed campaign original power/audit binding')
        c.update(shutdown_verified=True,shutdown_evidence=data['evidence'],
                 audit_status=data['audit_status'],power_anchor=data['power_anchor'],audit_rounds=[])
        if data['audit_status']=='finalized':c['audit_evidence']=data['evidence']
        # closed, failure, attempts and any incomplete reset/witness stay intact.
        return s
    if s['campaigns'] and s['campaigns'][-1].get('publication_required'):
        c=s['campaigns'][-1]
        if action in ('attempt','witness','inject'):
            need(c['publication_status']=='ready','startup publication pending; allocation prohibited')
        if action=='publication_ready':
            need(not s['closed'] and c['publication_status']=='pending' and data['evidence'],
                 'publication completion without pending startup')
            need(elapsed(c['anchor'],clock)<2700,'startup publication deadline')
            c.update(publication_status='ready',publication_evidence=data['evidence'])
            return s
    if action=='campaign' and s['campaigns']:
        need(s['campaigns'][-1].get('audit_status')=='finalized','prior audit not finalized')
    if action in ('audit_round','audit_result','audit_expired'):
        safety_only=failed_closeout(s)
        need((not s['closed'] or safety_only) and s['campaigns'],'closed/missing audit batch')
        c=s['campaigns'][-1]
        need(c['shutdown_verified'] and c['audit_status']=='pending' and
             (safety_only or (not s['pending_reset'] and all(w['cleaned'] for w in s['witnesses']))),'audit prerequisites missing')
        age=elapsed(c['power_anchor'],clock)
        if action=='audit_expired':
            need(age>=AUDIT_DEADLINE,'premature audit expiry');s['closed']=True;c['audit_status']='expired';return s
        need(age<AUDIT_DEADLINE,'audit deadline')
        if action=='audit_round':
            index=len(c['audit_rounds']);need(index<len(SLOTS) and age>=SLOTS[index] and age<SLOTS[index]+60,'audit slot missed/not due')
            need(not c['audit_rounds'] or c['audit_rounds'][-1]['status']=='pending','interrupted audit read cannot resume')
            c['audit_rounds'].append({'status':'intent','clock':clock,'output':data['output']})
        else:
            need(c['audit_rounds'] and c['audit_rounds'][-1]['status']=='intent','audit result without intent')
            need(elapsed(c['audit_rounds'][-1]['clock'],clock)<=170,'audit collection phase exceeded')
            need(data['status'] in ('pending','finalized') and data['evidence'],'audit result shape')
            c['audit_rounds'][-1].update(status=data['status'],evidence=data['evidence'])
            if data['status']=='finalized':c['audit_status']='finalized';c['audit_evidence']=data['evidence']
        return s
    if action=='campaign':data=dict(data)
    result=reducer(s,action,clock=clock,**data)
    if action=='campaign' and data.get('publication_required'):
        result['campaigns'][-1].update(publication_required=True,publication_status='pending')
    if action=='fail' and result['campaigns'] and result['campaigns'][-1].get('audit_status')=='pending':
        result['campaigns'][-1]['audit_status']='incomplete'
    if action=='shutdown':
        c=result['campaigns'][-1]
        need(data['audit_status'] in ('pending','finalized'),'shutdown audit status')
        need(elapsed(c['anchor'],data['power_anchor'])<7200,'power observation outside campaign')
        c.update(audit_status=data['audit_status'],power_anchor=data['power_anchor'],audit_rounds=[])
        if data['audit_status']=='finalized':c['audit_evidence']=data['evidence']
    return result


def for_plan(plan):
    """Select only the explicitly versioned reducer; historical plans stay unchanged."""
    if 'm2' in plan:
        from m12_plan import load,ROOT
        module=load('selected_m2_audit',ROOT/'scripts/m2/campaign_audit.py')
        need(plan['m2']['failed_closeout_audit']==FAILED_CLOSEOUT,'M2 failed-closeout selection')
        return module.for_plan(plan)
    if 'm1' in plan:
        from m12_plan import m1_initial,m1_initial_v2
        base=m1_initial_v2 if plan['task_budget']['version']=='m1-m2-task-budget-v2' else m1_initial
        flag=plan['m1'].get('failed_closeout_audit')
        if flag is None:return base,advance
        need(flag==FAILED_CLOSEOUT and plan['task_budget']['version']=='m1-m2-task-budget-v2',
             'unknown failed-closeout policy')
        def initialize(candidate,owner,audit=False):
            need(audit,'failed-closeout policy requires finite audit')
            return base(candidate,owner,audit)|{'failed_closeout_audit':flag}
        return initialize,advance
    if 'shared_a' not in plan:return initial,advance
    import importlib.util,pathlib
    path=pathlib.Path(__file__).resolve().parents[1]/('p7/campaign_audit.py' if 'p7' in plan else 'shared_a/campaign_audit.py')
    spec=importlib.util.spec_from_file_location('shared_audit_adapter',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.initial,module.advance
