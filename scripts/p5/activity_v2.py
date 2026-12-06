"""P5-only event evidence, pure and fail closed. No I/O or authorization output.

Diagnostic reports enumerate independent failures. Only require_activity() can
return a production activity predicate, and it rejects every reported blocker.
"""
import datetime as dt
import hashlib
import json
from urllib.parse import unquote

VERSION = 'p5-activity-readiness-v2'
PLAN = 'p5-execution-plan-v4'
REVISION3 = 'p5-activity-readiness-v3'
PLAN5 = 'p5-execution-plan-v5'
STOP = 'microsoft.containerservice/managedclusters/stop/action'
START = 'microsoft.containerservice/managedclusters/start/action'
ADVISOR = 'microsoft.advisor/recommendations/available/action'
VMSS = 'microsoft.compute/virtualmachinescalesets'
VM = VMSS+'/virtualmachines'
DELETE_INSTANCES = VMSS+'/delete/action'
LB_WRITE = 'microsoft.network/loadbalancers/write'
OID = 'http://schemas.microsoft.com/identity/claims/objectidentifier'
TENANT = 'http://schemas.microsoft.com/identity/claims/tenantid'


def sha(value):
    return hashlib.sha256(value).hexdigest()


def digest(value):
    return sha(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())


def epoch(value):
    stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None: raise ValueError('timestamp lacks timezone')
    return stamp.timestamp()


def need(ok, reason):
    if not ok: raise ValueError(reason)


def field(event, key): return (event.get(key) or {}).get('value', '')
def principal(event):
    c = event.get('claims') or {}
    return c.get(OID, c.get('oid')), c.get(TENANT, c.get('tid')), c.get('appid'), c.get('idtyp')


def known(plan):
    return {r['id'].lower():r['type'].lower() for rows in plan['resource_inventory'].values() for r in rows}


def target(plan):
    matches = [rid for rid,typ in known(plan).items() if typ=='microsoft.containerservice/managedclusters']
    need(len(matches)==1, 'cluster target not unique')
    return matches[0]


def actor_role(event, aks):
    oid,tenant,app,kind = principal(event)
    if not oid: return 'unattributed'
    controls = (aks.get('identity') or {}).get('userAssignedIdentities') or {}
    for value in controls.values():
        if oid==value.get('principalId') and app==value.get('clientId') and kind=='app': return 'control-plane'
    system = aks.get('identity') or {}
    if system.get('type')=='SystemAssigned' and oid==system.get('principalId') and tenant==system.get('tenantId') and kind=='app':
        return 'control-plane'
    for value in (aks.get('identityProfile') or {}).values():
        if oid==value.get('objectId') and app==value.get('clientId') and kind=='app': return 'kubelet'
    return 'unresolved-principal'


