"""Descriptive saved-trace tables. Reuses frozen treatment and support graders.

No execution authority, credentials, provider clients or cloud APIs are consumed.
Public rows are explicit projections; exact inputs/text stay in private output.
"""
import base64
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path

from reliops.agent.m2_protocol import ORDER
from reliops.agent.protocol import decision
from reliops.agent.common_tool_docs import preview_request
from reliops.evaluation.m2_trace import grade
from reliops.evaluation.p5_support_v2 import score
from reliops.evaluation.delayed_write_recovery import grade as recovery_grade
from reliops.environment.p4_ledger import validate_chain
from reliops.gateway.contract import Binding, MUTATIONS, digest
from reliops.memory.verified import checked_bytes, assigned_memory, validate_pairing

INVENTORY_SHA = '7e0c36804be533dfbda19a3fdf8044f7a45f53624855cb045fafa00733d714fd'
ADMISSION_SHA = '5776acf057a7b264a57b74170be7ab821892d8de5c9374f31f47e47da908142b'
RETIREMENT_SHA = '23181619ca2b8a25e631acf245cfa65a49c63c8fa2164818a46427276d88ebaa'
RESULTS_SHA = '9c02e77de416334d4d6ee74e6c6c1f799b819ba9e1c918889eb118af97b4b4b6'


def need(value, message):
    if not value:
        raise ValueError(message)


def load(path):
    return json.loads(Path(path).read_bytes())


def rows(path):
    return [json.loads(x) for x in Path(path).read_bytes().splitlines()]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def text(response):
    return '\n'.join(p['text'] for x in response['output'] if x.get('type') == 'message'
                     for p in x.get('content', []) if p.get('type') == 'output_text')


def sum_known(values):
    """An absent measurement never becomes a zero total."""
    return None if any(v is None for v in values) else sum(values)


def validate_cells(episodes):
    need(len(episodes) == 12, 'twelve cells required')
    need([(e['target'], e['condition']) for e in episodes] == list(ORDER), 'missing/duplicated/reordered pairing')
    need(all(type(e['recovery']) is bool and e['support'] in ('supported','unsupported','ambiguous','no_request')
             for e in episodes), 'missing outcome')
    need(all((e['support'] == 'no_request') == (e['repair_requests'] == 0) for e in episodes), 'repair denominator')


def summarize(episodes, responses, actions):
    validate_cells(episodes)
    need(len({(r['episode'],r['response']) for r in responses}) == len(responses), 'duplicated response')
    need(len(responses) == sum(e['native_responses'] for e in episodes), 'lost responses')
    for e in episodes:
        rr=[r for r in responses if r['episode']==e['episode']]
        need([r['response'] for r in rr]==list(range(1,e['native_responses']+1)), 'response pairing')
    on=[r for r in responses if r['evidence_on']]
    complete=[r for r in on if r['evidence_status']=='complete']
    return {
        'episodes':len(episodes), 'recovered':sum(e['recovery'] for e in episodes),
        'support':{
            k:sum(e['support']==k for e in episodes) for k in ('supported','unsupported','ambiguous','no_request')},
        'native_responses':len(responses), 'evidence_on_responses':len(on),
        'evidence_records':{k:sum(r['evidence_status']==k for r in on) for k in ('complete','missing','malformed')},
        'citation_issues':sum(r['citation_issue_count'] for r in on),
        'complete_responses_with_citation_issues':sum(r['citation_issue_count']>0 for r in complete),
        'complete_without_recorded_citation_issue':sum(r['citation_issue_count']==0 for r in complete),
        'citation_issue_classes':dict(sum((Counter(r['citation_issue_classes']) for r in on),Counter())),
        'evidence_on_repair_responses':sum(r['repair_request'] for r in on),
        'pre_repair_completeness':None if not any(r['repair_request'] for r in on) else
             sum(r['pre_repair_check_complete'] for r in on)/sum(r['repair_request'] for r in on),
        'diagnostic_calls':sum(a['tool']=='run_diagnostic' for a in actions),
        'diagnostic_denials':sum(a['tool']=='run_diagnostic' and a['outcome']=='blocked' for a in actions),
        'usage':{k:sum_known([r[k] for r in responses]) for k in
                 ('input_tokens','output_tokens','cached_input_tokens','cache_write_tokens','reasoning_output_tokens','native_latency_seconds')},
        'evidence_specific_provider_tokens':None, 'causal_latency_overhead':None,
    }


