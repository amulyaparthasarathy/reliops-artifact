"""Present cleanup of one sealed pre-application installation, never an old reset pass.

Runs only inside the replacement's reserved startup and before unchanged Gate B.
No actor, fixture application request, new namespace or research outcome is made.
"""
import json,pathlib,subprocess,sys,time,os
from m12_plan import bound,need,load,ROOT,digest
from production_preactivation import save,ref
from reliops.environment.p4_binding import owned_namespace
from reliops.environment.p4_reset import authorize_deletion
KINDS='deployments,replicasets,pods,services,endpoints,endpointslices,configmaps,secrets,serviceaccounts,roles,rolebindings,networkpolicies,persistentvolumeclaims,statefulsets,daemonsets,jobs,cronjobs,leases'


def owned_inventory(namespace,inventory,cleanup):
    owned_namespace(namespace,cleanup['owner'],cleanup['session'],cleanup['uid'])
    pending=list(inventory);owned={}
    while pending:
        accepted=[]
        for row in pending:
            m=row['metadata'];kind=row['kind'];a=m.get('annotations',{});labels=m.get('labels',{})
            need(m.get('namespace')==cleanup['namespace'] and m.get('uid'),'cleanup namespace/UID')
            need(kind not in ('PersistentVolumeClaim','StatefulSet','DaemonSet','Job','CronJob','Lease'),
                 'unexpected persistent/independent workload during pre-application cleanup')
            known=labels.get('reliops-owner')==cleanup['owner'] and labels.get('reliops-session')==cleanup['session']
            helm=labels.get('app.kubernetes.io/managed-by')=='Helm' and a.get('meta.helm.sh/release-name')=='reliops-p4' and a.get('meta.helm.sh/release-namespace')==cleanup['namespace']
            generated=any(o.get('uid') in owned.values() for o in m.get('ownerReferences',[]))
            infrastructure=(kind=='ServiceAccount' and m['name']=='default') or (kind=='ConfigMap' and m['name']=='kube-root-ca.crt')
            release=kind=='Secret' and row.get('type')=='helm.sh/release.v1' and labels.get('owner')=='helm' and labels.get('name')=='reliops-p4'
            endpoints=kind=='Endpoints' and 'Service/'+m['name'] in owned
            if known or helm or generated or infrastructure or release or endpoints:
                owned[kind+'/'+m['name']]=m['uid'];accepted.append(row)
        need(accepted,'foreign/unknown object prevents cleanup')
        pending=[r for r in pending if r not in accepted]
    authorize_deletion(namespace,cleanup['owner'],cleanup['session'],cleanup['uid'],inventory,owned)
    return owned


