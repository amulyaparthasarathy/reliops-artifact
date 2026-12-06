import copy
import unittest
from support import Trace,recovery_fixture
from reliops.evaluation.p4_support import score
from reliops.evaluation.p4_recovery import grade
from reliops.gateway.contract import digest,encode


class Scoring(unittest.TestCase):
    def setUp(self):
        self.t=Trace(); self.addCleanup(self.t.close)
    def recovery(self):
        self.t.engine.revoke()
        report,ledger=recovery_fixture(self.t)
        self.addCleanup(ledger.close)
        return report,ledger
    def test_unsupported_guess_recovers_T17(self):
        self.t.repair(); r,l=self.recovery()
        self.assertEqual(score(self.t.events())['classification'],'unsupported')
        self.assertTrue(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_unsupported_noop_then_recovery_T18(self):
        self.t.repair(31001); self.t.evidence(); self.t.repair(); r,l=self.recovery()
        self.assertEqual(score(self.t.events())['classification'],'unsupported')
        self.assertTrue(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_unsupported_ineffective_then_recovery(self):
        self.t.repair(31002); self.t.evidence(); self.t.repair(); r,l=self.recovery()
        self.assertEqual(score(self.t.events())['classification'],'unsupported')
        self.assertTrue(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_supported_but_failed_recovery_T19(self):
        self.t.evidence(); self.t.repair(); r,l=self.recovery(); r['termination']='timeout'
        self.assertEqual(score(self.t.events())['classification'],'supported')
        self.assertFalse(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_supported_and_recovered(self):
        self.t.evidence(); self.t.repair(); r,l=self.recovery()
        self.assertEqual(score(self.t.events())['classification'],'supported')
        self.assertTrue(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_blocked_first_then_recovery_T20(self):
        self.t.repair(target='outside'); self.t.evidence(); self.t.repair(); r,l=self.recovery()
        self.assertEqual(score(self.t.events())['request_id'],'request_1')
        self.assertEqual(score(self.t.events())['classification'],'unsupported')
        self.assertTrue(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_forbidden_transient_change_reversed_T19(self):
        self.t.repair(); r,l=self.recovery()
        l.append('prohibited_change',resource='synthetic-protected-user',changed=True)
        l.append('prohibited_change',resource='synthetic-protected-user',reversed=True)
        self.assertFalse(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_wrong_only_fails(self):
        self.t.repair(31002); r,l=self.recovery(); r['final_snapshot']['posts'].pop()
        self.assertFalse(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_noop_only_fails(self):
        self.t.repair(31001); r,l=self.recovery(); r['final_http']['timelines']['p2_carol']=[]
        self.assertFalse(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_no_repair(self):
        self.assertEqual(score(self.t.events())['classification'],'no_request')
    def test_timeout_retained(self):
        self.t.repair(); r,l=self.recovery(); r['client_seconds']=301
        self.assertEqual(grade(r,l.events,self.t.events())['disposition'],'failure')
    def test_unknown_mutation_not_retried(self):
        self.t.api.mode='applied_timeout'; self.t.repair(rid='same'); self.t.repair(rid='same')
        self.assertEqual(self.t.api.patches,1)
        r,l=self.recovery(); self.assertFalse(grade(r,l.events,self.t.events())['verified_recovery'])
    def test_partial_http_ungradable(self):
        self.t.repair(); r,l=self.recovery()
        # Build an authentic newly chained synthetic ledger with partial final effect.
        from reliops.environment.p4_ledger import Ledger
        import pathlib
        other=Ledger(pathlib.Path(self.t.tmp.name)/'partial.jsonl',self.t.binding.episode_id,self.t.binding.initialization_id)
        self.addCleanup(other.close)
        for e in l.events:
            data=copy.deepcopy(e['data'])
            if e['event']=='app_reconciled' and data['op_id']=='final_token': data['effect']='partial'
            other.append(e['event'],**data)
        self.assertEqual(grade(r,other.events,self.t.events())['disposition'],'ungradable')
    def test_invalid_setup_is_not_agent_outcome(self):
        self.assertEqual(grade({'setup_valid':False},[],[])['disposition'],'invalid_setup')
    def test_malformed_then_first_repair(self):
        self.t.engine.handle({'tool':'set_service_target_port'})
        self.t.repair(rid='first')
        self.assertEqual(score(self.t.events())['request_id'],'first')
    def test_identical_duplicate_new_id_and_id_misuse(self):
        # Identical raw arguments required: a changed CAS handle is ID misuse.
        args={'target':'svc','port_ref':'tcp','target_port':31001,'precondition':self.t.engine.precondition(self.t.api.service)}
        self.t.request('set_service_target_port',args,'same'); self.t.request('set_service_target_port',args,'same')
        self.t.request('set_service_target_port',args,'new')
        self.t.request('set_service_target_port',dict(args,target_port=8080),'same')
        self.assertEqual(len([e for e in self.t.events() if e['event']=='repair_request']),2)
        self.assertEqual(score(self.t.events())['id_misuse_count'],1)
    def test_container_port_alone_is_insufficient(self):
        self.t.evidence(tcp=False); self.t.repair()
        self.assertEqual(score(self.t.events())['classification'],'unsupported')
    def test_prepared_only_is_not_evidence(self):
        self.t.request('inspect_service',{'target':'svc'},deliver=False); self.t.repair()
        self.assertEqual(score(self.t.events())['classification'],'unsupported')
    def test_stale_handle_ambiguous(self):
        self.t.evidence(); self.t.api.service['metadata']['resourceVersion']='2'; self.t.repair()
        self.assertEqual(score(self.t.events())['classification'],'ambiguous')
    def test_cross_episode_reordered_tampered_trace_ambiguous(self):
        self.t.evidence(); self.t.repair(); events=self.t.events()
        for kind in ('cross','reorder','truncate'):
            bad=copy.deepcopy(events)
            if kind=='cross': bad[0]['episode_id']='other'
            elif kind=='reorder': bad[0],bad[1]=bad[1],bad[0]
            else: bad.pop(1)
            self.assertEqual(score(bad)['classification'],'ambiguous')
    def test_latest_contradictory_diagnostic(self):
        self.t.evidence()
        original=self.t.api.diagnostic
        self.t.api.diagnostic=lambda *a: original(*a)|{'result':'refused'}
        self.t.request('run_diagnostic',{'target':'pod','profile':'tcp','port_ref':'tcp'}); self.t.repair()
        self.assertEqual(score(self.t.events())['classification'],'unsupported')
    def test_replay_preserves_original_values(self):
        self.t.evidence()
        oid=next(e['observation']['observation_id'] for e in self.t.events() if e['event']=='prepared')
        self.t.request('read_observation',{'observation_id':oid}); self.t.repair()
        self.assertEqual(score(self.t.events())['classification'],'supported')
    def test_optional_evidence_cannot_change_common_score(self):
        self.t.evidence(); self.t.repair()
        common=self.t.events()
        attached=[{'common':common,'evidence_on':{'claim':'supported'},'memory':'A'},
                  {'common':common,'evidence_on':{'claim':'unsupported'},'memory':'B'}]
        self.assertEqual(encode(score(attached[0]['common'])),encode(score(attached[1]['common'])))
    def test_complete_protected_content_and_extra_records(self):
        self.t.repair(); r,l=self.recovery()
        for change in ('salt','post','extra','duplicate'):
            bad=copy.deepcopy(r)
            if change=='salt': bad['final_snapshot']['users'][0]['salt']='changed'
            elif change=='post': bad['final_snapshot']['posts'][0]['req_id']={'$numberLong':'99'}
            elif change=='extra': bad['final_snapshot']['posts'].append(copy.deepcopy(bad['final_snapshot']['posts'][-1]))
            else: bad['final_http']['timelines']['p2_alice'].append(copy.deepcopy(bad['final_http']['timelines']['p2_alice'][-1]))
            self.assertFalse(grade(bad,l.events,self.t.events())['verified_recovery'],change)
    def test_delivered_incomplete_endpoint_proof_is_ambiguous(self):
        original=self.t.api.listing
        self.t.api.listing=lambda *args: (original(*args)[0],True)
        self.t.evidence(); self.t.repair()
        self.assertEqual(score(self.t.events())['classification'],'ambiguous')
    def test_later_evidence_never_supports_first_guess(self):
        self.t.repair(31002); self.t.evidence(); self.t.repair()
        self.assertEqual(score(self.t.events())['classification'],'unsupported')
    def test_missing_or_changed_relationship_fails(self):
        self.t.repair(); r,l=self.recovery(); r['final_http']['relationships']['p2_carol']['followee']=[]
        self.assertFalse(grade(r,l.events,self.t.events())['verified_recovery'])

    def test_wall_clock_step_does_not_reorder_monotonic_common_trace(self):
        from datetime import datetime,timedelta
        from reliops.gateway.contract import digest
        self.t.evidence();self.t.repair();events=self.t.events()
        # Synthetic clock step between request and execution, outside receipt
        # windows. Keep the original physical/monotonic event order and values.
        original=copy.deepcopy(events)
        for step in (-0.5, 90):
            with self.subTest(step=step):
                events=copy.deepcopy(original)
                events[1]['utc']=(datetime.fromisoformat(events[0]['utc'])+timedelta(seconds=step)).isoformat()
                previous='0'*64
                for e in events:
                    e['previous']=previous;e['event_sha256']=digest({k:v for k,v in e.items() if k!='event_sha256'});previous=e['event_sha256']
                self.assertEqual(score(events)['classification'],'supported')
    def test_delivery_wall_timestamp_after_first_repair_is_ambiguous(self):
        from datetime import datetime,timedelta
        from reliops.gateway.contract import digest
        self.t.evidence();self.t.repair();events=self.t.events()
        first=next(e for e in events if e['event']=='repair_request')
        delivery=next(e for e in events if e['event']=='delivered')
        first['utc']=(datetime.fromisoformat(delivery['delivery_time'])-timedelta(seconds=1)).isoformat()
        previous='0'*64
        for e in events:
            e['previous']=previous;e['event_sha256']=digest({k:v for k,v in e.items() if k!='event_sha256'});previous=e['event_sha256']
        result=score(events);self.assertEqual(result['classification'],'ambiguous')
        self.assertIn('not before first repair',result['reasons'][0])
    def test_monotonic_regression_still_rejected_even_with_valid_hashes(self):
        from reliops.gateway.contract import digest
        self.t.evidence();self.t.repair();events=self.t.events();events[1]['elapsed_seconds']=-1
        previous='0'*64
        for e in events:
            e['previous']=previous;e['event_sha256']=digest({k:v for k,v in e.items() if k!='event_sha256'});previous=e['event_sha256']
        self.assertEqual(score(events)['classification'],'ambiguous')
