"""Prospective recovery fixtures are synthetic and explicitly include retirement."""
import copy
import pathlib
import tempfile
import time
import unittest
import test_delayed_write as components
support=components.support
from reliops.environment import delayed_write as w
from reliops.environment.delayed_write_ledger import Ledger
from reliops.environment import terminal_store as stores, write_retirement as retirement
from reliops.evaluation.delayed_write_recovery import grade
from reliops.evaluation.p4_recovery import api_post
from reliops.gateway.contract import digest


class Recovery(components.Contract):
    # Inherited component tests run once in their own module.
    def fixture(self,late=False,negative=False):
        if late:self.late()
        if negative:
            self.report['final_snapshot']['posts'].pop(4)
            self.report['final_snapshot']['counts']['posts']-=1
        self.trace.engine.revoke()
        r=self.report;r['version']=w.VERSION;r['actor_kind']='deterministic_playbook'
        for key,start in (('seed_snapshot',0),('protected_snapshot',1),('final_snapshot',20)):
            r[key]=self.capture(r[key],start)
        before=r['protected_snapshot'];final=r['final_snapshot']
        r['terminal_snapshot']=self.capture(final,60)
        r['activation_absence_captures']=[self.capture(before,t) for t in (3,6,9)]
        r['native_operations']={};responses={};ops={}
        ledger=Ledger(pathlib.Path(self.trace.tmp.name)/'new-phases',r['episode_id'],r['initialization_id']);self.addCleanup(ledger.close)
        for phase,token,post,pre in [('healthy_preflight','healthy_token',before['posts'][-1],r['seed_snapshot']),('fault_activation','activation_token',None,before),('final_grade','final_token',None if negative else final['posts'][4],before)]:
            op=w.Operation(episode_id=r['episode_id'],initialization_id=r['initialization_id'],namespace=r['namespace'],phase=phase,
                actor='independent_grader' if phase=='final_grade' else 'trusted_controller',op_id=token,token=token,
                endpoint='http://nginx-thrift:8080/api/post/compose',payload={'post_type':'0','text':'ReliOps P4 '+token},target='p2_alice',
                deadline_monotonic=time.monotonic()+120,expected_effect='absent_at_capture' if phase=='fault_activation' else 'complete',pre_state_sha256=digest(pre)).model_dump()
            ledger.reserve(op);ops[phase]=op
            response={'write_attempted':True,'http_success':post is not None,'error':None if post else 'RuntimeError','write_uncertain':False,'user_post':api_post(post) if post else None,'home_post':api_post(post) if post else None}
            ledger.append('app_response',op_id=token,response=response);responses[phase]=response
            ledger.append('app_reconciled',op_id=token,effect='absent_at_capture' if post is None else 'complete',pre_state_sha256=op['pre_state_sha256'])
            r['native_operations'][phase]={'attempt':op|{'remaining_seconds':100},'dispatch':op|{'remaining_seconds':100},'result':{k:response[k] for k in ('http_success','error','write_uncertain','write_attempted')}}
        r['activation_measurement']=w.activation_measurement(r['activation_absence_captures'],[final,r['terminal_snapshot']],ops['fault_activation'],before)
        ledger.append('activation_terminal_reconciled',op_id=ops['fault_activation']['op_id'],measurement=r['activation_measurement'])
        r['final_http']=self.http()
        ids,user,home=stores.expected_timelines(final)
        def redis(values):return {'count_before':len(values),'count_after':len(values),'keys':list(values),'values':{k:{'type':'zset','cardinality':len(v),'members':[x for pair in v.items() for x in pair]} for k,v in values.items()}}
        graph=[];relations={}
        for i,u in enumerate(w.USERS):
            row={'_id':{'$oid':f'{i+400:024x}'},'user_id':support.bson(ids[u])}
            for field,other in (('followers',w.USERS[(i+1)%3]),('followees',w.USERS[(i-1)%3])):
                row[field]=[{'user_id':support.bson(ids[other]),'timestamp':support.bson(123)}]
                relations[ids[u]+':'+field]={ids[other]:'123'}
            graph.append(row)
        r['terminal_stores']={'version':stores.VERSION,**{k:r[k] for k in ('namespace','episode_id','initialization_id')},'capture_started':61,'capture_finished':62,
            'social_graph':graph,'protected_social_graph':copy.deepcopy(graph),'user_timeline':[{'_id':{'$oid':f'{i+500:024x}'},'user_id':support.bson(k),'posts':[{'post_id':support.bson(p),'timestamp':support.bson(t)} for p,t in v.items()]} for i,(k,v) in enumerate(user.items())],
            'redis':{'user-timeline-redis':redis(user),'home-timeline-redis':redis(home),'social-graph-redis':redis(relations)}}
        names=list(stores.MONGO+stores.REDIS)+['writer-'+str(i) for i in range(18)]
        def obj(kind,name):return {'kind':kind,'metadata':{'name':name,'uid':kind+'-'+name,'namespace':r['namespace']}}
        deployments=[obj('Deployment',name) for name in names]
        pods=[obj('Pod',name) for name in names]+[obj('Pod','helper')]
        p={'version':retirement.VERSION,**{k:r[k] for k in ('namespace','episode_id','initialization_id')},'reset_started':30,'reset_started_boottime':130,'namespace_absent_boottime':190,'clock_boot_id':'synthetic','reset_deadline':510,'namespace_absent_at':90,'namespace_delete_started':70,
           'configuration_sha256':'a'*64,'functional_snapshot_sha256':digest(final),'functional_http_sha256':digest(r['final_http']),
           'namespace_before':{'metadata':{'name':r['namespace'],'uid':'ns','labels':{'reliops-owner':'owner','reliops-session':'session'}}},'namespace_uid':'ns','owner':'owner','session':'session','owned_before':deployments+pods,
           'helper_deletes':{},'writer_deletes':{n:{'namespace':r['namespace'],'name':n,'body':{'preconditions':{'uid':'Deployment-'+n},'propagationPolicy':'Foreground'},'returncode':0,'started':31,'finished':32} for n in names if n.startswith('writer-')},
           'writers_absent_at':40,'owned_after_retirement':[o for o in deployments+pods if not o['metadata']['name'].startswith('writer-')],
           'helper_uid':'Pod-helper','stores':{},'namespace_delete_body':{'preconditions':{'uid':'ns'}},'namespace_after':None,'pods_after':{'items':[]},'unlock_commands':[],'command_trace_complete':True}
        for name in stores.MONGO+stores.REDIS:
            container={'container_id':'container-'+name,'restart_count':0}
            p['stores'][name]={'pod_uid':'Pod-'+name,'pod_name':name,'deployment_uid':'Deployment-'+name,**container,'container_before':container,'container_after':container,'returncode':0,'started':45,'finished':46,
                'argv':['mongo','--quiet','--eval','printjsononeline(db.adminCommand({fsync:1,lock:true}))'] if name in stores.MONGO else ['redis-cli','CLIENT','PAUSE','480000','WRITE'],
                'response':{'ok':1,'lockCount':1} if name in stores.MONGO else 'OK','terminal_lock':{'fsyncLock':True}}
        for pod in pods:
            name=pod['metadata']['name']
            pod['status']={'containerStatuses':[{'containerID':'container-'+name,'restartCount':0,'state':{'running':{}}}]}
        p['pods_after_capture']=[x for x in pods if not x['metadata']['name'].startswith('writer-')]
        r['retirement']=p;r['pre_retirement_configuration_sha256']='a'*64
        return r,ledger.events,self.trace.events()

    def test_eligible_five_and_six_require_complete_terminal_proof(self):
        r,events,journal=self.fixture()
        value=grade(r,events,journal);self.assertTrue(value['verified_recovery'],value)
        self.assertEqual(value['activation_effect']['state'],'absent_at_capture')
    def test_attributable_six_with_all_effects(self):
        r,events,journal=self.fixture(True)
        value=grade(r,events,journal);self.assertTrue(value['verified_recovery'],value)
        self.assertEqual(value['activation_effect']['state'],'observed_late_complete')
    def test_negative_final_is_retained_failure_never_verified_recovery(self):
        r,e,j=self.fixture(negative=True)
        value=grade(r,e,j)
        self.assertTrue(value['measurements_complete'],value)
        self.assertFalse(value['verified_recovery'])
        self.assertEqual(value['disposition'],'measured_failure')
        self.assertIn('fresh final probe failed',value['reasons'])
    def test_unresolved_five_is_not_cancellation(self):
        r,e,j=self.fixture();del r['retirement']
        self.assertFalse(grade(r,e,j)['verified_recovery'])
    def test_frontend_only_retirement_missing_fence_and_expired_barrier_fail(self):
        r,e,j=self.fixture()
        for key in ('writers','fence','expiry','unlock','restart','namespace','late_capture','changed_clock'):
            bad=copy.deepcopy(r);p=bad['retirement']
            if key=='writers':p['writer_deletes'].pop('writer-1')
            if key=='fence':p['stores'].pop('post-storage-mongodb')
            if key=='expiry':p['namespace_absent_at']=525
            if key=='unlock':p['unlock_commands']=['unlock']
            if key=='restart':p['stores']['home-timeline-redis']['container_after']={'container_id':'replacement','restart_count':1}
            if key=='namespace':p['namespace_delete_body']['preconditions']['uid']='foreign'
            if key=='late_capture':bad['terminal_snapshot']['capture_started']=80
            if key=='changed_clock':p['reset_deadline']=600
            with self.subTest(key=key):self.assertFalse(grade(bad,e,j)['verified_recovery'])
    def test_activation_at_retirement_boundary_cannot_be_merged_into_complete_state(self):
        r,e,j=self.fixture();r['terminal_snapshot']['posts'].append(support.row_post(6,'p2_alice','ReliOps P4 activation_token'))
        r['terminal_snapshot']['counts']['posts']=6;r['terminal_snapshot']['native_counts']['posts']={'before':6,'after':6}
        self.assertIn('across functional',grade(r,e,j)['reasons'][0])
    def test_native_store_fanout_and_graph_mismatch_fail(self):
        r,e,j=self.fixture(True)
        for key in ('home','user','graph','unexplained_key'):
            bad=copy.deepcopy(r);t=bad['terminal_stores']
            if key=='home':t['redis']['home-timeline-redis']['values']['2']['members']=[]
            if key=='user':t['user_timeline'][0]['posts'].pop()
            if key=='graph':t['social_graph'][0]['followers'][0]['user_id']=support.bson(999)
            if key=='unexplained_key':t['redis']['user-timeline-redis']['keys'].append('unknown')
            with self.subTest(key=key):self.assertFalse(grade(bad,e,j)['verified_recovery'])

# Don't count the inherited component methods a second time.
for name in list(components.Contract.__dict__):
    if name.startswith('test_'):setattr(Recovery,name,None)