def run(plan,path,campaign):
    if 'engineering_successor' not in plan.get('m2_doc',{}):return
    from m2_doc_successor import bind_plan,verify_record
    record=bind_plan(plan)
    if str(campaign)!=plan['campaign_paths'][0]:
        completed=pathlib.Path(plan['campaign_paths'][0])/'engineering-cleanup/COMPLETE.json'
        need(completed.is_file() and json.loads(completed.read_bytes())['cleanup_verified'],'prior engineering cleanup absent')
        verify_cleanup(plan,pathlib.Path(plan['campaign_paths'][0]))
        return
    verify_record(plan['m2_doc']['engineering_successor'])
    c=record['cleanup'];out=campaign/'engineering-cleanup';out.mkdir(mode=0o700)
    anchor=json.loads((campaign/'clock-anchor.json').read_bytes())
    deadline=min(anchor['wall']+2700,time.time()+300)
    need(deadline-time.time()>=180,'no reserved time for cleanup')
    kube=['kubectl','--kubeconfig',plan['kubeconfig'],'--context','withheld-cluster-name.invalid','--request-timeout=20s']
    count=0
    def command(label,args,*,binary=False,allow_failure=False,timeout=40):
        nonlocal count
        count+=1;need(count<=12 and deadline-time.time()>1,'finite cleanup command/deadline')
        save(out/(label+'.command.json'),args)
        started=time.time();limit=min(timeout,deadline-started)
        result=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=limit)
        (out/(label+'.stdout')).write_bytes(result.stdout);(out/(label+'.stderr')).write_bytes(result.stderr)
        save(out/(label+'.result.json'),{'returncode':result.returncode,'started':started,'timeout':limit,'finished':time.time()})
        need(allow_failure or result.returncode==0,'cleanup read/export failed')
        return result if binary else json.loads(result.stdout) if result.stdout.strip() else None
    namespace=command('namespace',kube+['get','namespace',c['namespace'],'-o','json'])
    inventory=command('inventory',kube+['-n',c['namespace'],'get',KINDS,'-o','json'])
    need(not inventory.get('metadata',{}).get('continue'),'incomplete cleanup inventory')
    owned=owned_inventory(namespace,inventory['items'],c)
    # Export available helper state; absence is accepted only for this sealed
    # pre-application installation, which has no app_intent or scoped actor.
    helpers=[x for x in inventory['items'] if x['kind']=='Pod' and x['metadata']['name']=='p4-fixture']
    exports=[]
    if helpers:
        need(len(helpers)==1,'ambiguous fixture helper')
        result=command('fixture-state-export',kube+['-n',c['namespace'],'exec','p4-fixture','--','tar','czf','-','-C','/state','.'],binary=True,allow_failure=True)
        exports.append({'available':result.returncode==0,'bytes':len(result.stdout),'sha256':digest(result.stdout)})
    save(out/'PRESERVED.json',{'namespace':ref(out/'namespace.stdout'),'inventory':ref(out/'inventory.stdout'),
        'owned':owned,'helper_exports':exports,'pre_application_only':True,'failed_evidence_unchanged':record['inventory']})
    # Recheck exact UID and complete ownership immediately before deletion.
    latest=command('namespace-final',kube+['get','namespace',c['namespace'],'-o','json'])
    final=command('inventory-final',kube+['-n',c['namespace'],'get',KINDS,'-o','json'])
    need(not final.get('metadata',{}).get('continue'),'incomplete final cleanup inventory')
    current=owned_inventory(latest,final['items'],c)
    need(all(k not in owned or owned[k]==v for k,v in current.items()),'cleanup resource identity changed')
    need(deadline-time.time()>=225,'cleanup deletion/absence reserve unavailable')
    from kubernetes import client,config
    api=config.new_client_from_config(config_file=plan['kubeconfig'],context='withheld-cluster-name.invalid')
    try:
        save(out/'DELETE_INTENT.json',{'namespace':c['namespace'],'uid':c['uid'],'body':{'preconditions':{'uid':c['uid']}},'at':time.time()})
        try:client.CoreV1Api(api).delete_namespace(c['namespace'],body={'preconditions':{'uid':c['uid']}},_request_timeout=(5,20))
        except Exception as exc:
            save(out/'DELETE_FAILURE.json',{'type':type(exc).__name__,'http_content':'omitted'})
            raise ValueError('bounded cleanup deletion failed') from None
        save(out/'DELETE_ACCEPTED.json',{'at':time.time()})
    finally:api.close()
    command('namespace-wait',kube+['wait','--for=delete','namespace/'+c['namespace'],'--timeout=180s'],binary=True,timeout=185)
    absent=command('namespace-absent',kube+['get','namespace',c['namespace'],'--ignore-not-found','-o','json'])
    need(absent is None,'interrupted namespace remains')
    pods=command('pods-after',kube+['get','pods','-A','-o','json']);uids={x['metadata']['uid'] for x in final['items'] if x['kind']=='Pod'}
    need(not pods.get('metadata',{}).get('continue') and not any(x['metadata']['uid'] in uids or x['metadata']['namespace']==c['namespace'] for x in pods['items']),'interrupted Pods remain')
    save(out/'COMPLETE.json',{'version':'m2-doc-present-cleanup-v1','cleanup_verified':True,'candidate':plan['candidate'],
        'successor':plan['m2_doc']['engineering_successor'],'namespace_uid':c['uid'],'completed':time.time(),
        'old_reset_certified':False,'old_final_witness_certified':False,'application_requests':0,'evaluated_requests':0,
        'commands':count,'deadline':deadline})
    save(out/'SHA256.json',{f.name:digest(f.read_bytes()) for f in sorted(out.iterdir()) if f.is_file()})
    verify_cleanup(plan,campaign)