def classify(plan, event, group, aks):
    """No implicit managed-actor or historical-child allowlist.

    An ARM path establishes syntax, not historical existence. Missing historical
    child inventory and unexplained managed effects stay blocking in this version.
    """
    rid=event['resourceId'].lower(); typ=field(event,'resourceType').lower()
    provider=field(event,'resourceProviderName').lower(); op=field(event,'operationName').lower()
    category=field(event,'category'); state=field(event,'status'); inventory=known(plan)
    prefix=f"/subscriptions/{plan['subscription_id']}/resourcegroups/{group}/providers/".lower()
    need(event['subscriptionId'].lower()==plan['subscription_id'].lower() and
         event['resourceGroupName'].lower()==group.lower() and rid.startswith(prefix), 'foreign event resource scope')
    need(provider==typ.split('/')[0], 'event provider/type disagreement')
    parent=None
    if rid not in inventory:
        # Only parse the exact VMSS/virtualMachines child shape; never authorize
        # by a shared prefix or by a health event's own resourceId assertion.
        parts=rid.split('/'); need(typ==VM and len(parts)==11 and parts[-2]=='virtualmachines' and parts[-1], 'unknown resource/ancestry')
        parent='/'.join(parts[:-2]); need(inventory.get(parent)==VMSS, 'wrong VM parent')
        raise ValueError('historical VM child existence/parent evidence missing')
    need(inventory[rid]==typ, 'event resource type mismatch')
    auth=event.get('authorization') or {}
    if op==ADVISOR:
        props=event.get('properties') or {};link=unquote(props.get('recommendationResourceLink','')).lower()
        need(category=='Recommendation' and event.get('caller')=='Microsoft.Advisor' and state=='Active' and
             event.get('level')=='Informational' and props.get('recommendationSchemaVersion')=='1.0' and
             props.get('recommendationCategory') in ('HighAvailability','Performance','Cost','Security','OperationalExcellence') and
             props.get('recommendationImpact') in ('Low','Medium','High') and props.get('recommendationType') and
             (event.get('claims') or {}) in ({}, {'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress':'Microsoft.Advisor'}) and auth.get('action',ADVISOR).lower()==ADVISOR and
             link.startswith('https://portal.azure.com/') and link.split('/resourceid/',1)[-1].rstrip('/')==rid,
             'invalid Advisor notification')
        return {'kind':'notification','actor':'platform-notification','parent':parent}
    health={'microsoft.resourcehealth/healthevent/activated/action':{'Active'},
            'microsoft.resourcehealth/healthevent/inprogress/action':{'In Progress','InProgress','Updated'},
            'microsoft.resourcehealth/healthevent/updated/action':{'Updated'}}
    if op in health:
        props=event.get('properties') or {}
        need(category=='ResourceHealth' and typ in (VMSS,VM) and state in health[op] and
             not auth and not event.get('claims') and not event.get('caller') and not event.get('httpRequest') and
             props.get('currentHealthStatus') in ('Available','Unavailable','Degraded','Unknown') and
             props.get('previousHealthStatus') in ('Available','Unavailable','Degraded','Unknown') and
             props.get('cause') in ('UserInitiated','PlatformInitiated','Unknown') and props.get('type')=='Downtime',
             'invalid Resource Health notification')
        return {'kind':'notification','actor':'no-causal-actor-proof','parent':parent}
    oid,tenant,app,kind=principal(event)
    need(tenant==plan['tenant_id'] and oid and app and kind in ('user','app'), 'missing/foreign actor tenant or identity type')
    need(category=='Administrative' and auth.get('action','').lower()==op and auth.get('scope','').lower()==rid,
         'administrative authorization/resource disagreement')
    need(event.get('operationId') and event.get('correlationId'), 'missing operation identity')
    if op in (DELETE_INSTANCES, LB_WRITE):
        role=actor_role(event,aks)
        # Known managed identity is not sufficient authority for a destructive
        # operation or proof of its instance set/configuration delta.
        raise ValueError('managed mutation effects/authority unresolved: '+role)
    need(rid==target(plan) and op in (STOP,START), 'unknown/intervening mutation')
    need(kind=='user' and sha(oid.encode())==plan['user_object_id_sha256'], 'foreign/unknown human operator')
    need(state in ('Started','Accepted','Succeeded'), 'failed/unknown lifecycle effect')
    return {'kind':'mutation','actor':'approved-human','parent':None}


