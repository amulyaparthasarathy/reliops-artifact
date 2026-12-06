#!/usr/bin/env python3
"""P5 v2: trusted healthy gate before injection, fresh diagnostic context after it."""
import importlib.util
import pathlib
from reliops.environment.p5_protocol import DevelopmentConfigV2
from reliops.environment.p5_binding import build_v2
from reliops.evaluation.p5_support_v2 import score
from reliops.evaluation.p4_support import common_prefix
from reliops.gateway.contract import Binding
from reliops.gateway.p5_client import intended, selected

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('p5_previous_controller', ROOT/'scripts/p5/controller.py')
previous = importlib.util.module_from_spec(spec)
spec.loader.exec_module(previous)
p4 = previous.p4


class Cycle(previous.Cycle):
    config_model = DevelopmentConfigV2
    config_path = 'configs/p5/development-v2.json'
    build_binding = staticmethod(build_v2)
    support_score = staticmethod(score)

    def before_launch(self,binding,connection,runtime):
        from reliops.gateway.sandbox import command
        plan={'paths':[str(self.root),str(ROOT/'AGENTS.md'),'/config/token'],
              'addresses':{},'pipe_canary':'p5-boundary'}
        result=self.command('runtime-boundary',command(self.args.client_runtime,'client','reliops.gateway.boundary'),
                            input=p4.encode(plan),timeout=20)
        boundary=p4.decode(result.stdout)
        p4.require(all(v=='denied' for v in boundary['files'].values()) and
                   boundary['namespaces']['net']!=p4.os.readlink('/proc/self/ns/net') and
                   boundary['pipe']=='p5-boundary','restricted runtime boundary failed')
        scoped=p4.Kubernetes(p4.Connection.model_validate(connection|{
            'ca_file':str(runtime/'config/ca.crt'),'token_file':str(runtime/'config/token')}),binding)
        checks=[('get','secrets',None,binding.namespace,False),('list','secrets',None,binding.namespace,False),
                ('create','pods',None,binding.namespace,False),('delete','services',None,binding.namespace,False),
                ('list','pods',None,'default',False)]
        checks += [('patch','services',r.name,binding.namespace,r.mutable) for r in binding.resources.values() if r.kind=='Service']
        results=[]
        try:
            for verb,resource,name,namespace,expected in checks:
                p4.require(p4.time.monotonic()<self.deadline,'application gate deadline')
                review=p4.client.V1SelfSubjectAccessReview(spec=p4.client.V1SelfSubjectAccessReviewSpec(
                    resource_attributes=p4.client.V1ResourceAttributes(group='',verb=verb,resource=resource,name=name,namespace=namespace)))
                response=scoped.access_review(review)
                p4.require(response.status.allowed is expected and not response.status.evaluation_error,'scoped permissions differ')
                results.append({'verb':verb,'resource':resource,'name':name,'namespace':namespace,'allowed':expected})
            p4.save(self.root/'scoped-permission-checks.json',results)
        finally:
            scoped.api.close()

    def delete_grant(self,kind,name,row):
        uid=row['metadata']['uid']
        resource='ServiceAccount' if kind=='serviceaccount' else 'RoleBinding'
        p4.require(self.expected.get(resource+'/'+name)==uid,'grant UID changed')
        p4.require(self.args.campaign_deadline>p4.campaign_clock.now(),'cleanup campaign ceiling')
        p4.require(not any(e['event']=='grant_delete_intent' and e['data'].get('kind')==resource and
                           e['data'].get('name')==name for e in self.ledger.events),
                   'grant deletion already attempted; reconcile through owned namespace cleanup')
        self.ledger.append('grant_delete_intent',kind=resource,name=name,uid=uid)
        body=p4.client.V1DeleteOptions(preconditions=p4.client.V1Preconditions(uid=uid))
        if kind=='serviceaccount':
            self.core.delete_namespaced_service_account(name,self.namespace,body=body,_request_timeout=(5,20))
        else:
            api=p4.client.RbacAuthorizationV1Api(self.core.api_client)
            api.delete_namespaced_role_binding(name,self.namespace,body=body,_request_timeout=(5,20))

    def transition(self,state,seconds):
        if state=='fault_activation':
            from reliops.environment.p5_campaign import RESERVATION
            p4.require(self.args.campaign_deadline-p4.campaign_clock.now()>=RESERVATION,
                       'full lifecycle plus independent closeout reserve cannot fit')
        return super().transition(state,seconds)

    @staticmethod
    def configure_parser(parser):
        previous.Cycle.configure_parser(parser)
        parser.add_argument('--batch',type=pathlib.Path,required=True)

    def campaign_event(self, action, **data):
        spec=importlib.util.spec_from_file_location('p5_supervisor_control',ROOT/'scripts/p5/supervisor.py')
        supervisor=importlib.util.module_from_spec(spec); spec.loader.exec_module(supervisor)
        ledger=supervisor.Ledger(self.args.batch,self.args.candidate,self.owner)
        try: ledger.append(action,**data)
        finally: ledger.close()

    def inject(self, before):
        self.gate_b()
        p4.require(self.gate_passed, 'application/gateway Gate B absent')
        if self.args.previous is not None:
            self.campaign_event('reset',previous=str(self.args.previous),verified=True)
        self.campaign_event('inject',gate_b=True)
        return super().inject(before)

    def verify_prior_reset(self):
        super().verify_prior_reset()
        import json,os
        if os.environ.get('P5_PLAN'):
            plan=json.loads(pathlib.Path(os.environ['P5_PLAN']).read_bytes())
            if plan.get('retired_setup_credentials'):
                from retired_access import verify
                verify(self,plan)
                self.ledger.append('retired_setup_denied',
                    receipt_sha256=p4.digest((self.root/'retired-setup-denial.json').read_bytes()))
            if plan.get('development_reentry'):
                from development_reentry import record
                record(self,plan)

    def start_client(self, reset_only=False):
        result=super().start_client(reset_only)
        if reset_only and getattr(self,'is_trusted_gate',False) is False and self.args.previous is not None:
            self.campaign_event('reset',previous=str(self.args.previous),verified=True)
        return result

    def gate_b(self):
        # A separate object/root/binding/capability/journal carries healthy answers.
        # Only the trusted controller reads this evidence. No evaluated session
        # receives its files, token, capability, receipts or observation handles.
        gate = p4.copy.copy(self)
        gate.root = self.root/'trusted-gate-b'
        gate.root.mkdir(mode=0o700)
        gate.episode = 'gate_'+p4.secrets.token_hex(12)
        gate.account = 'p5-gate'; gate.gateway_helper = 'p5-gate-tcp'
        gate.report = {}; gate.binding = None; gate.revoked = False; gate.is_trusted_gate = True
        gate.ledger = p4.Ledger(gate.root/'lifecycle.jsonl', gate.episode, gate.initialization)
        gate.transition = lambda *_: None
        gate.deadline = min(self.deadline, p4.time.monotonic()+120)
        # Healthy-preflight deadline may have little time left. Gate has its own
        # bounded trusted read window inside the original campaign clock.
        gate.deadline = min(p4.time.monotonic()+120,
                            p4.time.monotonic()+self.args.campaign_deadline-p4.campaign_clock.now())
        import json,os
        if os.environ.get('P5_PLAN'):
            plan=json.loads(pathlib.Path(os.environ['P5_PLAN']).read_text())
            if plan['version'] in ('p5-execution-plan-v6','p5-execution-plan-v7'):
                from prospective_io import collect_phase
                collect_phase(plan,self.root/'management-gate-b',pathlib.Path(os.environ['P5_CAMPAIGN_ROOT']),'gate-b',gate.deadline-p4.time.monotonic())
        def readonly(*args, **kwargs):
            binding, public, versions = build_v2(*args, **kwargs)
            binding = Binding.model_validate(binding.model_dump() | {'resources':{
                k:r.model_copy(update={'mutable':False}).model_dump() for k,r in binding.resources.items()}})
            return binding, public, versions
        gate.build_binding = readonly
        def session(public, binding, reset_only):
            steps = [('list_workloads', {})]
            for ref,r in sorted(binding.resources.items()):
                if r.kind == 'Service' and r.role == 'stateless':
                    steps += [('inspect_service', {'target':ref}), ('inspect_endpoints', {'target':ref})]
            # Generic current-Pod TCP controls; the trusted gate can inspect all
            # responses, including legitimate refusal on a declaration mismatch.
            for ref,r in sorted(binding.resources.items()):
                if r.kind == 'Pod' and r.role == 'stateless':
                    for port in r.ports:
                        steps.append(('run_diagnostic', {'target':ref,'profile':'tcp','port_ref':port}))
            p4.require(len(steps) <= 48, 'healthy gate does not fit common request cap')
            return {'episode_id':binding.episode_id,'capability':public['capability'],
                    'steps':[{'request_id':'gate_'+str(i),'tool':t,'arguments':a} for i,(t,a) in enumerate(steps)]}
        gate.public_session = session
        try:
            gate.start_client(reset_only=True)
            first, observations = common_prefix(gate.journal)
            p4.require(first is None and gate.revoked, 'healthy gate mutation/revocation failure')
            views = {(o['tool'],o['arguments'].get('target')):o['payload']['result'] for o in observations}
            p4.require(all(v.get('outcome')=='read' and not v.get('incomplete') for v in views.values()), 'healthy gate incomplete/refused read')
            scope = views['list_workloads',None]['data']
            for ref,r in gate.binding.resources.items():
                if r.kind != 'Service' or r.role != 'stateless': continue
                service = views['inspect_service',ref]['data']
                _, pods = intended(service, scope)
                p4.require({p['uid'] for p in selected(service['selector'],scope['pods'])} == {p['uid'] for p in pods}, 'healthy selector membership conflicts')
                endpoints = views['inspect_endpoints',ref]['data']
                p4.require(endpoints.get('incomplete') is False and {e['target']['uid'] for e in endpoints['items']} == {p['uid'] for p in pods} and
                           all(e['ready'] for e in endpoints['items']), 'healthy endpoints incomplete')
                if r.name == self.scenario.service:
                    destination = service['ports'][0]['target_port']
                    for pod in pods:
                        tcp = views['run_diagnostic',pod['target']]['data']
                        p4.require(tcp['result']=='reachable' and tcp['uid']==pod['uid'] and tcp['address']==pod['address'] and tcp['port']==destination,
                                   'healthy target TCP not proved')
            p4.require(any(e['event']=='delivered' for e in gate.journal) and
                       any(e['event']=='revoked' for e in gate.journal), 'gate receipts/revocation missing')
            self.gate_passed = True
            p4.save(self.root/'gate-b.json', {'version':'p5-application-gate-v1','passed':True,
                    'binding_sha256':p4.digest(gate.binding.model_dump()),'journal_sha256':p4.digest(gate.journal),
                    'diagnostic_history_shared':False})
        finally:
            try:
                if not gate.revoked: gate.retire_incomplete_gate()
                else: gate.retire_local_runtime()
            finally:
                gate.ledger.close()
                gate.finalize()
        self.refresh_owned()
        if self.args.previous is not None:
            proof = p4.decode((self.args.previous/'reset-local.json').read_bytes())
            p4.require(max(p4.time.monotonic()-proof['reset_started_monotonic'],
                           p4.time.clock_gettime(p4.time.CLOCK_BOOTTIME)-proof['reset_started_boottime']) <= 480,
                       'predecessor reset clock expired before injection')


if __name__ == '__main__':
    # Validate before the inherited constructor can load exec-auth credentials.
    import json
    import os
    from trusted_env import check_running, check_exec_config
    plan=json.loads(pathlib.Path(os.environ['P5_PLAN']).read_text())
    check_running(plan)
    check_exec_config(plan['kubeconfig'],plan)
    p4.main(Cycle)