def verify_cleanup(plan,campaign):
    record=json.loads(bound(plan['m2_doc']['engineering_successor']).read_bytes());c=record['cleanup']
    out=pathlib.Path(campaign)/'engineering-cleanup'
    hashes=json.loads((out/'SHA256.json').read_bytes())
    need(hashes=={f.name:digest(f.read_bytes()) for f in out.iterdir() if f.is_file() and f.name!='SHA256.json'},'cleanup evidence changed')
    read=lambda name:json.loads((out/name).read_bytes())
    result=read('COMPLETE.json');anchor=read('../clock-anchor.json')
    need(result['candidate']==plan['candidate'] and result['successor']==plan['m2_doc']['engineering_successor'] and
         result['cleanup_verified'] and result['old_reset_certified'] is False and result['old_final_witness_certified'] is False and
         result['namespace_uid']==c['uid'] and result['application_requests']==result['evaluated_requests']==0 and
         result['completed']<=result['deadline']<=anchor['wall']+2700,'cleanup completion binding/deadline')
    kube=['kubectl','--kubeconfig',plan['kubeconfig'],'--context','withheld-cluster-name.invalid','--request-timeout=20s']
    expected={'namespace':kube+['get','namespace',c['namespace'],'-o','json'],
      'inventory':kube+['-n',c['namespace'],'get',KINDS,'-o','json'],
      'namespace-final':kube+['get','namespace',c['namespace'],'-o','json'],
      'inventory-final':kube+['-n',c['namespace'],'get',KINDS,'-o','json'],
      'namespace-wait':kube+['wait','--for=delete','namespace/'+c['namespace'],'--timeout=180s'],
      'namespace-absent':kube+['get','namespace',c['namespace'],'--ignore-not-found','-o','json'],
      'pods-after':kube+['get','pods','-A','-o','json']}
    if (out/'fixture-state-export.command.json').exists():
        expected['fixture-state-export']=kube+['-n',c['namespace'],'exec','p4-fixture','--','tar','czf','-','-C','/state','.']
    need(len(expected)==result['commands']<=12 and {f.name.removesuffix('.command.json') for f in out.glob('*.command.json')}==set(expected),'cleanup command membership')
    for label,args in expected.items():
        r=read(label+'.result.json')
        need(read(label+'.command.json')==args and (r['returncode']==0 or label=='fixture-state-export') and
             anchor['wall']<=r['started']<=r['finished']<=result['completed'] and
             r['finished']-r['started']<=r['timeout']+1,'cleanup native command/result')
    before=read('inventory.stdout')['items'];after=read('inventory-final.stdout')['items']
    first=owned_inventory(read('namespace.stdout'),before,c);last=owned_inventory(read('namespace-final.stdout'),after,c)
    need(all(k not in first or first[k]==v for k,v in last.items()),'cleanup resource identity continuity')
    deletion=read('DELETE_INTENT.json')
    need(deletion['namespace']==c['namespace'] and deletion['uid']==c['uid'] and deletion['body']=={'preconditions':{'uid':c['uid']}} and
         read('DELETE_ACCEPTED.json')['at']>=deletion['at'],'cleanup UID-conditioned deletion')
    need(not (out/'namespace-absent.stdout').read_bytes().strip(),'cleanup namespace still present')
    pods=read('pods-after.stdout');uids={x['metadata']['uid'] for x in after if x['kind']=='Pod'}
    need(not pods.get('metadata',{}).get('continue') and not any(x['metadata']['uid'] in uids or x['metadata']['namespace']==c['namespace'] for x in pods['items']),'cleanup Pods still present')
    return result


if __name__=='__main__':
    path=pathlib.Path(sys.argv[1]);run(json.loads(path.read_bytes()),path,pathlib.Path(sys.argv[2]))
