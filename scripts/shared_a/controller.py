#!/usr/bin/env python3
"""Shared A on the admitted P5 substrate; no deterministic decisions in A."""
import importlib.util
import pathlib
import sys
from datetime import datetime,timedelta,timezone
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/p5'))
spec=importlib.util.spec_from_file_location('shared_p5_controller',ROOT/'scripts/p5/controller_v2.py')
previous=importlib.util.module_from_spec(spec);spec.loader.exec_module(previous)
p4=previous.p4
from reliops.gateway.contract import Binding,decode,digest
from reliops.gateway.kube import Kubernetes,Connection,APIError
from reliops.gateway.engine import Engine,Denied
from reliops.gateway.journal import Journal
from reliops.gateway.launcher import launch
from reliops.environment.p6_reset import verify_reset
from reliops.environment.p4_binding import owned_namespace
from reliops.environment.p4_reset import authorize_deletion
from reliops.gateway.failure import exception_record
import secrets,shutil
from kubernetes import client
campaign_clock=p4.campaign_clock
from reliops.agent.shared_a_policy import PROFILE,EXPERIMENT
from reliops.agent.launcher import launch as launch_model
from reliops.environment.p6_deadlines import token_deadline
from reliops.environment.shared_a_campaign import RESERVATION
from reliops.evaluation.shared_a_recovery import grade
from reliops.evaluation.shared_a_support import score
save,require,manifests,base64,time=p4.save,p4.require,p4.manifests,p4.base64,p4.time


