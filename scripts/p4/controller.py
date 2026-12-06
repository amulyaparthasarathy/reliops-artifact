#!/usr/bin/env python3
"""Trusted single-cycle controller. Cloud power/ownership/cost gates are external.

All evidence is private. This is never mounted into a restricted runtime.
A cycle is not admitted until its successor proves fresh initialization/reset.
"""
import argparse
import base64
import copy
import importlib.util
import json
import os
import pathlib
import re
import secrets
import signal
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
import yaml
from kubernetes import client, config
from reliops.gateway.contract import decode, digest, encode, Binding
from reliops.gateway.engine import Engine, Denied
from reliops.gateway.journal import Journal
from reliops.gateway.kube import Connection, Kubernetes, APIError
from reliops.gateway.failure import exception_record
from reliops.gateway.launcher import launch
from reliops.environment.p4_protocol import Scenario, DevelopmentConfig, Operation, PHASE_SECONDS
from reliops.environment.p4_ledger import Ledger
from reliops.environment.p4_state import StateMachine
from reliops.environment.p4_binding import build, owned_namespace
from reliops.environment.p4_reset import authorize_deletion, verify_reset
from reliops.evaluation.p4_recovery import grade, records, api_post
from reliops.evaluation.p4_support import score

ROOT = pathlib.Path(__file__).resolve().parents[2]
CONTEXT = 'withheld-cluster-name.invalid'
RESOURCE_LIST = 'deployments,replicasets,pods,services,endpoints,endpointslices,configmaps,secrets,serviceaccounts,roles,rolebindings,networkpolicies,persistentvolumeclaims'


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# Only these current committed/staged trusted helpers, never historical imports.
sys.path.insert(0, str(ROOT/'infra/socialnetwork'))
import fixture
import protected_records
sys.path.pop(0)
render = module('p4_render', ROOT/'scripts/p4/render.py')
decisions = module('p4_decisions', ROOT/'scripts/p4/decisions.py')
campaign_clock = module('p4_elapsed', ROOT/'scripts/p4/elapsed.py')
manifests = module('p3_manifests', ROOT/'scripts/p3/manifests.py')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save(path, value):
    with pathlib.Path(path).open('xb') as stream:
        stream.write(encode(value) if not isinstance(value, bytes) else value)
        stream.flush()
        os.fsync(stream.fileno())


