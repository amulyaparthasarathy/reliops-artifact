"""Versioned audit extension around the unchanged P5 finite campaign reducer."""
import copy
from reliops.environment.shared_a_campaign import initial as old_initial,advance as old_advance,elapsed,need
from prospective import AUDIT,SLOTS,AUDIT_DEADLINE


def initial(candidate,owner,audit=False):
    s=old_initial(candidate,owner)
    if audit:s['audit_version']=AUDIT
    return s


def advance(state,action,*,clock,**data):
    if state.get('audit_version')!=AUDIT:return old_advance(state,action,clock=clock,**data)
    s=copy.deepcopy(state)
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
        need(not s['closed'] and s['campaigns'],'closed/missing audit batch')
        c=s['campaigns'][-1]
        need(c['shutdown_verified'] and c['audit_status']=='pending' and not s['pending_reset'] and all(w['cleaned'] for w in s['witnesses']),'audit prerequisites missing')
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
    result=old_advance(s,action,clock=clock,**data)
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