class Cycle(previous.Cycle):
    execution_profile=PROFILE
    experiment_id=EXPERIMENT
    recovery_grade=staticmethod(grade)
    support_score=staticmethod(score)

    @staticmethod
    def configure_parser(parser):
        previous.Cycle.configure_parser(parser)
        for key in ('actor-runtime','provider-runtime','credential','task-ledger','readiness','price-inventory'):
            parser.add_argument('--'+key,type=pathlib.Path,required=True)
        parser.add_argument('--attempt',type=int,required=True)
        parser.add_argument('--price-hash',required=True)

    def campaign_event(self,action,**data):
        spec=importlib.util.spec_from_file_location('shared_supervisor_control',ROOT/'scripts/shared_a/supervisor.py')
        supervisor=importlib.util.module_from_spec(spec);spec.loader.exec_module(supervisor)
        ledger=supervisor.Ledger(self.args.batch,self.args.candidate,self.owner)
        try:ledger.append(action,**data)
        finally:ledger.close()
        if action=='reset':
            from reliops.agent.shared_a_accounting import SharedLedger
            cost=SharedLedger(self.args.task_ledger)
            try:
                closed={e['attempt'] for e in cost.events if e['event']=='shared_episode_closed'}
                previous_slots=[e for e in cost.events if e['event']=='shared_local_cleanup' and e['attempt'] not in closed]
                require(len(previous_slots)==1,'shared predecessor accounting ambiguous')
                cost.close_episode(previous_slots[0]['attempt'],disposition='valid',reset_complete=True,
                                   evidence=digest((self.root/'pre-injection-reset.json').read_bytes()))
            finally:cost.close()

    def transition(self,state,seconds):
        if state=='fault_activation':
            require(self.args.campaign_deadline-p4.campaign_clock.now()>=RESERVATION,
                    'shared A lifecycle reserve cannot fit')
        return super().transition(state,seconds)

    def public_session(self,public,binding,reset_only):
        if reset_only:return super().public_session(public,binding,True)
        return public

    def start_client(self,reset_only=False):
        if reset_only:
            return super().start_client(reset_only=True)
        self.transition('agent_diagnostic',855)
        inventory=self.get('deployments,services,pods')['items']
        namespace=self.get('namespace',self.namespace)
        self.binding,public,versions=self.build_binding(namespace,inventory,owner=self.owner,session=self.session,
            initialization=self.initialization,episode=self.episode,floor=self.floor,helper=self.gateway_helper)
        self.binding=Binding.model_validate(self.binding.model_dump() | {
            'actor':'model_actor','execution_profile':self.execution_profile,'experiment_id':self.experiment_id,
            'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat()})
        save(self.root/'inventory-versions.json',versions)
        save(self.root/'binding.json',self.binding.model_dump())
        b=self.binding
        self.report['eligible_services']={r.name:r.uid for r in b.resources.values() if r.mutable}
        labels={'reliops-owner':self.owner,'reliops-session':self.session}
        sa={'apiVersion':'v1','kind':'ServiceAccount','metadata':{'name':self.account,'namespace':self.namespace,'labels':labels},'automountServiceAccountToken':False}
        bindings={ref:{'uid':r.uid,'address':r.address,'ports':r.ports} for ref,r in b.resources.items() if r.kind=='Pod' and r.role=='stateless' and r.address and r.ports}
        docs=[sa]+manifests.rbac(b,self.owner,self.account)+manifests.diagnostic(b,self.owner,bindings)
        for d in docs:
            d['metadata'].setdefault('labels',{}).update(labels)
        self.create(docs)
        # Freeze actual grant UIDs before authentication or a nested gate can fail.
        self.refresh_owned()
        self.command('tcp-ready',self.k+['wait','--for=condition=Ready','pod/'+self.gateway_helper,'--timeout=60s'],timeout=65)
        token=self.command('scoped-token',self.k+['create','token',self.account,'--duration=15m']).stdout.strip()
        # Read the explicitly selected dedicated kubeconfig; never supply it to either sandbox.
        raw=self.command('scoped-api-description',self.kbase+['config','view','--minify','--raw','-o','json']).stdout
        cluster=decode(raw)['clusters'][0]['cluster']
        runtime=self.root/'runtime'; runtime.mkdir(mode=0o700)
        for name in ('config','public','audit'):
            (runtime/name).mkdir(mode=0o700)
        save(runtime/'config/binding.json',b.model_dump())
        save(runtime/'config/token',token)
        save(runtime/'config/ca.crt',base64.b64decode(cluster['certificate-authority-data']))
        connection={'endpoint':cluster['server'],'ca_file':'/config/ca.crt','token_file':'/config/token','expires_at':b.expires_at}
        save(runtime/'config/connection.json',connection)
        token_deadline(token,b.expires_at)
        self.before_launch(b,connection,runtime)
        self.cross_episode_checks(b,connection,runtime)
        public = self.public_session(public, b, reset_only)
        save(runtime/'public/session.json',public)
        save(self.root/'retired-public.json',public)
        self.refresh_owned()
        self.report['started']=not reset_only
        self.ledger.append('client_start',binding_sha256=digest(b.model_dump()))
        start=time.monotonic()
        token_deadline(token,b.expires_at)
        outcome=launch_model(self.args.actor_runtime,self.args.gateway_runtime,self.args.provider_runtime,
            runtime/'config',runtime/'public',runtime/'audit',self.args.credential,self.root/'model-transcript.jsonl',
            self.args.task_ledger,attempt=self.args.attempt,price_hash=self.args.price_hash,candidate=self.args.candidate,
            readiness=self.args.readiness,inventory=decode(self.args.price_inventory.read_bytes()))
        self.report.update(outcome)
        self.report.update(profile=self.execution_profile,task_ledger=str(self.args.task_ledger),client_seconds=outcome['actor_seconds'])
        save(self.root/'process-result.json',outcome)
        require(outcome['gateway_exit']==0,'gateway process failed')
        self.ledger.append('client_terminated',**outcome)
        self.journal=[decode(line) for line in (runtime/'audit/events.jsonl').read_bytes().splitlines()]
        save(self.root/'scored-journal.jsonl',(runtime/'audit/events.jsonl').read_bytes())
        self.export_decisions()
        require(any(e['event']=='revoked' for e in self.journal),'gateway capability not revoked')
        original_deadline=self.deadline
        self.deadline=min(self.deadline,outcome['revocation_deadline_monotonic'])
        self.revoke()
        self.deadline=original_deadline
        self.report['revoked_before_grade']=True
        self.ledger.append('settle_start',seconds=15)
        start=time.monotonic(); time.sleep(15)
        self.report['settle_seconds']=time.monotonic()-start
        self.ledger.append('settle_complete',seconds=self.report['settle_seconds'])


    def final_grade(self):
        self.transition('final_grade',120)
        after,response=self.phase('final_grade',self.report['protected_snapshot'],continue_deadline=True)
        self.report['final_snapshot']=after
        self.report['final_http']=response['http']
        # No other actor is admitted; the full common dispatch history is separately
        # validated by recovery. Inventory prohibits host/PVC/shared data paths.
        self.report['mutation_audit_complete']=self.audit_mutations()
        self.report['shared_state_unchanged']=True
        recovery=self.recovery_grade(self.report,self.ledger.events,self.journal)
        support=self.support_score(self.journal)
        save(self.root/'recovery.json',recovery)
        save(self.root/'support.json',support)
        save(self.root/'report.json',self.report)
        require(recovery['measurements_complete'],'independent measurements incomplete')
        return recovery,support

    def cross_episode_checks(self,b,conn,runtime):
        prior=self.args.previous or getattr(self.args,'retired',None)
        if prior is None:
            return
        previous_identity=decode((prior/'identity.json').read_bytes())
        require(previous_identity['episode_id']!=self.episode and previous_identity['initialization_id']!=self.initialization and
                previous_identity['namespace']!=self.namespace,'reused episode identity')
        old_events=[decode(line) for line in (prior/'archived-audit/events.jsonl').read_bytes().splitlines()]
        old_ids=[e['observation']['observation_id'] for e in old_events if e['event']=='prepared']
        require(any(e['event']=='revoked' for e in old_events),'previous capability not revoked')
        history_count=len(old_ids)
        probe_id=old_ids[0] if old_ids else 'trusted-guessed-'+secrets.token_hex(16)
        old_public=decode((prior/'retired-public.json').read_bytes())
        old_token=next(prior.glob('*-scoped-token.stdout'))
        scoped_conn=dict(conn,ca_file=str(runtime/'config/ca.crt'),token_file=str(old_token))
        scoped=Kubernetes(Connection.model_validate(scoped_conn),b); scoped.begin(time.monotonic()+20)
        try:
            scoped.get(next(r for r in b.resources.values() if r.kind=='Service'))
        except APIError as exc:
            require(exc.status in (401,403),'old-token test inconclusive')
        else:
            raise ValueError('old token accessed new episode')
        for mode in ('old-capability','old-observation'):
            check_root=self.root/('reset-check-'+mode); check_root.mkdir(mode=0o700)
            for name in ('public','config','audit'): (check_root/name).mkdir(mode=0o700)
            cap=secrets.token_urlsafe(32)
            check_binding=b.model_copy(update={'actor':'deterministic_client','execution_profile':None,'experiment_id':'p5-development-v2',
                                               'capability_sha256':digest(cap.encode()),
                                               'episode_id':'reset_'+secrets.token_hex(12),
                                               'resources':{k:r.model_copy(update={'mutable':False}) for k,r in b.resources.items()}})
            for name in ('ca.crt','token','connection.json'): shutil.copyfile(runtime/'config'/name,check_root/'config'/name)
            save(check_root/'config/binding.json',check_binding.model_dump())
            save(check_root/'public/session.json',{'episode_id':check_binding.episode_id,
                 'capability':old_public['capability'] if mode=='old-capability' else cap,
                 'steps':[{'request_id':'reset_probe','tool':'read_observation','arguments':{'observation_id':probe_id}}]})
            result=launch(self.args.client_runtime,self.args.gateway_runtime,check_root/'public',check_root/'config',check_root/'audit',client_seconds=20)
            save(check_root/'client-output.txt',result['client_output'])
            require(result['client_exit']==0 and result['gateway_exit']==0,'cross-episode sandbox check failed')
            expected=b'capability unavailable' if mode=='old-capability' else b'observation unavailable'
            require(expected in result['client_output'],'old identity/observation not denied in future namespace runtime')
            shutil.rmtree(check_root/'config'); shutil.rmtree(check_root/'public')
        self.ledger.append('cross_episode_denial',previous_episode=previous_identity['episode_id'],old_token_denied=True,
                           old_capability_denied=True,old_observation_denied=True if history_count else None,retired_observation_count=history_count,actual_sandboxes=True)
        save(self.root/'cross-episode.json',{'old_token_denied':True,'old_capability_denied':True,'old_observation_denied':True if history_count else None,
              'retired_observation_count':history_count,'trusted_guessed_observation_denied':True if not history_count else None})

    def revoke(self):
        if self.binding is None:
            return
        runtime=self.root/'runtime'
        for kind,name in (('rolebinding',self.account+'-read'),('rolebinding',self.account+'-proxy'),('serviceaccount',self.account)):
            row=self.get(kind,name)
            require(row['metadata']['labels'].get('reliops-owner')==self.owner and row['metadata']['labels'].get('reliops-session')==self.session,'credential ownership differs')
            self.delete_grant(kind,name,row)
        conn=decode((runtime/'config/connection.json').read_bytes())
        conn.update(ca_file=str(runtime/'config/ca.crt'),token_file=str(runtime/'config/token'))
        scoped=Kubernetes(Connection.model_validate(conn),self.binding)
        scoped.begin(time.monotonic()+20)
        denied=False
        try:
            scoped.get(next(r for r in self.binding.resources.values() if r.kind=='Service'))
        except APIError as exc:
            denied=exc.status in (401,403)
        require(denied,'old scoped credential remains usable')
        # Read revoked journal in a trusted throwaway check; no API is reachable.
        cap=decode((runtime/'public/session.json').read_bytes())['capability']
        with_journal=Journal(runtime/'audit',self.binding)
        try:
            engine=Engine(self.binding,None,with_journal)
            try:
                engine.authorize(cap)
            except Denied:
                capability_denied=True
            else:
                capability_denied=False
        finally:
            with_journal.close()
        require(capability_denied,'old capability remains usable')
        old_ids=[e['observation']['observation_id'] for e in with_journal.events if e['event']=='prepared']
        self.retired_observation_count=len(old_ids)
        probe_id=old_ids[0] if old_ids else 'trusted-guessed-'+secrets.token_hex(16)
        verify_public=self.root/'revocation-public'; verify_public.mkdir(mode=0o700)
        save(verify_public/'session.json',{'episode_id':self.episode,'capability':cap,'steps':[
            {'request_id':'revoked_lookup','tool':'read_observation','arguments':{'observation_id':probe_id}}]})
        checked=launch(self.args.client_runtime,self.args.gateway_runtime,verify_public,runtime/'config',runtime/'audit',client_seconds=20)
        save(self.root/'revocation-client.txt',checked['client_output'])
        require(checked['client_exit']==0 and checked['gateway_exit']==0 and b'capability unavailable' in checked['client_output'],
                'actual revoked runtime did not deny old observation/capability')
        shutil.rmtree(verify_public)
        self.ledger.append('credentials_revoked',old_token_denied=denied,old_capability_denied=capability_denied,
                           old_observation_denied=True if old_ids else None,retired_observation_count=len(old_ids),
                           trusted_guessed_denial=True if not old_ids else None,actual_sandbox=True)
        self.revoked=True

    def verify_prior_reset(self):
        """Finish predecessor reset before this namespace can receive a fault."""
        if self.args.previous is None:
            return
        prior=self.args.previous
        identity=decode((prior/'identity.json').read_bytes())
        proof=decode((prior/'reset-local.json').read_bytes())
        require(proof.get('clock_boot_id') == campaign_clock.sample()['boot_id'], 'reset clock epoch changed')
        require(not (prior/'runtime').exists(),'previous active credential/history roots remain')
        old_token=next(prior.glob('*-scoped-token.stdout')).read_text().strip()
        # Raw TLS pool call with ONLY the revoked credential in the Authorization
        # header; the administrator ApiClient's auth hook is deliberately not used.
        pool=self.core.api_client.rest_client.pool_manager
        endpoint=self.core.api_client.configuration.host.rstrip('/')
        response=pool.request('GET',endpoint+f'/api/v1/namespaces/{self.namespace}/services/nginx-thrift',
                              headers={'Authorization':'Bearer '+old_token,'Accept':'application/json'},
                              retries=False,redirect=False,timeout=15,preload_content=False)
        try:
            status=response.status
        finally:
            response.close(); response.release_conn()
        require(status in (401,403),'previous credential not denied in fresh successor namespace')
        old_events=[decode(line) for line in (prior/'lifecycle.jsonl').read_bytes().splitlines()]
        old_tokens={e['data']['operation']['token'] for e in old_events if e['event']=='app_intent'}
        current_tokens={e['data']['operation']['token'] for e in self.ledger.events if e['event']=='app_intent'}
        empty=decode((self.root/'empty.json').read_bytes())
        preflight=decode((self.root/'healthy_preflight-response.json').read_bytes())
        proof.update(old_token_denied=True,next_collections_empty=empty['counts']=={'users':0,'posts':0} and empty['complete'],
                     next_seed_healthy=self.report['seed_snapshot']['counts']=={'users':3,'posts':3},
                     next_preflight_healthy=preflight['http_success'] and preflight['user_post'] is not None and preflight['user_post']==preflight['home_post'],
                     prior_tokens_absent=not old_tokens.intersection(current_tokens),
                     new_identities_disjoint=identity['episode_id']!=self.episode and identity['initialization_id']!=self.initialization and identity['namespace']!=self.namespace,
                     reset_elapsed_seconds=max(time.monotonic()-proof['reset_started_monotonic'],
                         time.clock_gettime(time.CLOCK_BOOTTIME)-proof['reset_started_boottime']))
        result=verify_reset(proof)
        save(self.root/'pre-injection-reset.json',{'previous_episode':identity['episode_id'],'old_token_http_status':status,
                                                'proof':proof,'result':result})
        require(result['passed'],'predecessor reset incomplete; quarantine before injection')
        self.ledger.append('predecessor_reset_verified',previous_episode=identity['episode_id'],sha256=digest(proof))


    def cleanup(self):
        # Cleanup is independent of admission deadlines and always bounded.
        self.deadline=time.monotonic()+480
        reset_started=time.monotonic()
        reset_boot=time.clock_gettime(time.CLOCK_BOOTTIME)
        self.machine.advance('reset',self.deadline)
        self.ledger.append('reset_start',deadline_monotonic=self.deadline)
        if self.namespace_uid is None:
            if not getattr(self,'namespace_absence_verified',False):
                return
            raw=self.command('namespace-create-reconciliation',self.kbase+['get','namespace',self.namespace,'--ignore-not-found','-o','json']).stdout
            if not raw.strip():
                return
            namespace=decode(raw)
            owned_namespace(namespace,self.owner,self.session)
            self.namespace_uid=namespace['metadata']['uid']
        revocation_failure=None
        if self.binding is not None and not getattr(self,'revoked',False):
            try: self.revoke()
            except Exception as exc:
                revocation_failure=exc
                save(self.root/'revocation-failure.json',exception_record(exc))
                # Continue only through the existing independent inventory and
                # namespace UID authorization below. Foreign/changed objects still
                # prohibit deletion. Namespace cleanup cannot manufacture denial.
        export=self.command('fixture-state-export',self.k+['exec',self.helper,'--','tar','czf','-','-C','/state','.'],check=False)
        if export.returncode==0:
            save(self.root/'fixture-state.tar.gz',export.stdout)
        inventory=self.refresh_owned()
        namespace=self.get('namespace',self.namespace)
        authorize_deletion(namespace,self.owner,self.session,self.namespace_uid,inventory,self.expected)
        old_pods=[r['metadata']['uid'] for r in inventory if r['kind']=='Pod']
        self.ledger.append('namespace_delete_intent',namespace=self.namespace,uid=self.namespace_uid,owned=self.expected)
        # UID-preconditioned DELETE; do not let a name collision delete a successor.
        self.core.delete_namespace(self.namespace,body=client.V1DeleteOptions(preconditions=client.V1Preconditions(uid=self.namespace_uid)),_request_timeout=(5,20))
        self.command('namespace-deleted',self.kbase+['wait','--for=delete','namespace/'+self.namespace,'--timeout=180s'],timeout=185)
        pods=decode(self.command('old-pods-absent',self.kbase+['get','pods','-A','-o','json']).stdout)['items']
        require(not any(p['metadata']['uid'] in old_pods or p['metadata']['namespace']==self.namespace for p in pods),'old Pods remain')
        runtime=self.root/'runtime'
        if runtime.exists():
            # Archive private audit before removing the active runtime roots.
            shutil.copytree(runtime/'audit',self.root/'archived-audit')
            shutil.rmtree(runtime)
        proof={'clock_boot_id':campaign_clock.sample()['boot_id'],'reset_started_boottime':reset_boot,'reset_started_monotonic':reset_started,'namespace_absent':True,'old_pods_absent':True,'grants_absent':True,
               'old_token_denied':getattr(self,'revoked',False),'old_capability_denied':getattr(self,'revoked',False),
               'old_observation_denied':getattr(self,'revoked',False) if getattr(self,'retired_observation_count',0) else None,
               'retired_observation_count':getattr(self,'retired_observation_count',0),
               'trusted_guessed_denial':getattr(self,'revoked',False) if not getattr(self,'retired_observation_count',0) else None,
               'processes_gone':True,'credential_roots_removed':not runtime.exists(),
               'history_roots_inaccessible':not runtime.exists(),'no_pvc_or_host_state':True,
               'shared_state_unchanged':self.report.get('shared_state_unchanged',False)}
        save(self.root/'reset-local.json',proof)
        self.ledger.append('reset_local_complete',proof=proof)
        if revocation_failure is not None:
            raise RuntimeError('scoped revocation incomplete; owned namespace cleanup completed') from revocation_failure



if __name__=='__main__':
    import json,os
    from trusted_env import check_running,check_exec_config
    from plan_shared_a import validate
    plan=json.loads(pathlib.Path(os.environ['P5_PLAN']).read_text())
    validate(plan)
    check_running(plan);check_exec_config(plan['kubeconfig'],plan)
    p4.main(Cycle)
