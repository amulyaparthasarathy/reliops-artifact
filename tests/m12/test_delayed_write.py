"""Synthetic prospective accounting tests; never live admission evidence."""
import copy
import importlib.util
import pathlib
import tempfile
import time
import unittest
from reliops.environment import delayed_write as w
from reliops.environment.delayed_write_ledger import Ledger
from reliops.evaluation.p4_recovery import api_post

ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('delayed_support',ROOT/'tests/p4/support.py')
support=importlib.util.module_from_spec(spec);spec.loader.exec_module(support)

class Contract(unittest.TestCase):
    def setUp(self):
        self.trace=support.Trace();self.addCleanup(self.trace.close)
        self.report,self.old=support.recovery_fixture(self.trace);self.addCleanup(self.old.close)
        self.before=self.report['protected_snapshot'];self.final=self.report['final_snapshot']
        self.ops={e['data']['operation']['phase']:e['data']['operation'] for e in self.old.events if e['event']=='app_intent'}
        self.ops={k:v for k,v in self.ops.items() if k!='healthy_preflight'}
        self.responses={k:{'http_success':k=='final_grade','user_post':None,'home_post':None} for k in self.ops}
        self.responses['final_grade'].update(user_post=api_post(self.final['posts'][-1]),home_post=api_post(self.final['posts'][-1]))
    def late(self):
        self.final['posts'].append(support.row_post(6,'p2_alice','ReliOps P4 activation_token'))
        self.final['counts']['posts']=6
    def capture(self,snap,start):
        return copy.deepcopy(snap)|{'version':w.VERSION,'native_counts':{k:{'before':v,'after':v} for k,v in snap['counts'].items()},'capture_started':start,'capture_finished':start+0.1}
    def test_exact_five_and_six_membership_is_not_closure(self):
        self.assertEqual(set(w.reconcile(self.before,self.final,self.ops,self.responses)),{'final_grade'})
        self.late()
        self.assertEqual(set(w.reconcile(self.before,self.final,self.ops,self.responses)),{'final_grade','fault_activation'})
        # The membership function intentionally makes no recovery/closure claim.
        self.assertNotIn('verified_recovery',w.reconcile(self.before,self.final,self.ops,self.responses))
    def test_duplicate_unexpected_partial_wrong_author_and_missing_protected_fail(self):
        self.late()
        original=copy.deepcopy(self.final)
        for change in ('duplicate','unexpected','partial','author','protected','final_substitution'):
            bad=copy.deepcopy(original)
            if change=='duplicate':bad['posts'].append(copy.deepcopy(bad['posts'][-1]))
            if change=='unexpected':bad['posts'][-1]['text']='unexplained'
            if change=='partial':del bad['posts'][-1]['req_id']
            if change=='author':bad['posts'][-1]['creator']['username']='p2_bob'
            if change=='protected':bad['posts'].pop(0)
            if change=='final_substitution':bad['posts'][-2]=copy.deepcopy(self.before['posts'][0])
            with self.subTest(change=change),self.assertRaises((ValueError,KeyError)):
                w.reconcile(self.before,bad,self.ops,self.responses)
    def test_six_row_capture_full_counts_and_unique_ids(self):
        self.late();snap=self.capture(self.final,20)
        w.membership(snap,snap['episode_id'],snap['initialization_id'],snap['namespace'])
        for key in ('mismatch','seven','duplicate_db_id','duplicate_post_id','missing','partial'):
            bad=copy.deepcopy(snap)
            if key=='mismatch':bad['native_counts']['posts']['after']=5
            if key=='seven':bad['posts'].append(support.row_post(7,'p2_alice','extra'));bad['counts']['posts']=7;bad['native_counts']['posts']={'before':7,'after':7}
            if key=='duplicate_db_id':bad['posts'][-1]['_id']=bad['posts'][0]['_id']
            if key=='duplicate_post_id':bad['posts'][-1]['post_id']=bad['posts'][0]['post_id']
            if key=='missing':bad['posts'].pop()
            if key=='partial':del bad['posts'][-1]['creator']
            with self.subTest(key=key),self.assertRaises((ValueError,KeyError)):
                w.membership(bad,bad['episode_id'],bad['initialization_id'],bad['namespace'])
    def http(self):
        http=copy.deepcopy(self.report['final_http']);posts=[api_post(p) for p in self.final['posts']]
        http['read_outcomes']={kind+':'+u:'complete' for kind in ('login','follower','followee','timeline','home') for u in w.USERS}
        http['timelines']={u:[p for p in posts if p['creator']['username']==u] for u in w.USERS}
        http['home_timelines']={u:copy.deepcopy(http['timelines'][w.USERS[(i-1)%3]]) for i,u in enumerate(w.USERS)}
        return http
    def test_all_user_and_home_membership_content_required(self):
        self.late();http=self.http();w.timelines(http,self.final)
        for field in ('timelines','home_timelines'):
            for change in ('missing','duplicate','content','wrong_author','negative'):
                bad=copy.deepcopy(http);user='p2_alice' if field=='timelines' else 'p2_bob'
                if change=='missing':bad[field][user].pop()
                if change=='duplicate':bad[field][user].append(copy.deepcopy(bad[field][user][0]))
                if change=='content':bad[field][user][0]['text']='changed'
                if change=='wrong_author':bad[field][user][0]['creator']['username']='p2_carol'
                if change=='negative':bad['read_outcomes']['login:p2_carol']='negative'
                with self.subTest(field=field,change=change),self.assertRaises(ValueError):w.timelines(bad,self.final)
    def test_activation_between_http_and_database_capture_fails(self):
        http=self.http();self.late()
        with self.assertRaisesRegex(ValueError,'fanout'):w.timelines(http,self.final)
    def test_observation_interval_never_invents_commit_or_causality(self):
        absences=[self.capture(self.before,t) for t in (1,4,7)]
        final=self.capture(self.final,10)
        result=w.activation_measurement(absences,[final],self.ops['fault_activation'],self.before)
        self.assertEqual(result['state'],'absent_at_capture');self.assertIsNone(result['commit_time'])
        self.late();late=self.capture(self.final,12)
        result=w.activation_measurement(absences,[final,late],self.ops['fault_activation'],self.before)
        self.assertEqual(result['state'],'observed_late_complete')
        self.assertEqual((result['last_absence_observed'],result['first_presence_observed']),(7.1,12.1))
        self.assertIsNone(result['repair_caused_completion'])
    def test_legacy_operation_cannot_enter_new_ledger(self):
        with tempfile.TemporaryDirectory() as root:
            ledger=Ledger(pathlib.Path(root)/'ledger',self.before['episode_id'],self.before['initialization_id']);self.addCleanup(ledger.close)
            op=self.ops['fault_activation']
            with self.assertRaises(ValueError):ledger.reserve(op)
            op=op|{'version':w.VERSION,'namespace':self.before['namespace'],'expected_effect':'absent_at_capture'}
            ledger.reserve(op)
            with self.assertRaisesRegex(ValueError,'spent'):ledger.reserve(op)
            self.assertTrue(all(e['version']==w.VERSION for e in ledger.events))
    def test_full_native_reservation_join(self):
        op=self.ops['fault_activation']|{'version':w.VERSION,'namespace':self.before['namespace'],'expected_effect':'absent_at_capture'}
        intent={'event':'app_intent','data':{'operation':op},'sequence':1,'monotonic':1}
        response={'event':'app_response','data':{'op_id':op['op_id'],'response':{'write_attempted':True,'http_success':False,'error':'RuntimeError','write_uncertain':False}},'sequence':2,'monotonic':2}
        attempt=op|{'remaining_seconds':100};result={'write_attempted':True,'http_success':False,'error':'RuntimeError','write_uncertain':False}
        w.operation_join(op,intent,response,attempt,result,self.before)
        for field in ('namespace','episode_id','initialization_id','token','op_id','endpoint','target','payload'):
            bad=copy.deepcopy(attempt);bad[field]='foreign'
            with self.subTest(field=field),self.assertRaises(ValueError):w.operation_join(op,intent,response,bad,result,self.before)
        with self.assertRaises(ValueError):w.operation_join(op,intent,response,attempt,result|{'http_success':True},self.before)

if __name__=='__main__':unittest.main()