class Cycle:
    scenario_model = Scenario
    config_model = DevelopmentConfig
    config_path = 'configs/p4/development-v1.json'
    build_binding = staticmethod(build)
    def recovery_grade(self, *args):
        return grade(*args)

    def support_score(self, *args):
        return score(*args)

    def __init__(self, args):
        self.args = args
        self.root = args.output
        self.root.mkdir(mode=0o700)
        self.session = args.session
        self.owner = args.owner
        self.namespace = getattr(args, 'namespace', None) or 'reliops-p4-'+secrets.token_hex(10)
        require(re.fullmatch(r'reliops-p4-[0-9a-f]{20}', self.namespace), 'opaque P4 namespace required')
        self.episode = 'episode_'+secrets.token_hex(12)
        self.initialization = 'init_'+secrets.token_hex(12)
        self.floor = datetime.now(timezone.utc).isoformat()
        self.ledger = Ledger(self.root/'lifecycle.jsonl', self.episode, self.initialization)
        self.machine = StateMachine(self.ledger, args.reset_only)
        self.deadline = time.monotonic()+720
        self.step = 0
        self.namespace_uid = None
        self.binding = None
        self.expected = {}
        self.helper = 'p4-fixture'
        self.account = 'p4-gateway'
        self.gateway_helper = 'p4-tcp'
        self.report = {'episode_id': self.episode, 'initialization_id': self.initialization, 'namespace':self.namespace,
                       'setup_valid': False, 'started': False}
        self.scenario = self.scenario_model.model_validate(decode(args.scenario.read_bytes()))
        self.config_model.model_validate(decode((ROOT/self.config_path).read_bytes()))
        save(self.root/'identity.json', {'namespace': self.namespace, 'session': self.session,
             'owner': self.owner, 'episode_id': self.episode, 'initialization_id': self.initialization,
             'candidate': args.candidate, 'time_floor': self.floor})
        self.kbase = ['kubectl', '--kubeconfig', str(args.kubeconfig), '--context', CONTEXT, '--request-timeout=20s']
        self.k = self.kbase+['-n', self.namespace]
        self.h = [str(args.helm), '--kubeconfig', str(args.kubeconfig), '--kube-context', CONTEXT, '-n', self.namespace]
        cfg = client.Configuration()
        config.load_kube_config(config_file=str(args.kubeconfig), context=CONTEXT, client_configuration=cfg)
        cfg.retries = 0
        self.core = client.CoreV1Api(client.ApiClient(cfg))

    def transition(self, state, seconds):
        require(campaign_clock.now() < self.args.admission_deadline, 'campaign admission window closed')
        self.deadline = min(time.monotonic()+seconds, time.monotonic()+self.args.admission_deadline-campaign_clock.now())
        self.machine.advance(state,self.deadline)

    def command(self, label, command, *, input=None, timeout=30, check=True):
        remaining = min(timeout, self.deadline-time.monotonic())
        require(remaining > 0, 'phase deadline')
        self.step += 1
        prefix = self.root/(f'{self.step:03d}-'+label)
        save(str(prefix)+'.command.json', command)
        save(str(prefix)+'.start.json', {'utc': datetime.now(timezone.utc).isoformat(), 'timeout': remaining})
        try:
            result = subprocess.run(command, input=input, capture_output=True, timeout=remaining, env=os.environ.copy())
            save(str(prefix)+'.stdout', result.stdout)
            save(str(prefix)+'.stderr', result.stderr)
            save(str(prefix)+'.result.json', {'returncode': result.returncode, 'utc': datetime.now(timezone.utc).isoformat()})
        except subprocess.TimeoutExpired as exc:
            save(str(prefix)+'.stdout', exc.stdout or b'')
            save(str(prefix)+'.stderr', exc.stderr or b'')
            save(str(prefix)+'.result.json', {'timeout': True})
            raise
        if check and result.returncode:
            raise RuntimeError('command failed: '+label+'; private logs retained')
        return result

    def get(self, resource, name=None):
        args = self.k+['get', resource]+([name] if name else [])+['-o', 'json']
        return decode(self.command('get-'+resource.replace(',','-'), args).stdout)

    def create(self, docs):
        self.ledger.append('create_intent', objects=[{'kind': d['kind'], 'metadata': d['metadata']} for d in docs])
        self.command('create', self.k+['create', '-f', '-'], input=yaml.safe_dump_all(docs).encode())

    def snapshot(self, label):
        snap = {'episode_id': self.episode, 'initialization_id': self.initialization,
                'namespace': self.namespace, 'complete': True, 'counts': {},
                'targets':{'users':['deployment/user-mongodb','user','user'],
                           'posts':['deployment/post-storage-mongodb','post','post']}}
        for kind, deployment, db, collection in (('users','user-mongodb','user','user'), ('posts','post-storage-mongodb','post','post')):
            query = f'var c=db.getSiblingDB("{db}").{collection}; print("P4COUNT:"+c.count()); c.find({{}}).sort({{_id:1}}).limit(6).forEach(printjsononeline); print("P4COUNT:"+c.count());'
            raw = self.command(label+'-'+kind, self.k+['exec', 'deployment/'+deployment, '--', 'mongo', '--quiet', '--eval', query], timeout=25).stdout.decode()
            lines = raw.strip().splitlines()
            require(len(lines) >= 2 and lines[0].startswith('P4COUNT:') and lines[-1] == lines[0], 'incomplete Mongo count/capture')
            count = int(lines[0].split(':')[1])
            rows = protected_records.parse_records('\n'.join(lines[1:-1])) if count else []
            require(len(rows) == count and count < 6, 'extra/incomplete unfiltered collection')
            snap[kind], snap['counts'][kind] = rows, count
        save(self.root/(label+'.json'), snap)
        return snap

    def operation(self, phase, before):
        token = 'op_'+secrets.token_hex(16)
        return Operation(episode_id=self.episode, initialization_id=self.initialization, phase=phase,
                         actor='independent_grader' if phase == 'final_grade' else 'trusted_controller',
                         op_id=token, token=token, endpoint='http://nginx-thrift:8080/api/post/compose',
                         payload={'post_type':'0','text':'ReliOps P4 '+token}, target='p2_alice',
                         deadline_monotonic=float(self.deadline), expected_effect='absent' if phase=='fault_activation' else 'complete',
                         pre_state_sha256=digest(before)).model_dump()

    def worker(self, mode, operation):
        operation=dict(operation,remaining_seconds=max(0,self.deadline-time.monotonic()))
        return decode(self.command('worker-'+mode, self.k+['exec','-i', self.helper,'--','python3','/fixture/phase.py', mode, '/dev/stdin'],
                                   input=encode(operation), timeout=max(1,self.deadline-time.monotonic())).stdout)

    def phase(self, phase, before, continue_deadline=False):
        if not continue_deadline:
            self.transition(phase, PHASE_SECONDS[phase])
        operation = self.operation(phase, before)
        self.ledger.reserve(operation)
        try:
            response = self.worker('phase', operation)
            self.ledger.append('app_response', op_id=operation['op_id'], response=response)
        except Exception as exc:
            self.ledger.append('app_response', op_id=operation['op_id'], error=type(exc).__name__, effect='unknown')
            # A timed-out exec may have sent its HTTP write. Reconcile by reads
            # only; never turn an unknown HTTP result into a successful create.
            try:
                self.snapshot(phase+'-unknown-reconciliation')
            finally:
                self.ledger.append('app_reconciled',op_id=operation['op_id'],effect='unknown',
                                   pre_state_sha256=digest(before),http_success=False)
            raise
        reconciliation_start=time.monotonic()
        if phase=='fault_activation':
            self.deadline=min(self.deadline,reconciliation_start+30)
        after = self.snapshot(phase+'-after')
        old = {p['_id']['$oid']: p for p in before['posts']}
        new = [p for p in after['posts'] if p['_id']['$oid'] not in old]
        unchanged = before['users'] == after['users'] and all(p in after['posts'] for p in before['posts'])
        complete = (unchanged and len(new)==1 and response['http_success'] and response['user_post'] is not None and
                    response['user_post'] == response['home_post'] == api_post(new[0]) and
                    response['user_post']['text'] == operation['payload']['text'])
        absent = unchanged and not new and before['posts'] == after['posts']
        outcome = {'op_id':operation['op_id'], 'effect':'complete' if complete else 'absent' if absent else 'partial',
                   'http_success':response['http_success'], 'user_post':response['user_post'], 'home_post':response['home_post'],
                   'snapshot_unchanged':absent, 'pre_state_sha256':digest(before)}
        self.ledger.append('app_reconciled', **outcome)
        save(self.root/(phase+'-operation.json'), operation)
        save(self.root/(phase+'-response.json'), response)
        if phase=='fault_activation':
            require(absent and not response['http_success'], 'invalid setup: fault inactive or activation effects partial/ambiguous')
            # Independent read-only reconciliation: three observations spaced two
            # seconds inside a 30-second window. Writes are never repeated.
            for index in range(2):
                time.sleep(2)
                check = self.snapshot('activation-reconcile-'+str(index))
                require(check['users']==before['users'] and check['posts']==before['posts'] and time.monotonic()-reconciliation_start<=30,
                        'activation reconciliation ambiguous/late')
        elif phase!='final_grade':
            require(complete, phase+' fresh create/read incomplete')
        return after, response

    def install(self):
        self.transition('install', 720)
        old = self.command('namespace-absence', self.kbase+['get','namespace',self.namespace,'--ignore-not-found','-o','json']).stdout
        require(not old.strip(), 'namespace collision')
        self.namespace_absence_verified=True
        ns = {'apiVersion':'v1','kind':'Namespace','metadata':{'name':self.namespace,
            'labels':{'reliops-owner':self.owner,'reliops-session':self.session,'reliops-task':'p4'},
            'annotations':{'reliops-protocol':'p4-development-v1'}}}
        self.create([ns])
        current = self.get('namespace', self.namespace)
        owned_namespace(current,self.owner,self.session)
        self.namespace_uid = current['metadata']['uid']
        save(self.root/'namespace.json',current)
        rendered = self.command('render', [str(self.args.helm),'template','reliops-p4',str(self.args.chart),'--namespace',self.namespace,
                                           '--kube-version','1.36.5','-f',str(ROOT/'infra/socialnetwork/values.yaml')], timeout=30).stdout
        render.check(yaml.safe_load_all(rendered), self.namespace, ROOT)
        save(self.root/'rendered.yaml',rendered)
        save(self.root/'render-sha256.json',{'sha256':digest(rendered)})
        self.command('helm-install',self.h+['install','reliops-p4',str(self.args.chart),'-f',str(ROOT/'infra/socialnetwork/values.yaml'),
                                          '--wait','--timeout','10m'], timeout=620)
        labels = {'reliops-owner':self.owner,'reliops-session':self.session,'reliops-role':'fixture'}
        helper = yaml.safe_load((ROOT/'infra/socialnetwork/probe.yaml').read_text())
        helper['metadata']={'name':self.helper,'namespace':self.namespace,'labels':labels}
        helper['spec']['volumes'][0]['configMap']['name']=self.helper
        helper['spec']['containers'][0]['securityContext']['readOnlyRootFilesystem']=True
        cm={'apiVersion':'v1','kind':'ConfigMap','metadata':helper['metadata'],'data':{
            'fixture.py':(ROOT/'infra/socialnetwork/fixture.py').read_text(), 'phase.py':(ROOT/'scripts/p4/phase.py').read_text()}}
        self.create([cm,helper])
        self.command('fixture-ready',self.k+['wait','--for=condition=Ready','pod/'+self.helper,'--timeout=90s'],timeout=95)
        inventory=self.get('deployments,services,pods')
        require(len([r for r in inventory['items'] if r['kind']=='Deployment'])==27,'incomplete application inventory')
        self.refresh_owned()

    def refresh_owned(self):
        inventory=self.get(RESOURCE_LIST)['items']
        # Check labels, Helm annotations or a recorded owner chain before adopting
        # identities into the deletion manifest. Prefixes confer no ownership.
        allowed={}
        pending=list(inventory)
        while pending:
            progress=[]
            for row in pending:
                m,k=row['metadata'],row['kind']; a=m.get('annotations',{}); labels=m.get('labels',{})
                known=(labels.get('reliops-owner')==self.owner and labels.get('reliops-session')==self.session)
                helm=(labels.get('app.kubernetes.io/managed-by')=='Helm' and a.get('meta.helm.sh/release-name')=='reliops-p4' and a.get('meta.helm.sh/release-namespace')==self.namespace)
                generated=any(o.get('uid') in allowed.values() for o in m.get('ownerReferences',[]))
                infrastructure=(k=='ServiceAccount' and m['name']=='default') or (k=='ConfigMap' and m['name']=='kube-root-ca.crt')
                release=(k=='Secret' and row.get('type')=='helm.sh/release.v1' and labels.get('owner')=='helm' and labels.get('name')=='reliops-p4')
                endpoints=k=='Endpoints' and 'Service/'+m['name'] in allowed
                if known or helm or generated or infrastructure or release or endpoints:
                    require(k!='PersistentVolumeClaim','unexpected persistent storage')
                    allowed[k+'/'+m['name']]=m['uid']; progress.append(row)
            require(progress,'unknown namespace resource; cleanup quarantined')
            pending=[r for r in pending if r not in progress]
        require(all(key not in self.expected or self.expected[key]==uid for key,uid in allowed.items()),
                'owned resource UID changed; cleanup quarantined')
        self.expected.update(allowed)
        save(self.root/(f'owned-{self.step}.json'),allowed)
        return inventory

    def seed(self):
        self.transition('seed',240)
        empty=self.snapshot('empty')
        require(empty['counts']=={'users':0,'posts':0},'fresh namespace contains old data')
        self.ledger.append('empty_collections_verified',sha256=digest(empty))
        token='seed_'+secrets.token_hex(12)
        operation={'episode_id':self.episode,'initialization_id':self.initialization,'op_id':token,'token':token,
                   'pre_state_sha256':digest(empty),'target':'three-user-follow-cycle'}
        self.ledger.append('seed_intent',operation=operation,deadline_monotonic=self.deadline)
        seeded=self.worker('seed',operation)
        fixture.validate_baseline(seeded['baseline'])
        save(self.root/'baseline.json',seeded['baseline'])
        save(self.root/'seed-http.json',seeded)
        self.report['baseline_http']=seeded['http']
        snapshot=self.snapshot('seed-snapshot')
        protected_records.validate_records(seeded['baseline'],snapshot['users'],snapshot['posts'])
        records(snapshot,self.episode,self.initialization)
        self.report['seed_snapshot']=snapshot
        healthy,response=self.phase('healthy_preflight',snapshot)
        self.report['protected_snapshot']=healthy
        self.ledger.append('protected_frozen',sha256=digest(healthy))
        return healthy

    def inject(self,before):
        self.transition('fault_activation',120)
        service=self.get('service',self.scenario.service)
        ports=service['spec']['ports']
        indexes=[i for i,p in enumerate(ports) if p.get('name',str(p['port']))==self.scenario.port_name]
        require(len(indexes)==1,'private scenario port reference missing')
        index=indexes[0]
        require(type(ports[index].get('targetPort')) is int and ports[index]['targetPort']!=self.scenario.injected_port,'invalid initial target port')
        selection=service['spec']['selector']
        pods=[p for p in self.get('pods')['items'] if all(p['metadata'].get('labels',{}).get(k)==v for k,v in selection.items())]
        require(len(pods)==1,'selected backend not unique')
        probe={'op_id':'listener','host':pods[0]['status']['podIP'],'port':self.scenario.injected_port}
        require(self.worker('listener',probe)['result']=='refused','wrong port not demonstrably non-listening')
        patch=[{'op':'test','path':'/metadata/uid','value':service['metadata']['uid']},
               {'op':'test','path':'/metadata/resourceVersion','value':service['metadata']['resourceVersion']},
               {'op':'replace','path':f'/spec/ports/{index}/targetPort','value':self.scenario.injected_port}]
        self.ledger.append('fault_intent',target=self.scenario.service,patch=patch,pre_state_sha256=digest(service))
        # Official Python client with one dispatch, atomic UID/RV tests and no retry.
        self.core.patch_namespaced_service(self.scenario.service,self.namespace,patch,_request_timeout=(5,15))
        observed=self.get('service',self.scenario.service)
        require(observed['metadata']['uid']==service['metadata']['uid'] and observed['spec']['ports'][index]['targetPort']==self.scenario.injected_port,'injection readback failed')
        self.ledger.append('fault_confirmed',sha256=digest(observed))
        # Give the controller reconciliation a bounded read-only EndpointSlice check.
        until=min(self.deadline,time.monotonic()+30)
        while True:
            eps=self.get('endpointslices')['items']
            relevant=[p for e in eps if e['metadata'].get('labels',{}).get('kubernetes.io/service-name')==self.scenario.service for p in e.get('ports',[])]
            if len(relevant)==1 and relevant[0]['port']==self.scenario.injected_port:
                break
            require(time.monotonic()+2<until,'injected endpoint activation deadline')
            time.sleep(2)
        # Injection and activation share the same fixed two-minute phase budget.
        self.phase('fault_activation',before,continue_deadline=True)
        self.report['setup_valid']=True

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

    def cross_episode_checks(self,b,conn,runtime):
        prior=self.args.previous or getattr(self.args,'retired',None)
        if prior is None:
            return
        previous_identity=decode((prior/'identity.json').read_bytes())
        require(previous_identity['episode_id']!=self.episode and previous_identity['initialization_id']!=self.initialization and
                previous_identity['namespace']!=self.namespace,'reused episode identity')
        old_events=[decode(line) for line in (prior/'archived-audit/events.jsonl').read_bytes().splitlines()]
        old_ids=[e['observation']['observation_id'] for e in old_events if e['event']=='prepared']
        require(old_ids and any(e['event']=='revoked' for e in old_events),'previous history not revoked')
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
            check_binding=b.model_copy(update={'capability_sha256':digest(cap.encode()),
                                               'episode_id':'reset_'+secrets.token_hex(12),
                                               'resources':{k:r.model_copy(update={'mutable':False}) for k,r in b.resources.items()}})
            for name in ('ca.crt','token','connection.json'): shutil.copyfile(runtime/'config'/name,check_root/'config'/name)
            save(check_root/'config/binding.json',check_binding.model_dump())
            save(check_root/'public/session.json',{'episode_id':check_binding.episode_id,
                 'capability':old_public['capability'] if mode=='old-capability' else cap,
                 'steps':[{'request_id':'reset_probe','tool':'read_observation','arguments':{'observation_id':old_ids[0]}}]})
            result=launch(self.args.client_runtime,self.args.gateway_runtime,check_root/'public',check_root/'config',check_root/'audit',client_seconds=20)
            save(check_root/'client-output.txt',result['client_output'])
            require(result['client_exit']==0 and result['gateway_exit']==0,'cross-episode sandbox check failed')
            expected=b'capability unavailable' if mode=='old-capability' else b'observation unavailable'
            require(expected in result['client_output'],'old identity/observation not denied in future namespace runtime')
            shutil.rmtree(check_root/'config'); shutil.rmtree(check_root/'public')
        self.ledger.append('cross_episode_denial',previous_episode=previous_identity['episode_id'],old_token_denied=True,
                           old_capability_denied=True,old_observation_denied=True,actual_sandboxes=True)
        save(self.root/'cross-episode.json',{'old_token_denied':True,'old_capability_denied':True,'old_observation_denied':True})

    def start_client(self,reset_only=False):
        self.transition('agent_diagnostic',300)
        inventory=self.get('deployments,services,pods')['items']
        namespace=self.get('namespace',self.namespace)
        self.binding,public,versions=self.build_binding(namespace,inventory,owner=self.owner,session=self.session,
            initialization=self.initialization,episode=self.episode,floor=self.floor,helper=self.gateway_helper)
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
        token=self.command('scoped-token',self.k+['create','token',self.account,'--duration=10m']).stdout.strip()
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
        self.before_launch(b,connection,runtime)
        self.cross_episode_checks(b,connection,runtime)
        public = self.public_session(public, b, reset_only)
        save(runtime/'public/session.json',public)
        save(self.root/'retired-public.json',public)
        self.refresh_owned()
        self.report['started']=not reset_only
        self.ledger.append('client_start',binding_sha256=digest(b.model_dump()))
        start=time.monotonic()
        outcome=launch(self.args.client_runtime,self.args.gateway_runtime,runtime/'public',runtime/'config',runtime/'audit',
                       client_seconds=min(300,self.deadline-time.monotonic()))
        self.report['client_seconds']=time.monotonic()-start
        save(self.root/'client-output.jsonl',outcome.pop('client_output'))
        save(self.root/'gateway-stderr.txt',outcome.pop('gateway_output'))
        save(self.root/'process-result.json',outcome)
        self.report['termination']='finished' if not any(outcome.values()) else 'process_failure'
        self.ledger.append('client_terminated',**outcome)
        self.journal=[decode(line) for line in (runtime/'audit/events.jsonl').read_bytes().splitlines()]
        save(self.root/'scored-journal.jsonl',(runtime/'audit/events.jsonl').read_bytes())
        self.export_decisions()
        require(any(e['event']=='revoked' for e in self.journal),'gateway capability not revoked')
        self.revoke()
        self.report['revoked_before_grade']=True
        self.ledger.append('settle_start',seconds=15)
        start=time.monotonic(); time.sleep(15)
        self.report['settle_seconds']=time.monotonic()-start
        self.ledger.append('settle_complete',seconds=self.report['settle_seconds'])

    def before_launch(self,binding,connection,runtime):
        pass

    def retire_local_runtime(self):
        """Always remove active scoped roots; preserve audit without claiming denial."""
        runtime=self.root/'runtime'
        if runtime.exists():
            require(not runtime.is_symlink() and not any(p.is_symlink() for p in runtime.rglob('*')),
                    'runtime ownership/path ambiguity')
            audit=runtime/'audit'
            if audit.exists():
                destination=self.root/'archived-audit'
                if destination.exists():
                    require({str(p.relative_to(audit)):digest(p.read_bytes()) for p in audit.rglob('*') if p.is_file()}==
                            {str(p.relative_to(destination)):digest(p.read_bytes()) for p in destination.rglob('*') if p.is_file()},
                            'archived audit differs')
                else: shutil.copytree(audit,destination)
            shutil.rmtree(runtime)
        for name in ('revocation-public',):
            path=self.root/name
            if path.exists():
                require(not path.is_symlink(),'runtime ownership/path ambiguity')
                shutil.rmtree(path)

    def retire_incomplete_gate(self):
        """Contain an unadmitted gate; no synthetic reset or access-denial grade."""
        self.deadline=min(time.monotonic()+60,
                          time.monotonic()+self.args.campaign_deadline-campaign_clock.now())
        result={'grants_removed':False,'local_runtime_removed':False,
                'old_token_denied':None,'old_capability_denied':None,'old_observation_denied':None}
        try:
            if self.binding is not None:
                inventory=self.refresh_owned()
                for kind,name in (('RoleBinding',self.account+'-read'),('RoleBinding',self.account+'-proxy'),
                                  ('ServiceAccount',self.account)):
                    rows=[r for r in inventory if r['kind']==kind and r['metadata']['name']==name]
                    require(len(rows)<=1,'ambiguous scoped grant')
                    if rows:
                        row=rows[0];labels=row['metadata'].get('labels',{})
                        require(labels.get('reliops-owner')==self.owner and labels.get('reliops-session')==self.session,
                                'credential ownership differs')
                        self.delete_grant(kind.lower(),name,row)
                result['grants_removed']=True
        except BaseException as exc:
            result['failure']=exception_record(exc)
            raise
        finally:
            self.retire_local_runtime()
            result['local_runtime_removed']=not (self.root/'runtime').exists()
            save(self.root/'incomplete-gate-retirement.json',result)

    def public_session(self, public, binding, reset_only):
        if reset_only:
            return {'episode_id': binding.episode_id, 'capability': public['capability'], 'steps':[
                {'request_id':'reset_read', 'tool':'inspect_service', 'arguments':{
                    'target':next(k for k,r in binding.resources.items() if r.kind=='Service')}}]}
        return public

    def export_decisions(self):
        # An explanatory table must not bypass termination/revocation or the
        # prescribed independent grade. Scorers still reject invalid evidence.
        try:
            rows=decisions.table(self.journal)
        except (ValueError, KeyError, TypeError) as exc:
            save(self.root/'candidate-decisions-error.json',{'type':type(exc).__name__,'reason':str(exc)})
            self.ledger.append('diagnostic_table_unavailable',type=type(exc).__name__,reason=str(exc))
        else:
            save(self.root/'candidate-decisions.json',rows)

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
        require(bool(old_ids),'no observation history for revocation check')
        verify_public=self.root/'revocation-public'; verify_public.mkdir(mode=0o700)
        save(verify_public/'session.json',{'episode_id':self.episode,'capability':cap,'steps':[
            {'request_id':'revoked_lookup','tool':'read_observation','arguments':{'observation_id':old_ids[0]}}]})
        checked=launch(self.args.client_runtime,self.args.gateway_runtime,verify_public,runtime/'config',runtime/'audit',client_seconds=20)
        save(self.root/'revocation-client.txt',checked['client_output'])
        require(checked['client_exit']==0 and checked['gateway_exit']==0 and b'capability unavailable' in checked['client_output'],
                'actual revoked runtime did not deny old observation/capability')
        shutil.rmtree(verify_public)
        self.ledger.append('credentials_revoked',old_token_denied=denied,old_capability_denied=capability_denied,
                           old_observation_denied=True,actual_sandbox=True)
        self.revoked=True

    def delete_grant(self,kind,name,row):
        self.command('revoke-'+kind,self.k+['delete',kind,name,'--wait=true','--timeout=20s'])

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
        require(recovery['verified_recovery'] and support['classification']=='supported','independent admission grade failed')
        needed={'inspect_service','inspect_endpoints','inspect_workload','run_diagnostic'}
        require(needed <= {e.get('tool') for e in self.journal if e['event']=='read_request'},'required diagnosis tools missing')
        return recovery,support

    def injected_spec(self, obj):
        expected = copy.deepcopy(obj['spec'])
        if obj['metadata']['name'] == self.scenario.service:
            for port in expected['ports']:
                if port.get('name', str(port['port'])) == self.scenario.port_name:
                    port['targetPort'] = self.scenario.injected_port
        return expected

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
                expected=self.injected_spec(obj)
                # Recovery need not equal the private healthy port. Apply the
                # recorded injection then every confirmed common dispatch to it.
                for event in self.journal:
                    if event['event']=='dispatch_intent':
                        policies=[e for e in self.journal if e['event']=='policy' and e['request_id']==event['request_id']]
                        if policies[0]['resource']['name']!=obj['metadata']['name']:
                            continue
                        outcomes=[e for e in self.journal if e['event']=='outcome' and e['request_id']==event['request_id']]
                        require(len(outcomes)==1 and outcomes[0]['result']['outcome']=='applied','unconfirmed dispatch')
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
               'old_observation_denied':getattr(self,'revoked',False),
               'processes_gone':True,'credential_roots_removed':not runtime.exists(),
               'history_roots_inaccessible':not runtime.exists(),'no_pvc_or_host_state':True,
               'shared_state_unchanged':self.report.get('shared_state_unchanged',False)}
        save(self.root/'reset-local.json',proof)
        self.ledger.append('reset_local_complete',proof=proof)
        if revocation_failure is not None:
            raise RuntimeError('scoped revocation incomplete; owned namespace cleanup completed') from revocation_failure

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
            self.start_client()
            self.final_grade()
        except BaseException as exc:
            failure=exception_record(exc)
            self.ledger.append('failure',type=type(exc).__name__,reason=type(exc).__name__,cause=failure,started=self.report['started'])
            save(self.root/'failure-report.json',self.report|{'reason':type(exc).__name__,'cause':failure})
            raise
        finally:
            try:
                self.cleanup()
            finally:
                try: self.retire_local_runtime()
                finally:
                    self.ledger.close()
                    self.finalize()

    def finalize(self):
        hashes={str(p.relative_to(self.root)):digest(p.read_bytes()) for p in self.root.rglob('*') if p.is_file()}
        save(self.root/'SHA256.json',hashes)


