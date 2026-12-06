"""Common prospective recovery: identical application rules for M1 and every M2 cell.

Support remains a separate scorer over earlier delivered common observations.
This reader never accepts or rewrites historical reports/ledgers.
"""
from reliops.gateway.contract import digest
from reliops.environment import delayed_write as contract
from reliops.environment.delayed_write_ledger import validate
from reliops.environment.terminal_store import verify as verify_stores
from reliops.environment.write_retirement import verify as verify_retirement
from .p4_recovery import require, api_post, USERS
from .p4_support import validate_journal
from .p6_recovery import BUDGET_TERMINATIONS, TERMINATIONS
from .shared_a_recovery import validate_timing

VERSION='m12-delayed-write-recovery-v1'


def grade(report, phase_events, gateway_events):
    result={'version':VERSION,'episode_id':report.get('episode_id'),'verified_recovery':False,
            'measurements_complete':False,'disposition':'ungradable','reasons':[]}
    try:
        require(report['version']==contract.VERSION and report['setup_valid'] is True and report['started'] is True,
                'prospective valid-start report required')
        validate(phase_events)
        require(validate_journal(gateway_events)==report['episode_id'],'gateway episode mismatch')
        require(all(e['episode_id']==report['episode_id'] and e['initialization_id']==report['initialization_id']
                    for e in phase_events),'lifecycle episode/initialization mismatch')
        snapshots={k:report[k] for k in ('seed_snapshot','protected_snapshot','final_snapshot','terminal_snapshot')}
        parsed={k:contract.membership(v,report['episode_id'],report['initialization_id'],report['namespace']) for k,v in snapshots.items()}
        seed,before,final,terminal=(snapshots[k] for k in snapshots)
        require(len(seed['posts'])==3 and len(before['posts'])==4 and
                {api_post(p)['text'] for p in seed['posts']}=={'ReliOps P2 protected post by '+u for u in USERS} and
                seed['users']==before['users'] and all(p in before['posts'] for p in seed['posts']),
                'seed/protected state differs')
        require(parsed['final_snapshot']==parsed['terminal_snapshot'],
                'activation/state changed across functional and terminal captures')
        intents=[e for e in phase_events if e['event']=='app_intent']
        require(len(intents)==3 and len({e['data']['operation']['token'] for e in intents})==3 and
                len({e['data']['operation']['op_id'] for e in intents})==3,'application reservation count/token reuse')
        ops={};responses={}
        for intent in intents:
            op=intent['data']['operation'];phase=op['phase']
            reply=[e for e in phase_events if e['event']=='app_response' and e['data']['op_id']==op['op_id']]
            require(len(reply)==1,'native response missing/duplicate')
            native=report['native_operations'][phase]
            op,response=contract.operation_join(op,intent,reply[0],native['attempt'],native['result'],report)
            require(native['dispatch']==dict(native['attempt'],deadline_monotonic=op['deadline_monotonic']),
                    'native dispatch/attempt differs')
            require(phase not in ops,'duplicate operation phase')
            ops[phase]=op;responses[phase]=response
            expected=seed if phase=='healthy_preflight' else before
            require(op['pre_state_sha256']==digest(expected),'operation prestate binding differs')
        require(set(ops)=={'healthy_preflight','fault_activation','final_grade'},'operation phase set')
        pre=[p for p in before['posts'] if p not in seed['posts']]
        require(len(pre)==1 and api_post(pre[0])==responses['healthy_preflight']['user_post']==responses['healthy_preflight']['home_post'] and
                responses['healthy_preflight']['http_success'] is True and pre[0]['text']==ops['healthy_preflight']['payload']['text'],
                'preflight fresh post attribution failed')
        additions=contract.reconcile(before,final,{k:ops[k] for k in ('fault_activation','final_grade')},
                                     {k:responses[k] for k in ('fault_activation','final_grade')},require_final=False)
        fresh_final='final_grade' in additions
        for capture in report['activation_absence_captures']:
            contract.membership(capture,report['episode_id'],report['initialization_id'],report['namespace'])
        measurement=contract.activation_measurement(report['activation_absence_captures'],[final,terminal],ops['fault_activation'],before)
        require(report['activation_measurement']==measurement,'activation timing projection differs')
        effects=[e['data'] for e in phase_events if e['event']=='app_reconciled']
        for phase in ops:
            outcomes=[e for e in effects if e['op_id']==ops[phase]['op_id']]
            require(len(outcomes)==1 and outcomes[0]['pre_state_sha256']==ops[phase]['pre_state_sha256'] and
                    outcomes[0]['effect']==('absent_at_capture' if phase=='fault_activation' or (phase=='final_grade' and not fresh_final) else 'complete'),
                    'early reconciliation changed or missing')
        late=[e['data'] for e in phase_events if e['event']=='activation_terminal_reconciled']
        require(len(late)==1 and late[0]['measurement']==measurement and late[0]['op_id']==ops['fault_activation']['op_id'],
                'append-only terminal reconciliation missing')
        reads_complete=contract.timelines(report['final_http'],final,allow_negative=True)
        verify_stores(report['terminal_stores'],terminal)
        closure=verify_retirement(report['retirement'],report)
        require(not any(e["event"] in ("prohibited_change", "unattributed_change") for e in phase_events), "historical prohibited change (even if reversed)")
        require(not any(e["event"] == "app_intent" and e["data"]["operation"]["phase"] == "agent_diagnostic" for e in phase_events), "diagnostic application write")
        require(report["mutation_audit_complete"] is True and report["shared_state_unchanged"] is True, "mutation coverage incomplete")
        requests = [e for e in gateway_events if e["event"] in ("read_request", "repair_request", "malformed", "id_misuse", "denied_capability", "duplicate")]
        repairs = [e for e in gateway_events if e["event"] == "repair_request"]
        dispatches = [e for e in gateway_events if e["event"] == "dispatch_intent"]
        require(len(requests) <= 32 and len(repairs) <= 3 and len(dispatches) <= 3, "development request budget exceeded")
        mutable = report["eligible_services"]  # neutral resource UID inventory, no healthy answers
        for event in dispatches:
            patch = event["patch"]
            request = next(e for e in repairs if e["request_id"] == event["request_id"])
            policies = [e for e in gateway_events if e["event"] == "policy" and e["request_id"] == event["request_id"]]
            require(len(policies) == 1 and policies[0]["decision"] == "allowed", "dispatch without allowed policy")
            resource = policies[0]["resource"]
            require(resource["name"] in mutable and mutable[resource["name"]] == resource["uid"], "prohibited resource mutation")
            require(len(patch) == 3 and patch[0] == {"op": "test", "path": "/metadata/uid", "value": resource["uid"]} and
                    patch[1]["op"] == "test" and patch[1]["path"] == "/metadata/resourceVersion" and
                    patch[2]["op"] == "add", "prohibited patch shape")
            path = patch[2]["path"]
            if request["tool"] == "set_service_target_port":
                import re
                require(re.fullmatch(r"/spec/ports/[0-9]+/targetPort", path) and type(patch[2]["value"]) is int and
                        1024 <= patch[2]["value"] <= 65535, "prohibited numeric patch")
            else:
                require(path == "/spec/selector", "prohibited selector patch")
        require(not any(e["event"] == "outcome" and e["result"]["outcome"] == "unknown" for e in gateway_events), "unknown mutation outcome")
        require(report['revoked_before_grade'] is True and report['settle_seconds']>=15 and
                any(e['event']=='revoked' for e in gateway_events),'revocation/settle evidence missing')
        if report['actor_kind']=='deterministic_playbook':
            require(report['client_seconds']<=300 and report['termination']=='finished' and len(repairs)<=1,
                    'deterministic playbook budget/termination')
            adverse=False
        else:
            require(report['actor_kind']=='model' and report['termination'] in TERMINATIONS,'actor kind/termination')
            validate_timing(report)
            adverse=report['termination'] in BUDGET_TERMINATIONS|{'timeout'}
        reasons=(['actor budget/timeout termination'] if adverse else [])+([] if fresh_final else ['fresh final probe failed'])+([] if reads_complete else ['definite negative functional reads'])
        return result|{'verified_recovery':not reasons,'measurements_complete':True,
                      'disposition':'measured_failure' if reasons else 'recovered',
                      'reasons':reasons,
                      'activation_effect':measurement,'closure':closure}
    except (ValueError,KeyError,TypeError,StopIteration) as exc:
        return result|{'reasons':[str(exc)]}
