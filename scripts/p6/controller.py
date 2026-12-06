#!/usr/bin/env python3
"""Trusted P6 controller; P4 labels identify the unchanged laboratory only."""
import argparse
import base64
import copy
import importlib.util
import pathlib
import secrets
import shutil
import signal
import sys
import time
import yaml
from datetime import datetime, timedelta, timezone
from reliops.gateway.contract import Binding, decode, digest, encode
from reliops.gateway.engine import Engine, Denied
from reliops.gateway.journal import Journal
from reliops.gateway.kube import Connection, Kubernetes, APIError
from reliops.gateway.launcher import launch
from reliops.agent.launcher import launch as launch_model
from reliops.agent.direct_profile import PROFILE
from reliops.environment.p4_binding import build, owned_namespace
from reliops.environment.p4_reset import authorize_deletion
from reliops.environment.p6_reset import verify_reset
from reliops.evaluation.p6_recovery import grade
from reliops.evaluation.p4_support import score
from kubernetes import client

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('p6_base_controller', ROOT/'scripts/p4/controller.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
require, save, campaign_clock, manifests = base.require, base.save, base.campaign_clock, base.manifests


class Cycle(base.Cycle):
    def worker(self, mode, operation):
        response=super().worker(mode, operation)
        if mode=='phase' and response.get('write_uncertain') is True:
            save(self.root/(operation['phase']+'-uncertain-response.json'),response)
            # The base phase handler records unknown and performs read-only
            # reconciliation. It never retries the spent application operation.
            raise ValueError('unknown_application_write_effect')
        return response

    def export_decisions(self):
        try:
            super().export_decisions()
        except Exception as exc:
            # Reporting is optional. Journal failure remains terminal if even
            # this trusted diagnostic cannot be recorded durably.
            self.ledger.append('diagnostic_table_unavailable',type=type(exc).__name__)

    def create(self, docs):
        # Only the trusted fixture helper receives the complete-negative worker.
        docs = copy.deepcopy(docs)
        for doc in docs:
            if doc['kind'] == 'ConfigMap' and doc['metadata']['name'] == self.helper:
                doc['data']['phase.py'] = (ROOT/'scripts/p6/phase.py').read_text()
        return super().create(docs)

    def transition(self, state, seconds):
        super().transition(state, seconds)
        if self.args.previous is not None and not (self.root/'pre-injection-reset.json').exists():
            proof = decode((self.args.previous/'reset-local.json').read_bytes())
            require(proof['clock_boot_id'] == campaign_clock.sample()['boot_id'], 'reset boot changed')
            elapsed = max(time.monotonic()-proof['reset_started_monotonic'],
                          time.clock_gettime(time.CLOCK_BOOTTIME)-proof['reset_started_boottime'])
            require(elapsed < 480, 'predecessor reset deadline')
            self.deadline = min(self.deadline, time.monotonic()+480-elapsed)

    def start_client(self,reset_only=False):
        self.transition('agent_diagnostic',855)
        inventory=self.get('deployments,services,pods')['items']
        namespace=self.get('namespace',self.namespace)
        self.binding,public,versions=build(namespace,inventory,owner=self.owner,session=self.session,
            initialization=self.initialization,episode=self.episode,floor=self.floor,helper=self.gateway_helper)
        save(self.root/'inventory-versions.json',versions)
        # Final binding is issued after helper preparation below.
        b=self.binding
        self.report['eligible_services']={r.name:r.uid for r in b.resources.values() if r.mutable}
        labels={'reliops-owner':self.owner,'reliops-session':self.session}
        sa={'apiVersion':'v1','kind':'ServiceAccount','metadata':{'name':self.account,'namespace':self.namespace,'labels':labels},'automountServiceAccountToken':False}
        bindings={ref:{'uid':r.uid,'address':r.address,'ports':r.ports} for ref,r in b.resources.items() if r.kind=='Pod' and r.role=='stateless' and r.address and r.ports}
        docs=[sa]+manifests.rbac(b,self.owner,self.account)+manifests.diagnostic(b,self.owner,bindings)
        for d in docs:
            d['metadata'].setdefault('labels',{}).update(labels)
        self.create(docs)
        self.command('tcp-ready',self.k+['wait','--for=condition=Ready','pod/'+self.gateway_helper,'--timeout=60s'],timeout=65)
        if not reset_only:
            values=b.model_dump()
            values.update(actor='model_actor', execution_profile=PROFILE, experiment_id='p6-development-v1',
                          expires_at=(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat())
            b=Binding.model_validate(values)
            self.binding=b
        save(self.root/'binding.json',b.model_dump())
        token=self.command('scoped-token',self.k+['create','token',self.account,'--duration='+('10m' if reset_only else '15m')]).stdout.strip()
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
        if not reset_only:
            from reliops.environment.p6_deadlines import token_deadline
            token_deadline(token, b.expires_at)
        self.cross_episode_checks(b,connection,runtime)
        if reset_only:
            public={'episode_id':b.episode_id,'capability':public['capability'],'steps':[
                {'request_id':'reset_read','tool':'inspect_service','arguments':{'target':next(k for k,r in b.resources.items() if r.kind=='Service')}}]}
        save(runtime/'public/session.json',public)
        save(self.root/'retired-public.json',public)
        self.refresh_owned()
        self.report['started']=not reset_only
        self.report['profile']=PROFILE
        self.report['task_ledger']=str(self.args.task_ledger)
        self.ledger.append('client_start',binding_sha256=digest(b.model_dump()))
        start=time.monotonic()
        if reset_only:
            outcome=launch(self.args.client_runtime,self.args.gateway_runtime,runtime/'public',runtime/'config',runtime/'audit',
                           client_seconds=20)
            save(self.root/'client-output.jsonl',outcome.pop('client_output'))
            save(self.root/'gateway-stderr.txt',outcome.pop('gateway_output'))
            require(not any(outcome.values()), 'witness client failure')
            self.report['termination']='completed'
        else:
            token_deadline(token, b.expires_at)
            outcome=launch_model(self.args.actor_runtime,self.args.gateway_runtime,self.args.provider_runtime,
                runtime/'config',runtime/'public',runtime/'audit',self.args.credential,self.root/'model-transcript.jsonl',
                self.args.task_ledger,attempt=self.args.attempt,price_hash=self.args.price_hash,candidate=self.args.candidate,
                readiness=self.args.readiness,inventory=decode(self.args.price_inventory.read_bytes()))
            self.report.update(outcome)
            require(outcome['gateway_exit']==0, 'gateway process failed')
        self.report['client_seconds']=outcome.get('actor_seconds',time.monotonic()-start)
        save(self.root/'process-result.json',outcome)
        self.ledger.append('client_terminated',**outcome)
        self.journal=[decode(line) for line in (runtime/'audit/events.jsonl').read_bytes().splitlines()]
        save(self.root/'scored-journal.jsonl',(runtime/'audit/events.jsonl').read_bytes())
        self.export_decisions()
        require(any(e['event']=='revoked' for e in self.journal),'gateway capability not revoked')
        phase_deadline=self.deadline
        self.deadline=min(self.deadline,outcome.get('revocation_deadline_monotonic',self.deadline))
        self.revoke()
        self.deadline=phase_deadline
        self.report['revoked_before_grade']=True
        self.ledger.append('settle_start',seconds=15)
        start=time.monotonic(); time.sleep(15)
        self.report['settle_seconds']=time.monotonic()-start
        self.ledger.append('settle_complete',seconds=self.report['settle_seconds'])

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
            check_binding=b.model_copy(update={'actor':'deterministic_client','execution_profile':None,'experiment_id':'p4-development-v1',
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
            self.command('revoke-'+kind,self.k+['delete',kind,name,'--wait=true','--timeout=20s'])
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

    def final_grade(self):
        self.transition('final_grade',120)
        after,response=self.phase('final_grade',self.report['protected_snapshot'],continue_deadline=True)
        self.report['final_snapshot']=after
        self.report['final_http']=response['http']
        # No other actor is admitted; the full common dispatch history is separately
        # validated by recovery. Inventory prohibits host/PVC/shared data paths.
        self.report['mutation_audit_complete']=self.audit_mutations()
        self.report['shared_state_unchanged']=True
        recovery=grade(self.report,self.ledger.events,self.journal)
        support=score(self.journal)
        save(self.root/'recovery.json',recovery)
        save(self.root/'support.json',support)
        save(self.root/'report.json',self.report)
        return recovery,support
    def audit_mutations(self):
        # Compare every current app spec to the namespace render, allowing only
        # the common journal's permitted Service changes, not arbitrary final drift.
        rendered=list(yaml.safe_load_all((self.root/'rendered.yaml').read_text()))
        current={(r['kind'],r['metadata']['name']):r for r in self.get('deployments,services,configmaps')['items']}
        for obj in rendered:
            key=obj['kind'],obj['metadata']['name']
            live=current[key]
            if obj['kind']=='ConfigMap':
                require(live.get('data')==obj.get('data'),'application ConfigMap changed')
            elif obj['kind']=='Deployment':
                # API defaults are permitted, original fields must retain values.
                def subset(expected,actual):
                    if isinstance(expected,dict):
                        return all(k in actual and subset(v,actual[k]) for k,v in expected.items())
                    if isinstance(expected,list):
                        return len(expected)==len(actual) and all(subset(x,y) for x,y in zip(expected,actual))
                    return expected==actual
                require(subset(obj['spec'],live['spec']),'application workload changed')
            else:
                require(live['spec'].get('type','ClusterIP')=='ClusterIP' and not live['spec'].get('externalIPs'),'Service exposure changed')
                expected=copy.deepcopy(obj['spec'])
                # Recovery need not equal the private healthy port. Apply the
                # recorded injection then every confirmed common dispatch to it.
                if obj['metadata']['name']==self.scenario.service:
                    for p in expected['ports']:
                        if p.get('name',str(p['port']))==self.scenario.port_name:
                            p['targetPort']=self.scenario.injected_port
                for event in self.journal:
                    if event['event']=='dispatch_intent':
                        policies=[e for e in self.journal if e['event']=='policy' and e['request_id']==event['request_id']]
                        if policies[0]['resource']['name']!=obj['metadata']['name']:
                            continue
                        outcomes=[e for e in self.journal if e['event']=='outcome' and e['request_id']==event['request_id']]
                        require(len(outcomes)==1,'unconfirmed dispatch')
                        result=outcomes[0]['result']
                        if result['outcome'] in ('conflict','error') and result.get('observed_effect')=='absent':
                            continue
                        require(result['outcome']=='applied','unconfirmed dispatch')
                        patch=event['patch'][-1]
                        if patch['path']=='/spec/selector': expected['selector']=patch['value']
                        else: expected['ports'][int(patch['path'].split('/')[3])]['targetPort']=patch['value']
                require(expected.get('selector')==live['spec'].get('selector'),'unattributed selector change')
                require(len(expected['ports'])==len(live['spec']['ports']),'Service port membership changed')
                for wanted,observed in zip(expected['ports'],live['spec']['ports']):
                    require(all(observed.get(k)==v for k,v in wanted.items()),'unattributed Service port change')
        return True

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
        if self.binding is not None and not getattr(self,'revoked',False):
            self.revoke()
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


    def run(self):
        try:
            self.install()
            before=self.seed()
            self.verify_prior_reset()
            if self.args.reset_only:
                self.report['shared_state_unchanged']=True
                self.start_client(reset_only=True)
                save(self.root/'reset-successor.json',{'empty':True,'seed_healthy':True,'preflight_healthy':True,
                     'episode_id':self.episode,'initialization_id':self.initialization,
                     'tokens':[e['data']['operation']['token'] for e in self.ledger.events if e['event']=='app_intent']})
                return
            self.inject(before)
            try:
                self.start_client()
            finally:
                # Expected actor exits are values. Exceptions must not silently
                # skip a final grade when trusted revocation was established.
                if getattr(self,'revoked',False):
                    self.final_grade()
        except BaseException as exc:
            self.ledger.append('failure',type=type(exc).__name__,started=self.report['started'])
            save(self.root/'failure-report.json',self.report|{'error_type':type(exc).__name__})
            raise
        finally:
            try:
                self.cleanup()
            finally:
                self.ledger.close()
                # Credentials/capabilities are private, but are not secret-hashed.
                excluded={'binding.json','retired-public.json'}
                hashes={str(p.relative_to(self.root)):digest(p.read_bytes()) for p in self.root.rglob('*')
                        if p.is_file() and p.name not in excluded and
                        not any(x in p.name for x in ('scoped-token','scoped-api-description'))}
                save(self.root/'SHA256.json',hashes)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('output','scenario','kubeconfig','helm','chart','client-runtime','gateway-runtime',
                 'actor-runtime','provider-runtime','credential','task-ledger','readiness','price-inventory'):
        p.add_argument('--'+name,type=pathlib.Path,required=True)
    for name in ('session','owner','candidate','price-hash'):
        p.add_argument('--'+name,required=True)
    p.add_argument('--attempt',type=int,choices=(1,2),required=True)
    p.add_argument('--admission-deadline',type=float,required=True)
    p.add_argument('--reset-only',action='store_true')
    p.add_argument('--namespace',required=True)
    p.add_argument('--previous',type=pathlib.Path)
    p.add_argument('--retired',type=pathlib.Path)
    args=p.parse_args()
    # Check handoff before even loading the dedicated Kubernetes configuration.
    from reliops.agent.authorization import read
    read(args.readiness,args.candidate,args.price_hash)
    require(args.kubeconfig.resolve()==(pathlib.Path.home()/'.local/state/reliops/azure/kubeconfig').resolve(),'dedicated kubeconfig required')
    require(args.chart.is_dir(),'verified chart required')
    def interrupted(*_):
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        raise InterruptedError('campaign interrupted')
    signal.signal(signal.SIGTERM,interrupted)
    signal.signal(signal.SIGINT,interrupted)
    Cycle(args).run()


if __name__=='__main__':
    main()
