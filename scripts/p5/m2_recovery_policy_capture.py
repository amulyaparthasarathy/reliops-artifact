"""Finite resource-scoped PolicyEvents proof for a particular new repair.

Called only by live collection, never by an independent reader. Every native
query is reserved in the stage ledger; immutable results are selected by time.
"""
import datetime
import json
import time
from pathlib import Path
from urllib.parse import urlencode,urlsplit,parse_qs
from m12_plan import bound,need
from production_preactivation import save,ref
from reliops.experiments.m12_stage import Stage
from reliops.experiments.m2_recovery_policy import reserve_read
from m2_recovery_effects import policy_evidence,delayed_policies


def proof(plan,intent,at):
    from m12_audit import completion
    if completion(plan):
        from m2_completion_capture import retained_proofs
        return retained_proofs(plan, intent, at)
    stage=Stage(plan['m12']['stage_ledger'])
    try:
        rows=[e for e in stage.events if e['event']=='m2_recovery_policy_proof'
              and e['intent']==intent and e['completed']<=at]
    finally:stage.close()
    return policy_evidence(plan,rows[-1]['evidence']) if rows else []


def selected(records):
    import readiness_policy as p
    a=p.activity_module();result={}
    for eid,e in records.items():
        if a.field(e,'category')!='Policy':continue
        policies=(e.get('properties') or {}).get('policies',[])
        if isinstance(policies,str):policies=json.loads(policies)
        if (a.field(e,'operationName').lower().endswith('/auditifnotexists/action') or
            any(x.get('policyDefinitionEffect')=='AuditIfNotExists' for x in policies)):
            result[eid]=e
    return result


def collect(plan,campaign,root,reader,deadline):
    from m12_audit import completion
    need(not completion(plan), 'completion Policy queries require a typed parent reservation')
    from m2_recovery_contract import enabled
    if not enabled(plan):return
    from m2_recovery_access import operations
    import prospective
    rows=prospective.events(plan,reader,time.time())
    from collect_readiness import Collector
    from recovery_stop import target
    for e in operations(plan):
        operation=Path(e['intent']['path']).parent
        native_path=operation/'NATIVE.json'
        if not native_path.exists():continue
        native=json.loads(native_path.read_bytes())
        correlations={x['correlationId'] for x in rows.values()
                      if (x.get('httpRequest') or {}).get('clientRequestId')==native['client_request_id']}
        need(len(correlations)<=1,'Policy capture native correlation ambiguous')
        records=selected({k:x for k,x in rows.items() if x.get('correlationId') in correlations})
        if not records:continue
        try:delayed_policies(plan,records,proof(plan,e['intent'],time.time()))
        except ValueError:pass
        else:continue
        stage=Stage(plan['m12']['stage_ledger'])
        try:
            from m2_recovery_contract import candidate_ordinal
            ordinal=candidate_ordinal(plan,stage)
            prior=[x for x in stage.events if x['event']=='m2_recovery_policy_collection' and x['intent']==e['intent']]
            # Exhaustion preserves the missing proof. The reader still blocks
            # admission; it cannot turn a missing result into accepted activity.
            if len(prior)>=4:continue
            need(deadline-time.time()>65,'Policy proof complete-page reserve')
            output=Path(root)/('repair-policy-%02d'%(len(prior)+1));output.mkdir(mode=0o700)
            stage.append('m2_recovery_policy_collection',intent=e['intent'],output=str(output),
                         deadline=deadline,ordinal=ordinal)
            intent=json.loads(bound(e['intent']).read_bytes())
            def utc(t):return datetime.datetime.fromtimestamp(t,datetime.timezone.utc).isoformat().replace('+00:00','Z')
            q={'api-version':'2024-10-01','$from':utc(intent['reserved_at']-5),'$to':utc(time.time()),'$top':'1000'}
            first='https://management.azure.com'+target(plan)+'/providers/Microsoft.PolicyInsights/policyEvents/default/queryResults?'+urlencode(q)
            url=first;pages=[];collector=Collector(plan,output)
            collector.deadline=time.monotonic()+min(65,deadline-time.time())
            for i in range(2):
                parsed=urlsplit(url);query=parse_qs(parsed.query)
                need(parsed.scheme=='https' and parsed.netloc=='management.azure.com'
                     and parsed.path==urlsplit(first).path and not parsed.fragment
                     and query.get('api-version')==['2024-10-01'] and query.get('$top')==['1000']
                     and set(query)<= {'api-version','$from','$to','$top','$skiptoken'},'Policy next page escaped scope')
                command=['az','rest','--method','post','--url',url]
                reserve_read(stage,None,command,now=time.time(),ordinal=ordinal)
                page,_=collector.request('policy-events-'+str(i),command)
                need(len(page['value'])<=1000,'Policy full-page capacity exceeded')
                pages.append(page);url=page.get('@odata.nextLink') or page.get('nextLink')
                if not url:break
            else:raise ValueError('Policy two-page ceiling')
            save(output/'RESULT.json',{'pages':pages,'complete':True,'requests':len(pages),
                'files':{str(f.relative_to(output)):ref(f) for f in output.rglob('*') if f.is_file()}})
            policy_evidence(plan,ref(output/'RESULT.json'))
            stage.append('m2_recovery_policy_proof',intent=e['intent'],evidence=ref(output/'RESULT.json'),completed=time.time())
        finally:stage.close()
