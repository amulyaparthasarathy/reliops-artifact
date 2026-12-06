"""Synthetic, unrelated names/ports; never application evidence."""
import copy
import importlib.util
import pathlib
import tempfile
import time
from reliops.gateway.contract import digest, decode
from reliops.gateway.engine import Engine
from reliops.gateway.journal import Journal
from reliops.gateway.client import Receiver
from reliops.environment.p4_ledger import Ledger
from reliops.environment.p4_protocol import Operation
from reliops.evaluation.p4_recovery import api_post

path=pathlib.Path(__file__).resolve().parents[1]/'p3/support.py'
spec=importlib.util.spec_from_file_location('p3_test_support',path)
p3=importlib.util.module_from_spec(spec); spec.loader.exec_module(p3)
CAP=p3.CAP


class API(p3.FakeAPI):
    def __init__(self):
        super().__init__()
        self.service['spec']['ports'][0]['targetPort']=31001
        self.pod['status']['containerStatuses']=[{'name':'app','ready':True,'restartCount':0,'state':{'running':{}}}]
    def listing(self,kind,query=None):
        rows,incomplete=super().listing(kind,query)
        if kind=='EndpointSlice':
            rows[0]['ports'][0]['port']=self.service['spec']['ports'][0]['targetPort']
        return rows,incomplete


class Trace:
    def __init__(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.binding=p3.binding(phase='agent_diagnostic').model_copy(update={'experiment_id':'p4-development-v1'})
        self.api=API()
        self.journal=Journal(self.tmp.name,self.binding)
        self.engine=Engine(self.binding,self.api,self.journal)
        self.receiver=Receiver(self.binding.episode_id,CAP)
        self.count=0
    def request(self,tool,args,rid=None,deliver=True):
        self.count+=1
        raw=self.engine.handle({'kind':'request','request_id':rid or 'request_'+str(self.count),'capability':CAP,'tool':tool,'arguments':args})
        if raw.get('kind')=='observation':
            offered=self.engine.offer(raw)
            if deliver:
                self.engine.receipt(self.receiver.accept(offered))
            return decode(__import__('base64').b64decode(raw['payload_b64']))['result']
        return raw
    def evidence(self,tcp=True):
        self.request('inspect_service',{'target':'svc'})
        self.request('inspect_endpoints',{'target':'svc'})
        self.request('inspect_workload',{'target':'pod'})
        if tcp: self.request('run_diagnostic',{'target':'pod','profile':'tcp','port_ref':'tcp'})
    def repair(self,port=8080,target='svc',rid=None):
        handle=self.engine.precondition(self.api.service)
        return self.request('set_service_target_port',{'target':target,'port_ref':'tcp','target_port':port,'precondition':handle},rid)
    def events(self):
        return copy.deepcopy(self.journal.events)
    def close(self):
        self.journal.close(); self.tmp.cleanup()


def bson(n): return {'$numberLong':str(n)}
def row_post(n,user,text):
    return {'_id':{'$oid':f'{n:024x}'},'post_id':bson(n),'timestamp':bson(n+100),'req_id':bson(n+200),'text':text,'post_type':0,
            'creator':{'username':user,'user_id':bson(('p2_alice','p2_bob','p2_carol').index(user)+1)},'urls':[],'media':[],'user_mentions':[]}


def recovery_fixture(trace):
    b=trace.binding
    users=[{'_id':{'$oid':f'{i+100:024x}'},'user_id':bson(i+1),'username':u,'first_name':u,'last_name':'Synthetic',
            'salt':'synthetic-salt','password':'synthetic-hash'} for i,u in enumerate(('p2_alice','p2_bob','p2_carol'))]
    seeds=[row_post(i+1,u['username'],'ReliOps P2 protected post by '+u['username']) for i,u in enumerate(users)]
    pre=row_post(4,'p2_alice','ReliOps P4 healthy_token')
    final=row_post(5,'p2_alice','ReliOps P4 final_token')
    def snapshot(posts):
        return {'episode_id':b.episode_id,'initialization_id':b.initialization_id,'namespace':b.namespace,
                'targets':{'users':['deployment/user-mongodb','user','user'],'posts':['deployment/post-storage-mongodb','post','post']},
                'complete':True,'counts':{'users':3,'posts':len(posts)},'users':copy.deepcopy(users),'posts':copy.deepcopy(posts)}
    seed,before,after=map(snapshot,(seeds,seeds+[pre],seeds+[pre,final]))
    ids={u['username']:str(i+1) for i,u in enumerate(users)}
    names=list(ids)
    relations={u:{'follower':[{'follower_id':ids[names[(i+1)%3]]}],'followee':[{'followee_id':ids[names[(i-1)%3]]}]} for i,u in enumerate(names)}
    http={'users':ids,'relationships':relations,'timelines':{u:[api_post(p) for p in seeds+[pre,final] if p['creator']['username']==u] for u in names}}
    ledger=Ledger(pathlib.Path(trace.tmp.name)/'phases.jsonl',b.episode_id,b.initialization_id)
    for phase,token,post,state in [('healthy_preflight','healthy_token',pre,seed),('fault_activation','activation_token',None,before),('final_grade','final_token',final,before)]:
        op=Operation(episode_id=b.episode_id,initialization_id=b.initialization_id,phase=phase,
            actor='independent_grader' if phase=='final_grade' else 'trusted_controller',op_id=token,token=token,
            endpoint='http://nginx-thrift:8080/api/post/compose',payload={'post_type':'0','text':'ReliOps P4 '+token},target='p2_alice',
            deadline_monotonic=time.monotonic()+120,expected_effect='absent' if post is None else 'complete',pre_state_sha256=digest(state))
        ledger.reserve(op.model_dump())
        ledger.append('app_reconciled',op_id=token,effect=op.expected_effect,http_success=post is not None,
                      user_post=api_post(post) if post else None,home_post=api_post(post) if post else None,
                      snapshot_unchanged=post is None,pre_state_sha256=digest(state))
    report={'episode_id':b.episode_id,'initialization_id':b.initialization_id,'namespace':b.namespace,'setup_valid':True,'started':True,'seed_snapshot':seed,
        'protected_snapshot':before,'final_snapshot':after,'baseline_http':{'relationships':relations},'final_http':http,
        'mutation_audit_complete':True,'shared_state_unchanged':True,'eligible_services':{'service':'svc-uid'},
        'client_seconds':1,'termination':'finished','revoked_before_grade':True,'settle_seconds':15}
    return report,ledger