def report(plan, read, now, anchor, helpers, *, phase='entry'):
    """Non-authorizing complete diagnostic. It never returns passed or Gate A."""
    need(phase in ('entry','shutdown'), 'unknown activity phase')
    version=REVISION3 if plan.get('version')==PLAN5 else VERSION
    result={'version':version,'diagnostic_only':True,'authorizes_dispatch':False,'phase':phase,
            'events':[],'operations':[],'predicates':[]}
    def predicate(name, action):
        try: action(); row={'name':name,'status':'passed'}
        except (ValueError,KeyError,TypeError,IndexError) as exc: row={'name':name,'status':'blocked','reason':str(exc)}
        result['predicates'].append(row)
        return row['status']=='passed'
    predicate('version',lambda:need((plan.get('version'),plan.get('activity_policy')) in ((PLAN,VERSION),(PLAN5,REVISION3)),'activity plan/rule binding required'))
    seen=set();events=[];aks=read('aks-before')
    for group,label in zip(helpers.GROUPS,('activity','node-activity')):
        envelope=read(label)
        def coverage():
            e=envelope; start,end=e['start'],e['end']
            need(e['version']==version and start==anchor-300 and 0<end-start<=10*86400,'activity interval/version')
            need(0<=now-end<=120 and e['started']<=end<=e['finished']<=now,'stale local collection coverage')
            pages=e['pages'];need(0<len(pages)<=20,'missing/excess activity pages')
            url=helpers.activity_url(plan['subscription_id'],group,start,end);visited=set()
            for index,page in enumerate(pages):
                need(page['url']==url and url not in visited and page['exit_code']==0,'page provenance/cycle');visited.add(url)
                body=page['body'];need(isinstance(body.get('value'),list) and len(body['value'])<=1000,'page shape/limit')
                url=body.get('nextLink')
                if url:helpers.continuation(url,helpers.activity_url(plan['subscription_id'],group,start,end))
                need(bool(url)==(index<len(pages)-1),'incomplete pagination')
        predicate(label+'.coverage',coverage)
        for pi,page in enumerate(envelope.get('pages',[])):
            for event in page.get('body',{}).get('value',[]):
                row={'source':label,'page':pi,'event_id':event.get('eventDataId'),'sha256':digest(event),'status':'passed','reasons':[]}
                result['events'].append(row);events.append(event)
                def check():
                    eid=event.get('eventDataId');need(eid and eid not in seen,'duplicate/missing event ID');seen.add(eid)
                    stamp=epoch(event['eventTimestamp']);submitted=epoch(event['submissionTimestamp'])
                    # Azure timestamps validate API-filter inclusion and internal
                    # ordering only. No assertion that Azure <= local wall time.
                    need(envelope['start']<=stamp<=envelope['end'] and stamp<=submitted,'event/filter or service timestamp contradiction')
                    row.update(classify(plan,event,group,aks))
                try:check()
                except (ValueError,KeyError,TypeError) as exc:row.update(status='blocked');row['reasons'].append(str(exc))
    groups={}
    for event in events:
        if field(event,'category')!='Administrative':continue
        key=(event.get('resourceId','').lower(),field(event,'operationName').lower(),principal(event),event.get('correlationId'))
        groups.setdefault(key,[]).append(event)
    for key,items in groups.items():
        states=[field(e,'status') for e in sorted(items,key=lambda e:epoch(e['eventTimestamp']))]
        # Administrative Write/Delete/Action documentation specifies start and
        # terminal records, not a universal intermediate Accepted record. V2
        # keeps its historical exact triple. V3 recognizes only these reviewed
        # operation families; transitions alone never authorize managed effects.
        supported=key[1] in (START,STOP,DELETE_INSTANCES,LB_WRITE)
        complete=states==['Started','Accepted','Succeeded']
        if version==REVISION3:
            complete=supported and states in (['Started','Succeeded'],['Started','Accepted','Succeeded'])
        # Operation IDs can differ between request acceptance and asynchronous
        # completion. Keep all IDs; correlation never substitutes for actor/effect.
        row={'resource_id':key[0],'operation':key[1],'correlation_id':key[3],
             'event_ids':[e.get('eventDataId') for e in items],'operation_ids':sorted({e.get('operationId','') for e in items}),
             'states':states,'transition_rule':('start-terminal-optional-acceptance-v1' if version==REVISION3 else 'exact-triple-v2'),'status':'passed' if complete else 'blocked'}
        result['operations'].append(row)
        predicate('operation.'+str(len(result['operations'])),lambda:need(complete,'missing/contradictory start-terminal evidence'))
    if phase=='entry':
        def stop():
            mutations=[e for e in events if field(e,'category')=='Administrative' and e.get('resourceId','').lower()==target(plan)]
            need(mutations and all(field(e,'operationName').lower()==STOP for e in mutations),'missing stop or intervening cluster mutation')
            successes=[e for e in mutations if field(e,'status')=='Succeeded'];need(len(successes)==1,'nonunique terminal stop')
            reference=read('stop-observation')
            need(helpers.sha(json.dumps(reference,sort_keys=True,separators=(',',':')).encode())==plan['stop_observation']['digest'],'changed stop observation')
            prior=[e for p in reference['pages'] for e in p['body']['value'] if digest(e)==digest(successes[0])]
            need(len(prior)==1,'terminal stop differs from frozen observed event')
            observed=reference['finished']
            need(reference['started']<=observed<=min(read(k)['started'] for k in ('activity','node-activity')),
                 'stop observation has no earlier local observation bound')
            need(now-max(anchor,observed)>=1800,'30-minute cooldown since observed terminal stop and local receipt')
        predicate('terminal-stop-and-local-cooldown',stop)
    result['blocked']=any(r['status']=='blocked' for r in result['predicates']+result['events'])
    return result


def require_activity(plan,read,now,anchor,helpers,*,phase='entry'):
    r=report(plan,read,now,anchor,helpers,phase=phase)
    need(not r['blocked'],'P5 activity v2 blocked; inspect non-authorizing diagnostic')
    return {'version':r['version'],'passed':True,'events':len(r['events']),
            'notifications':sum(e.get('kind')=='notification' for e in r['events']),
            'cooldown_basis':'local observation of exact terminal stop' if phase=='entry' else 'not required for shutdown',
            'coverage':'exhausted scoped API pages; publication latency remains unknown'}
