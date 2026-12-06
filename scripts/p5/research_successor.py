"""Explicit engineering successor admission; never score-based automatic retry."""
import json,pathlib,time
import readiness_policy as p
from operational_handoff import bound


def verify(plan,previous,record):
    old_path=bound(record,'plan');old=json.loads(old_path.read_bytes())
    p.need(str(old_path)==previous['plan'] and p.sha(old_path.read_bytes())==previous['plan_sha256'] and
           record['classification']=='trusted_development_defect','shared engineering predecessor')
    failure=bound(record,'failure_evidence');q=json.loads(bound(record,'qualification').read_bytes())
    p.need(q['passed'] is True and q['previous_candidate']==old['candidate'] and
           q['candidate']==plan['candidate'] and plan['candidate']!=old['candidate'] and
           q['hypothesis']==record['hypothesis'] and q['regression'] and
           q['failure_sha256']==p.sha(failure.read_bytes()) and q['no_research_or_safety_exception'] is True,
           'shared successor qualification')
    evidence=json.loads(bound(q,'technical_evidence').read_bytes())
    p.need(evidence['reproduced'] is True and evidence['previous_candidate']==old['candidate'] and
           evidence['failure_sha256']==p.sha(failure.read_bytes()) and evidence['implementation_boundary'] and
           evidence['original_outcome_preserved'] is True,'shared reproducible defect required')
    from reliops.agent.shared_a_accounting import SharedLedger
    ledger=SharedLedger(old['shared_a']['task_ledger'])
    try:
        p.need(any(e['event']=='shared_stop' for e in ledger.events) and not ledger.pending() and
               not any(e['event']=='shared_complete' for e in ledger.events),'shared predecessor not retired')
        # Earlier valid/adverse outcomes remain intact. A distinct matched batch
        # requires the reproduced implementation defect above, never its score.
    finally:ledger.close()
    from task_budget import state
    s,_=state(plan)
    p.need(all(x['campaign'] in s['settlements'] for x in s['starts']), 'shared successor needs verified shutdown')
    p.need(all((x.get('replacement_record') or {}).get('hypothesis')!=record['hypothesis'] for x in s['activations']),
           'repeated engineering hypothesis')
    from managed_lifecycle import handoff
    h=handoff(plan)[1]
    p.need(h['eligible'] and time.time()>=h['earliest_successor_entry'] and
           h['prior_startups']==plan['task_budget']['prior_startups']+len(s['starts']),'shared successor fresh reentry')
