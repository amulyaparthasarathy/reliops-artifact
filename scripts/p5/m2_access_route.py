"""Explicit management routing; archived access readers remain unchanged."""
import json
from pathlib import Path
import sys
from m2_recovery_contract import enabled


def closeout_states(plan):
    if enabled(plan):
        # Stop eligibility must not depend on an interrupted update readback or
        # its research-attribution verdict. Check only the durable exact intent.
        from m2_recovery_access import command
        from m12_plan import bound,need
        from reliops.experiments.m12_stage import Stage
        stage=Stage(plan['m12']['stage_ledger'])
        try:entries=[e for e in stage.events if e['event']=='m2_recovery_access_intent' and e['candidate']==plan['candidate']]
        finally:stage.close()
        issued=False
        for e in entries:
            i=json.loads(bound(e['intent']).read_bytes())
            need(i['authority']==plan['task_budget']['authority'] and i['command']==command(plan,i['new_cidr']),
                 'containment repair intent escaped scope')
            issued|=(Path(e['intent']['path']).parent/'DISPATCH.json').exists()
        return ('Starting','Updating') if issued else ('Starting',)
    from m2_doc_access import closeout_states as original
    return original(plan)


def run(plan,campaign,preflight=False):
    if enabled(plan):
        from m2_recovery_access import preflight as check,run as repair
        return (check if preflight else repair)(plan,campaign)
    if preflight:
        from m2_doc_update import preflight as reused
        from m2_doc_access import preflight as original
        reused(plan,campaign);return original(plan,campaign)
    from m2_doc_access import run as original
    return original(plan,campaign)


if __name__=='__main__':
    if len(sys.argv) not in (3,4) or (len(sys.argv)==4 and sys.argv[3]!='--preflight'):
        raise SystemExit('usage: m2_access_route.py PLAN CAMPAIGN [--preflight]')
    run(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]),len(sys.argv)==4)
