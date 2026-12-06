"""Prospective common write capture and retirement on the existing P5 substrate.

No launcher selects this implementation until its complete production closure is
qualified. Old entrypoints and readers keep their original defaults.
"""
import copy
import json
import pathlib
import sys
import time

pause=time.sleep
WRITER_GRACE_SECONDS=30

ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/p5'))
from m12_plan import load
base=load('m12_m1_base',ROOT/'scripts/m1/controller.py')
p4=base.p4
from reliops.environment.delayed_write import Operation, DevelopmentConfig, VERSION, reconcile, activation_measurement
from reliops.environment.delayed_write_ledger import Ledger
from reliops.environment.terminal_store import MONGO, REDIS, VERSION as STORE_VERSION
from reliops.environment.write_retirement import VERSION as RETIREMENT_VERSION
from reliops.evaluation.delayed_write_recovery import grade


class CommonWriteContract:
    recovery_grade=staticmethod(grade)
    config_model=DevelopmentConfig
    config_path='configs/m12/development-v1.json'
    actor_kind='deterministic_playbook'

    def __init__(self,args):
        super().__init__(args)
        p4.require(not self.ledger.events,'prospective lifecycle must start empty')
        self.ledger.close()
        self.ledger=Ledger(self.root/'lifecycle.jsonl',self.episode,self.initialization)
        self.machine.ledger=self.ledger
        self.report.update(version=VERSION,actor_kind=self.actor_kind)
        self.operations={};self.responses={}

    def command(self,label,argv,**kwargs):
        prefix=self.root/(f'{self.step+1:03d}-'+label)
        p4.save(str(prefix)+'.native-start.json',{'monotonic':time.monotonic(),'boottime':time.clock_gettime(time.CLOCK_BOOTTIME)})
        if kwargs.get('input') is not None:p4.save(str(prefix)+'.stdin',kwargs['input'])
        try:return super().command(label,argv,**kwargs)
        finally:p4.save(str(prefix)+'.native-end.json',{'monotonic':time.monotonic(),'boottime':time.clock_gettime(time.CLOCK_BOOTTIME)})

    def create(self,docs):
        docs=copy.deepcopy(docs)
        for doc in docs:
            if doc['kind']=='ConfigMap' and doc['metadata']['name']==self.helper:
                # The P5 parent replaces phase.py with its wrapper and supplies
                # common_phase.py. Its wrapper continues to attest one dispatch.
                doc['data']['terminal_redis.py']=(ROOT/'scripts/m12/terminal_redis.py').read_text()
        result=super().create(docs)
        return result

    def worker(self,mode,operation):
        # Execute the separately pinned prospective worker, staged in the helper.
        if mode=='phase':
            request=operation|{'remaining_seconds':max(0,self.deadline-time.monotonic())}
            response=p4.decode(self.command('worker-phase',self.k+['exec','-i',self.helper,'--','python3','/fixture/delayed_phase.py',mode,'/dev/stdin'],
                input=p4.encode(request),timeout=max(1,self.deadline-time.monotonic())).stdout)
            p4.require(response.get('write_attempted') is True and response.get('write_uncertain') is False,
                       'phase write absent or transport-uncertain')
            return response
        return super().worker(mode,operation)

    def native_collection(self,label,deployment,db,collection):
        query=f'var c=db.getSiblingDB("{db}").getCollection("{collection}"); print("P4COUNT:"+c.count()); c.find({{}}).sort({{_id:1}}).limit(6).forEach(printjsononeline); print("P4COUNT:"+c.count());'
        raw=self.command(label,self.k+['exec','deployment/'+deployment,'--','mongo','--quiet','--eval',query],timeout=25).stdout.decode()
        lines=raw.strip().splitlines()
        p4.require(len(lines)>=2 and lines[0].startswith('P4COUNT:') and lines[-1]==lines[0],'incomplete Mongo count/capture')
        count=int(lines[0].split(':')[1]);rows=p4.protected_records.parse_records('\n'.join(lines[1:-1])) if len(lines)>2 else []
        p4.require(0<=count<=6 and len(rows)==count and len({r['_id']['$oid'] for r in rows})==count,'extra/duplicate/incomplete unfiltered collection')
        return rows,{'before':count,'after':count}

    def snapshot(self,label):
        snap={'version':VERSION,'episode_id':self.episode,'initialization_id':self.initialization,'namespace':self.namespace,
              'complete':True,'counts':{},'native_counts':{},'capture_started':time.monotonic(),
              'targets':{'users':['deployment/user-mongodb','user','user'],'posts':['deployment/post-storage-mongodb','post','post']}}
        for kind,deployment,db in (('users','user-mongodb','user'),('posts','post-storage-mongodb','post')):
            rows,counts=self.native_collection(label+'-'+kind,deployment,db,db)
            p4.require(len(rows)<6 if kind=='users' else len(rows)<=6,'native collection bound')
            snap[kind]=rows;snap['counts'][kind]=len(rows);snap['native_counts'][kind]=counts
        snap['capture_finished']=time.monotonic();p4.save(self.root/(label+'.json'),snap)
        return snap

    def operation(self,phase,before):
        token='op_'+p4.secrets.token_hex(16)
        return Operation(episode_id=self.episode,initialization_id=self.initialization,namespace=self.namespace,phase=phase,
            actor='independent_grader' if phase=='final_grade' else 'trusted_controller',op_id=token,token=token,
            endpoint='http://nginx-thrift:8080/api/post/compose',payload={'post_type':'0','text':'ReliOps P4 '+token},target='p2_alice',
            deadline_monotonic=self.deadline,expected_effect='absent_at_capture' if phase=='fault_activation' else 'complete',
            pre_state_sha256=p4.digest(before)).model_dump()

    def phase(self,phase,before,continue_deadline=False):
        if not continue_deadline:self.transition(phase,p4.PHASE_SECONDS[phase])
        operation=self.operation(phase,before);self.ledger.reserve(operation);self.operations[phase]=operation
        p4.save(self.root/(phase+'-operation.json'),operation)
        try:response=self.worker('phase',operation)
        except BaseException as exc:
            self.ledger.append('app_response',op_id=operation['op_id'],error=type(exc).__name__,effect='unknown')
            raise
        self.responses[phase]=response
        self.ledger.append('app_response',op_id=operation['op_id'],response=response)
        p4.save(self.root/(phase+'-response.json'),response)
        reconciliation_start=time.monotonic()
        if phase=='fault_activation':self.deadline=min(self.deadline,reconciliation_start+30)
        after=self.snapshot(phase+'-after')
        unchanged=before['users']==after['users'] and all(p in after['posts'] for p in before['posts'])
        new=[p for p in after['posts'] if p not in before['posts']]
        absent=unchanged and not new
        complete=unchanged and len(new)==1 and response['http_success'] and response['user_post']==response['home_post']==p4.api_post(new[0]) and new[0]['text']==operation['payload']['text']
        if phase=='final_grade':
            additions=reconcile(before,after,{k:self.operations[k] for k in ('fault_activation','final_grade')},
                                {k:self.responses[k] for k in ('fault_activation','final_grade')},require_final=False)
            complete='final_grade' in additions
            absent='final_grade' not in additions
        effect='absent_at_capture' if phase in ('fault_activation','final_grade') and absent else 'complete' if complete else 'partial'
        self.ledger.append('app_reconciled',op_id=operation['op_id'],effect=effect,http_success=response['http_success'],
            user_post=response['user_post'],home_post=response['home_post'],snapshot_unchanged=absent,pre_state_sha256=p4.digest(before))
        if phase=='fault_activation':
            p4.require(absent and not response['http_success'],'invalid setup: activation absence not observed')
            captures=[after]
            for i in range(2):
                time.sleep(2);check=self.snapshot('activation-reconcile-'+str(i));captures.append(check)
                p4.require(check['users']==before['users'] and check['posts']==before['posts'] and time.monotonic()-reconciliation_start<=30,
                           'activation reconciliation incomplete/late')
            self.report['activation_absence_captures']=captures
        else:p4.require(complete or (phase=='final_grade' and absent),'fresh phase create/read incomplete')
        if phase=='healthy_preflight':
            self.report['protected_social_graph']=self.native_collection('protected-social-graph','social-graph-mongodb','social-graph','social-graph')[0]
        return after,response

    def final_grade(self):
        self.transition('final_grade',120)
        after,response=self.phase('final_grade',self.report['protected_snapshot'],continue_deadline=True)
        self.report['final_snapshot']=after;self.report['final_http']=response['http']
        self.report['mutation_audit_complete']=self.audit_mutations()
        configuration=self.get('deployments,services,configmaps')
        p4.save(self.root/'pre-retirement-configuration.json',configuration)
        self.report['pre_retirement_configuration_sha256']=p4.digest(configuration)
        support=self.support_score(self.journal);p4.save(self.root/'functional-support.json',support)
        needed={'inspect_service','inspect_endpoints','inspect_workload','run_diagnostic'}
        if self.actor_kind=='deterministic_playbook':
            p4.require(needed<={e.get('tool') for e in self.journal if e['event']=='read_request'},'required diagnosis tools missing')
        p4.save(self.root/'functional-report.json',self.report)
        # Admission waits for terminal store capture and namespace destruction.

    def _container(self,pod):
        statuses=pod['status']['containerStatuses']
        p4.require(len(statuses)==1 and statuses[0]['state'].get('running') is not None and statuses[0]['containerID'],'store not running')
        return {'container_id':statuses[0]['containerID'],'restart_count':statuses[0]['restartCount']}

    def _retire_and_capture(self,inventory,namespace,start):
        deployments={r['metadata']['name']:r for r in inventory if r['kind']=='Deployment'}
        p4.require(len(deployments)==27 and set(MONGO+REDIS)<set(deployments),'terminal workload set')
        names=sorted(set(deployments)-set(MONGO+REDIS))
        grace={name:deployments[name]['spec']['template']['spec']['terminationGracePeriodSeconds'] for name in names}
        p4.require(all(type(seconds) is int and 0<=seconds<=WRITER_GRACE_SECONDS for seconds in grace.values()),
                   'writer grace exceeds qualified bound')
        proof={'version':RETIREMENT_VERSION,'episode_id':self.episode,'initialization_id':self.initialization,'namespace':self.namespace,
            'namespace_uid':self.namespace_uid,'owner':self.owner,'session':self.session,'namespace_before':namespace,'owned_before':inventory,
            'reset_started':start,'reset_deadline':start+480,'reset_started_boottime':self.reset_boot,
            'clock_boot_id':p4.campaign_clock.sample()['boot_id'],'configuration_sha256':self.report['pre_retirement_configuration_sha256'],
            'functional_snapshot_sha256':p4.digest(self.report['final_snapshot']),'functional_http_sha256':p4.digest(self.report['final_http']),
            'writer_deletes':{},'stores':{},'unlock_commands':[]}
        apps=p4.client.AppsV1Api(self.core.api_client)
        for name in names:
            body={'preconditions':{'uid':deployments[name]['metadata']['uid']},'propagationPolicy':'Foreground'}
            record={'name':name,'namespace':self.namespace,'body':body,'started':time.monotonic()}
            self.ledger.append('writer_delete_intent',**record)
            response=apps.delete_namespaced_deployment(name,self.namespace,body=body,_request_timeout=(5,20))
            record.update(returncode=0,finished=time.monotonic(),response=self.core.api_client.sanitize_for_serialization(response))
            proof['writer_deletes'][name]=record;p4.save(self.root/('retire-'+name+'.json'),record)
        # Diagnostic pods have the same native grace period. Delete their exact
        # pre-authorized UIDs now so the single grace wait covers them as well.
        proof['helper_deletes']={}
        store_selectors=[deployments[n]['spec']['selector']['matchLabels'] for n in MONGO+REDIS]
        for pod in [r for r in inventory if r['kind']=='Pod']:
            meta=pod['metadata']
            if meta['name']==self.helper or any(all(meta.get('labels',{}).get(k)==v for k,v in selector.items()) for selector in store_selectors):continue
            if any(all(meta.get('labels',{}).get(k)==v for k,v in deployments[n]['spec']['selector']['matchLabels'].items()) for n in names):continue
            p4.require(meta['name'] in (self.gateway_helper,'p5-gate-tcp'),'unexpected application pod')
            seconds=pod['spec']['terminationGracePeriodSeconds']
            p4.require(type(seconds) is int and 0<=seconds<=WRITER_GRACE_SECONDS,'helper grace exceeds qualified bound')
            grace[meta['name']]=seconds
            body={'preconditions':{'uid':meta['uid']}}
            record={'name':meta['name'],'namespace':self.namespace,'body':body,'started':time.monotonic()}
            self.ledger.append('terminal_helper_delete_intent',**record)
            response=self.core.delete_namespaced_pod(meta['name'],self.namespace,body=body,_request_timeout=(5,20))
            record.update(returncode=0,finished=time.monotonic(),response=self.core.api_client.sanitize_for_serialization(response))
            proof['helper_deletes'][meta['name']]=record
            p4.save(self.root/('retire-helper-'+meta['name']+'.json'),record)
        # Foreground deletion honors the pods' declared grace period. Give that
        # existing period time to elapse before the unchanged single native
        # deletion wait. This adds no polling and never restarts the reset clock.
        now=time.monotonic();not_before=max(row['finished'] for row in [*proof['writer_deletes'].values(),*proof['helper_deletes'].values()])+max(grace.values())
        delay=max(0,not_before-now)
        p4.require(delay<=WRITER_GRACE_SECONDS and now+delay+30<self.deadline,'writer retirement reset reserve')
        p4.save(self.root/'writer-grace-wait.json',{'version':'m12-writer-grace-wait-v1','started':now,
            'not_before':not_before,'delay_seconds':delay,'configured_grace_seconds':grace,
            'reset_deadline':self.deadline,'additional_native_reads':0})
        pause(delay)
        p4.save(self.root/'writer-grace-wait-complete.json',{'finished':time.monotonic(),'reset_deadline':self.deadline})
        self.command('writers-deleted',self.k+['wait','--for=delete',*['deployment/'+n for n in names],'--timeout=25s'],timeout=30)
        if proof['helper_deletes']:
            self.command('diagnostic-helpers-deleted',self.k+['wait','--for=delete',*['pod/'+n for n in sorted(proof['helper_deletes'])],'--timeout=25s'],timeout=30)
        remaining=self.refresh_owned();proof['writers_absent_at']=time.monotonic();proof['owned_after_retirement']=remaining
        pods=[r for r in remaining if r['kind']=='Pod']
        proof['helper_uid']=next(p['metadata']['uid'] for p in pods if p['metadata']['name']==self.helper)
        for name in MONGO+REDIS:
            selector=deployments[name]['spec']['selector']['matchLabels']
            candidates=[p for p in pods if all(p['metadata'].get('labels',{}).get(k)==v for k,v in selector.items())]
            p4.require(len(candidates)==1,'terminal store pod membership');pod=candidates[0];container=self._container(pod)
            argv=['mongo','--quiet','--eval','printjsononeline(db.adminCommand({fsync:1,lock:true}))'] if name in MONGO else ['redis-cli','CLIENT','PAUSE','480000','WRITE']
            fence={'pod_uid':pod['metadata']['uid'],'pod_name':pod['metadata']['name'],'deployment_uid':deployments[name]['metadata']['uid'],
                   **container,'container_before':container,'argv':argv,'started':time.monotonic()}
            self.ledger.append('store_fence_intent',store=name,**fence)
            raw=self.command('fence-'+name,self.k+['exec',pod['metadata']['name'],'--',*argv],timeout=30).stdout
            result=p4.protected_records.parse_records(raw.decode())[0] if name in MONGO else raw.decode().strip()
            if name in MONGO and isinstance(result.get('lockCount'),dict):result['lockCount']=int(result['lockCount']['$numberLong'])
            fence.update(response=result,returncode=0,finished=time.monotonic());proof['stores'][name]=fence
        self.report['terminal_snapshot']=self.snapshot('terminal-snapshot')
        stores={'version':STORE_VERSION,'episode_id':self.episode,'initialization_id':self.initialization,'namespace':self.namespace,
                'capture_started':time.monotonic(),'protected_social_graph':self.report['protected_social_graph'],'redis':{}}
        for key,name,db in (('social_graph','social-graph-mongodb','social-graph'),('user_timeline','user-timeline-mongodb','user-timeline')):
            stores[key]=self.native_collection('terminal-'+key,name,db,db)[0]
        for name in REDIS:
            fence=proof['stores'][name];pod=next(p for p in pods if p['metadata']['uid']==fence['pod_uid'])
            raw=self.command('terminal-'+name,self.k+['exec','-i',self.helper,'--','python3','/fixture/terminal_redis.py'],
                input=p4.encode({'host':pod['status']['podIP'],'seconds':min(25,self.deadline-time.monotonic())}),timeout=30).stdout
            stores['redis'][name]=p4.decode(raw)
        stores['capture_finished']=time.monotonic();self.report['terminal_stores']=stores
        for name in MONGO:
            fence=proof['stores'][name]
            raw=self.command('terminal-lock-'+name,self.k+['exec',fence['pod_name'],'--','mongo','--quiet','--eval','printjsononeline({fsyncLock:db.currentOp().fsyncLock})'],timeout=25).stdout
            fence['terminal_lock']=p4.protected_records.parse_records(raw.decode())[0]
        finalpods=self.get('pods')['items'];proof['pods_after_capture']=finalpods
        for fence in proof['stores'].values():
            pod=next(p for p in finalpods if p['metadata']['uid']==fence['pod_uid'])
            fence['container_after']=self._container(pod)
        self.report['activation_measurement']=activation_measurement(self.report['activation_absence_captures'],
            [self.report['final_snapshot'],self.report['terminal_snapshot']],self.operations['fault_activation'],self.report['protected_snapshot'])
        self.ledger.append('activation_terminal_reconciled',op_id=self.operations['fault_activation']['op_id'],measurement=self.report['activation_measurement'])
        p4.save(self.root/'terminal-stores.json',stores);p4.save(self.root/'retirement-before-destruction.json',proof)
        return proof

    def cleanup(self):
        # One reset clock begins before writer retirement. Never call the old
        # cleanup afterward: that would restart its 480-second window.
        started=time.monotonic();self.deadline=started+480
        reset_boot=time.clock_gettime(time.CLOCK_BOOTTIME)
        self.reset_boot=reset_boot
        self.machine.advance('reset',self.deadline)
        self.ledger.append('reset_start',deadline_monotonic=self.deadline)
        if self.namespace_uid is None:
            if not getattr(self,'namespace_absence_verified',False):return
            raw=self.command('namespace-create-reconciliation',self.kbase+['get','namespace',self.namespace,'--ignore-not-found','-o','json']).stdout
            if not raw.strip():return
            ns=p4.decode(raw);p4.owned_namespace(ns,self.owner,self.session);self.namespace_uid=ns['metadata']['uid']
        failure=None
        if self.binding is not None and not getattr(self,'revoked',False):
            try:self.revoke()
            except Exception as exc:
                failure=exc;p4.save(self.root/'revocation-failure.json',p4.exception_record(exc))
        export=self.command('fixture-state-export',self.k+['exec',self.helper,'--','tar','czf','-','-C','/state','.'],check=False)
        p4.require(export.returncode==0,'state export failed; quarantine before deletion')
        p4.save(self.root/'fixture-state.tar.gz',export.stdout)
        inventory=self.refresh_owned();namespace=self.get('namespace',self.namespace)
        p4.authorize_deletion(namespace,self.owner,self.session,self.namespace_uid,inventory,self.expected)
        old_pods=[r['metadata']['uid'] for r in inventory if r['kind']=='Pod']
        proof=None
        if 'final_snapshot' in self.report:
            try:
                # Read only exact regular files from the trusted native export;
                # never extract or follow archive links into the filesystem.
                from evidence import native_operations
                self.report['native_operations']=native_operations(export.stdout)
                proof=self._retire_and_capture(inventory,namespace,started)
            except Exception as exc:
                failure=exc;p4.save(self.root/'terminal-reconciliation-failure.json',p4.exception_record(exc))
        # Even a partial retirement/fence failure proceeds only through unchanged
        # namespace ownership/UID authorization. It never becomes admission.
        inventory=self.refresh_owned();namespace=self.get('namespace',self.namespace)
        p4.authorize_deletion(namespace,self.owner,self.session,self.namespace_uid,inventory,self.expected)
        self.ledger.append('namespace_delete_intent',namespace=self.namespace,uid=self.namespace_uid,owned=self.expected)
        delete_started=time.monotonic();body={'preconditions':{'uid':self.namespace_uid}}
        self.core.delete_namespace(self.namespace,body=body,_request_timeout=(5,20))
        self.command('namespace-deleted',self.kbase+['wait','--for=delete','namespace/'+self.namespace,'--timeout=180s'],timeout=185)
        absent=self.command('namespace-confirm-absent',self.kbase+['get','namespace',self.namespace,'--ignore-not-found','-o','json']).stdout
        p4.require(not absent.strip(),'old namespace remains')
        pods=p4.decode(self.command('old-pods-absent',self.kbase+['get','pods','-A','-o','json']).stdout)
        p4.require(not any(p['metadata']['uid'] in old_pods or p['metadata']['namespace']==self.namespace for p in pods['items']),'old pods remain')
        if proof is not None:
            proof.update(namespace_delete_started=delete_started,namespace_delete_body=body,namespace_after=None,
                         pods_after=pods,namespace_absent_at=time.monotonic(),namespace_absent_boottime=time.clock_gettime(time.CLOCK_BOOTTIME),command_trace_complete=True)
            self.report['retirement']=proof
            self.report['shared_state_unchanged']=failure is None
        runtime=self.root/'runtime'
        if runtime.exists():
            p4.shutil.copytree(runtime/'audit',self.root/'archived-audit');p4.shutil.rmtree(runtime)
        local={'clock_boot_id':p4.campaign_clock.sample()['boot_id'],'reset_started_boottime':reset_boot,'reset_started_monotonic':started,
            'namespace_absent':True,'old_pods_absent':True,'grants_absent':True,'old_token_denied':getattr(self,'revoked',False),
            'old_capability_denied':getattr(self,'revoked',False),'old_observation_denied':getattr(self,'revoked',False),
            'processes_gone':True,'credential_roots_removed':not runtime.exists(),'history_roots_inaccessible':not runtime.exists(),
            'no_pvc_or_host_state':True,'shared_state_unchanged':self.report.get('shared_state_unchanged',False)}
        if self.actor_kind=='model':
            count=getattr(self,'retired_observation_count',None)
            local.update(retired_observation_count=count,
                         old_observation_denied=getattr(self,'revoked',False) if count else None,
                         trusted_guessed_denial=getattr(self,'revoked',False) if count==0 else None)
        p4.save(self.root/'reset-local.json',local);self.ledger.append('reset_local_complete',proof=local)
        if proof is not None and failure is None:
            from evidence import verify_native
            verify_native(self.root,self.report,self.ledger.events)
            recovery=self.recovery_grade(self.report,self.ledger.events,self.journal)
            support=self.support_score(self.journal)
            p4.save(self.root/'recovery.json',recovery);p4.save(self.root/'support.json',support);p4.save(self.root/'report.json',self.report)
            if self.actor_kind=='deterministic_playbook':
                p4.require(recovery['verified_recovery'] and support['classification']=='supported','independent prospective admission grade failed')
            else:p4.require(recovery['measurements_complete'],'independent prospective measurements incomplete')
        if failure is not None:raise RuntimeError('terminal proof incomplete; owned cleanup completed') from failure


class Cycle(CommonWriteContract,base.Cycle):
    def create(self,docs):
        docs=copy.deepcopy(docs)
        for doc in docs:
            if doc['kind']=='ConfigMap' and doc['metadata']['name']==self.helper:
                doc['data']['delayed_phase.py']=(ROOT/'scripts/m12/phase.py').read_text()
        return super().create(docs)


if __name__=='__main__':
    import os
    from m12_plan import validate_m1
    from m12_delayed_plan import validate
    from trusted_env import check_running,check_exec_config
    plan=json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes())
    validate_m1(plan,live=False);validate(plan)
    check_running(plan);check_exec_config(plan['kubeconfig'],plan)
    p4.main(Cycle)