def analyze(root, results_path, annotations_path):
    root=Path(root); ack=root/'ack-20261124'
    need(sha(results_path)==RESULTS_SHA, 'published milestone changed')
    need(sha(ack/'FINAL_EVIDENCE_INVENTORY.json')==INVENTORY_SHA, 'terminal inventory changed')
    inventory=load(ack/'FINAL_EVIDENCE_INVENTORY.json')['files']
    for name, ref in inventory.items():
        p=Path(name)
        need(not p.is_symlink() and p.stat().st_size==ref['bytes'] and sha(p)==ref['sha256'], 'sealed file changed: '+name)
    need(sha(root/'run-04/M2_ADMISSION.json')==ADMISSION_SHA, 'admission changed')
    need(sha(root/'run-04/M2_RETIREMENT.json')==RETIREMENT_SHA, 'retirement changed')
    plan_path=ack/'prestartup-successor-02/production-02/PLAN.json'; plan=load(plan_path)
    milestone=load(results_path); admission=load(root/'run-04/M2_ADMISSION.json')
    need(plan['candidate']==admission['candidate']==milestone['candidate'],'candidate mismatch')
    state=load(sorted(Path(plan['batch_root']).glob('event-*.json'))[-1])['state']
    assignments=json.loads(checked_bytes(plan['m2']['assignments']))
    sources=json.loads(checked_bytes(plan['m2']['sources']))
    checked_bytes(plan['m2']['m1']['admission']); checked_bytes(plan['m2']['compatibility'])
    targets={'selector':'m1-dev-selector-002','numeric':'m1-dev-numeric-002'}
    validate_pairing(assignments,list(targets.values()))
    for source in sources['sources']:
        need(source['source_verified'] and source['split']=='development','source not verified development')
        for ref in list(source['artifacts'].values())+[source['memory'],source['successor_reset'],source['independent_regrade']]:
            checked_bytes(ref)
    for assignment in assignments:
        checked_bytes(assignment['source_provenance'])
        need(any(s['source_id']==assignment['source_id'] and s['memory']==assignment['memory']
                 for s in sources['sources']), 'assignment source provenance')
    interface_sources={}
    repo=Path(__file__).resolve().parents[3]
    for name in ('src/reliops/agent/protocol.py','src/reliops/agent/p7_protocol.py',
                 'src/reliops/agent/m2_protocol.py','src/reliops/agent/transcript.py',
                 'src/reliops/agent/p5_transcript.py','src/reliops/gateway/p5_context.py',
                 'src/reliops/gateway/engine.py','src/reliops/gateway/contract.py'):
        expected=plan['closure'][str(repo/name)]['sha256']
        need(sha(repo/name)==expected,'historical interface source changed: '+name)
        interface_sources[name]=expected
    native={e['invocation']:e['result'] for e in rows(plan['shared_a']['task_ledger']) if e['event']=='provider_result'}
    annotations=load(annotations_path)
    episodes=[]; responses=[]; actions=[]; private=[]; observed_memories={}
    for i,(attempt,published,admitted) in enumerate(zip(state['attempts'],milestone['outcomes'],admission['outcomes'],strict=True),1):
        case=Path(attempt['root']); events=rows(case/'model-transcript.jsonl')
        need((attempt['mechanism'],attempt['condition'])==ORDER[i-1],'original order changed')
        for filename,h in published['artifact_sha256'].items():need(sha(case/filename)==h,'episode artifact changed')
        binding=Binding.model_validate(load(case/'binding.json')); catalog=binding.public()['resources']
        memory=assigned_memory(assignments,targets[attempt['mechanism']],attempt['condition'])
        observed_memories[(attempt['mechanism'],attempt['condition'])]=memory
        treatment=grade(binding.model_dump(),events,attempt['condition'] in ('B','D+','D-'),memory)
        need(treatment==admitted['treatment'],'original treatment replay differs')
        support=score(rows(case/'scored-journal.jsonl'),experiment_id='m2-development-v1')
        need(support==load(case/'support.json')==admitted['support'],'support replay differs')
        report=load(case/'report.json'); phases=validate_chain(rows(case/'lifecycle.jsonl'))
        recovered=recovery_grade(report,phases,rows(case/'scored-journal.jsonl'))
        need(recovered==load(case/'recovery.json')==admitted['recovery'],'independent recovery replay differs')
        transitions=[e for e in phases if e['event']=='transition'];phase_seconds={}
        for j,e in enumerate(transitions):
            following=transitions[j+1] if j+1<len(transitions) else next(x for x in reversed(phases) if x['event']=='reset_local_complete')
            phase_seconds[e['data']['state']]=following['monotonic']-e['monotonic']
        need(phase_seconds==published['lifecycle_phase_seconds'],'lifecycle times differ')
        need(report['actor_seconds']==published['actor_active_seconds'],'actor times differ')
        need(report['setup_valid'] and recovered['measurements_complete'],'invalid setup/measurement')
        # Treatment replay above authenticates every full native history and receipt.
        inputs={e['invocation']:e for e in events if e['event']=='provider_input'}
        assessments={e['invocation']:e['assessment'] for e in events if e['event']=='m2_evidence'}
        requests={e['invocation']:e for e in events if e['event']=='gateway_request'}
        deliveries={e['invocation']:e for e in events if e['event']=='delivered'}
        outs=[e for e in events if e['event']=='model_output']
        private_responses=[]; local_actions=[]; aliases={}
        for j,e in enumerate(outs,1):
            invocation=e['invocation']; response=e['response']; body=inputs[invocation]['body']; result=native[invocation]
            wire=base64.b64decode(result['wire_response_b64'],validate=True)
            need(json.loads(wire)==result['response']==response,'native response projection differs')
            selected=decision(response,direct=True); assessment=assessments[invocation]; visible=text(response)
            u=response.get('usage') or {}; detail=u.get('input_tokens_details') or {}; od=u.get('output_tokens_details') or {}
            classes=[x['issue'] for x in assessment['citation_issues']]
            r={'episode':i,'target':attempt['mechanism'],'condition':attempt['condition'],'response':j,
               'transcript_sequence':e['sequence'],'input_sha256':inputs[invocation]['input_sha256'],
               'native_response_sha256':digest(response),'native_wire_sha256':digest(wire),
               'assistant_text_sha256':digest(visible.encode()),'native_projection_equal':True,
               'decision':selected['kind'],'tool':selected.get('tool'),'repair_request':selected.get('tool') in MUTATIONS,
               'evidence_on':treatment['evidence_on'],
               'evidence_status':assessment['status'] if treatment['evidence_on'] else 'not_applicable',
               'citation_issue_count':len(classes) if treatment['evidence_on'] else 0,'citation_issue_classes':classes,
               'citation_validation_applicable':treatment['evidence_on'] and assessment['status']=='complete',
               'malformed_class':('multiple_evidence_blocks' if visible.count('<evidence>')>1 else 'other_structural_failure')
                   if treatment['evidence_on'] and assessment['status']=='malformed' else None,
               'pre_repair_check_complete':assessment['pre_repair_check_complete'],
               'evidence_utf8_bytes':assessment['evidence_utf8_bytes'] if treatment['evidence_on'] else None,
               'input_tokens':u.get('input_tokens'),'output_tokens':u.get('output_tokens'),
               'cached_input_tokens':detail.get('cached_tokens'),'cache_write_tokens':detail.get('cache_write_tokens'),
               'reasoning_output_tokens':od.get('reasoning_tokens'),'native_latency_seconds':result.get('latency_seconds')}
            responses.append(r)
            payload=None
            if selected['kind']=='tool':
                req=requests[invocation]; delivered=deliveries[invocation]
                need(req['tool']==selected['tool'] and req['arguments']==selected['arguments'],'request dropped or changed')
                payload=json.loads(base64.b64decode(delivered['envelope']['payload_b64'],validate=True)); outcome=payload['result']
                args=req['arguments']; target=args.get('target'); resource=catalog.get(target,{})
                if target is not None and target not in aliases:aliases[target]='resource_'+str(len(aliases)+1)
                diagnostic=req['tool']=='run_diagnostic'
                a={'episode':i,'response':j,'action':len(local_actions)+1,'tool':req['tool'],
                   'request_sequence':req['sequence'],'delivered_sequence':delivered['sequence'],
                   'request_sha256':digest({'tool':req['tool'],'arguments':args}),
                   'observation_sha256':delivered['envelope']['sha256'],
                   'target_alias':aliases.get(target),'target_kind':resource.get('kind'),'target_in_catalog':target in catalog if target else None,
                   'profile_is_tcp':args.get('profile')=='tcp' if diagnostic else None,
                   'port_ref_in_target_catalog':args.get('port_ref') in resource.get('ports',{}) if 'port_ref' in args else None,
                   'outcome':outcome['outcome'],'denial_reason':outcome.get('reason') if outcome['outcome']=='blocked' else None,
                   'diagnostic_result':outcome.get('data',{}).get('result') if diagnostic else None,
                   'is_repair':req['tool'] in MUTATIONS}
                local_actions.append(a); actions.append(a)
            else:
                need(invocation not in requests,'unexpected dispatched request')
            private_responses.append({'response':j,'input':body,'native_response':response,'visible_text':visible,
                'assessment':assessment,'request':requests.get(invocation),'delivered_payload':payload})
        first_body=next(iter(inputs.values()))['body']
        proposed=preview_request(first_body['input'],treatment['evidence_on'],memory)
        final=text(outs[-1]['response']); annotation=annotations[str(i)]
        need(annotation['trace_sha256']==sha(case/'model-transcript.jsonl') and annotation['final_text_sha256']==digest(final),'annotation not bound')
        need(annotation['final_text_sha256']==published['final_text_sha256'],'published final text differs')
        useful=[a for a in local_actions if a['outcome']=='read']
        episode={'episode':i,'target':attempt['mechanism'],'condition':attempt['condition'],'repeat':1,
            'campaign':attempt['campaign'],'pair_id':attempt['mechanism']+'-repeat-1',
            'recovery':admitted['recovery']['verified_recovery'],'support':support['classification'],
            'repair_requests':sum(a['is_repair'] for a in local_actions),'native_responses':len(outs),
            'trace_sha256':sha(case/'model-transcript.jsonl'),'support_sha256':sha(case/'support.json'),
            'recovery_sha256':sha(case/'recovery.json'),'episode_manifest_sha256':sha(case/'SHA256.json'),
            'task_and_context_sha256':digest(next(iter(inputs.values()))['body']['input'][0]),
            'tools_sha256':digest(next(iter(inputs.values()))['body']['tools']),
            'historical_first_request_sha256':digest(first_body),'proposed_first_request_sha256':digest(proposed),
            'historical_instructions_sha256':digest(first_body['instructions']),
            'proposed_instructions_sha256':digest(proposed['instructions']),
            'proposed_tools_sha256':digest(proposed['tools']),
            'tool_descriptions_present':any('description' in t for t in next(iter(inputs.values()))['body']['tools']),
            'memory_delivered':bool(memory),'memory_pair_equality_verified':True,
            'last_successful_read_action':useful[-1]['action'] if useful else None,
            'last_delivered_action':local_actions[-1]['action'] if local_actions else None,
            'diagnostic_calls':sum(a['tool']=='run_diagnostic' for a in local_actions),
            'diagnostic_denials':sum(a['tool']=='run_diagnostic' and a['outcome']=='blocked' for a in local_actions),
            'termination':published['termination'],'terminal_decision':decision(outs[-1]['response'],direct=True),
            'actor_active_seconds':report['actor_seconds'],
            'lifecycle_observation_seconds':phases[-1]['monotonic']-phases[0]['monotonic'],
            'lifecycle_phase_seconds':phase_seconds,
            **{k:v for k,v in annotation.items() if k not in ('trace_sha256',)}}
        episodes.append(episode)
        private.append({'episode':i,'source_root':str(case),'responses':private_responses,'proposed_first_request':proposed,'support_replay':support})
    for target in targets:
        for suffix in ('+','-'):need(observed_memories[target,'C'+suffix]==observed_memories[target,'D'+suffix],'C/D bytes differ')
    summary=summarize(episodes,responses,actions)
    need(summary['support']=={'supported':0,'unsupported':1,'ambiguous':0,'no_request':11},'support totals')
    need(summary['evidence_records']=={'complete':33,'missing':7,'malformed':2} and summary['citation_issues']==9,'treatment totals')
    need(summary['complete_without_recorded_citation_issue']==25 and len(responses)==102,'response totals')
    return {'version':'m2-offline-analysis-v1','sealed_files_verified':len(inventory),'inventory_sha256':INVENTORY_SHA,
            'admission_sha256':ADMISSION_SHA,'retirement_sha256':RETIREMENT_SHA,'milestone_sha256':RESULTS_SHA,
            'annotations_sha256':sha(annotations_path),'candidate':plan['candidate'],'run_source':milestone['run_source_commit'],
            'historical_interface_source_sha256':interface_sources,'source_provenance_verified':True,'assignment_receipt_sha256':plan['m2']['assignments']['sha256'],
            'summary':summary,'episodes':episodes,'responses':responses,'actions':actions,
            'campaigns':milestone['campaigns'],'timing_totals':milestone['timing_totals'],
            'allocation_flow':{'candidates':milestone['candidates'],'unqualified_preparations':milestone['preserved_preparations'],
                               'stage':milestone['stage_consumption'],'historical_five':milestone['historical_five_outcomes']},
            'accounting':milestone['accounting']}, private, plan


def write_json(path,value):
    Path(path).write_text(json.dumps(value,indent=2,sort_keys=True,allow_nan=False)+'\n')


def write_csv(path, records):
    with Path(path).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(records[0]),lineterminator="\n"); w.writeheader()
        for row in records:
            w.writerow({k:json.dumps(v,sort_keys=True) if isinstance(v,(list,dict,bool)) or v is None else v for k,v in row.items()})