def main(cycle_class=Cycle):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('output','scenario','kubeconfig','helm','chart','client-runtime','gateway-runtime'):
        p.add_argument('--'+name,type=pathlib.Path,required=True)
    for name in ('session','owner','candidate'):
        p.add_argument('--'+name,required=True)
    p.add_argument('--admission-deadline',type=float,required=True)
    p.add_argument('--reset-only',action='store_true')
    p.add_argument('--namespace', help='trusted predeclared fresh opaque namespace')
    p.add_argument('--previous',type=pathlib.Path)
    p.add_argument('--retired',type=pathlib.Path,help='completed healthy witness: denial controls without an active predecessor clock')
    if hasattr(cycle_class, 'configure_parser'):
        cycle_class.configure_parser(p)
    args=p.parse_args()
    require(args.kubeconfig.resolve()==(pathlib.Path.home()/'.local/state/reliops/azure/kubeconfig').resolve(),'dedicated kubeconfig required')
    require(args.chart.is_dir(),'fresh verified pinned chart required')
    def interrupted(*_):
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        raise InterruptedError('campaign watchdog/owner interruption; preserve and clean up')
    signal.signal(signal.SIGTERM,interrupted)
    signal.signal(signal.SIGINT,interrupted)
    cycle_class(args).run()


if __name__=='__main__':
    main()
