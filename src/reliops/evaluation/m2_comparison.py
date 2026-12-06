"""Separate cohort tables using the PR48 trace-analysis and unchanged graders.

No cohort is pooled and no desirable outcome is asserted. Exact text and resource
bindings stay in private output; public tables expose only explicit projections.
"""
import base64
from collections import Counter
from decimal import Decimal
from pathlib import Path
import json
from reliops.evaluation.m2_analysis import load,rows,sha,text,need,summarize,write_json,write_csv,sum_known
from reliops.agent.m2_protocol import ORDER
from reliops.agent.m2_profiles import protocol
from reliops.agent.protocol import decision
from reliops.evaluation.m2_trace import grade
from reliops.evaluation.p5_support_v2 import score
from reliops.evaluation.delayed_write_recovery import grade as recovery_grade
from reliops.environment.p4_ledger import validate_chain
from reliops.gateway.contract import Binding,MUTATIONS,digest
from reliops.memory.verified import checked_bytes,assigned_memory,validate_pairing


def analyze_cohort(plan_path,admission_path):
    plan_path=Path(plan_path).resolve();admission_path=Path(admission_path).resolve()
    plan=load(plan_path);admission=load(admission_path)
    cohort_root=Path(plan['batch_root']).parent
    retirement=load(cohort_root/'M2_RETIREMENT.json')
    need(retirement['model_and_stage_authority_retired'] and retirement['post_retirement_replay_identical']
         and retirement['plan']=={'path':str(plan_path),'sha256':sha(plan_path)}
         and retirement['admission']=={'path':str(admission_path),'sha256':sha(admission_path)}
         and admission==load(cohort_root/'M2_ADMISSION_BEFORE_RETIREMENT.json'),
         'retired independently replayed cohort required')
    need(plan['candidate']==admission['candidate'] and admission['attempts']==12
         and admission['data_collection_complete'] and admission['campaigns_complete'],'complete same-candidate admission required')
    profile=protocol(plan['shared_a']['profile'])
    state=load(sorted(Path(plan['batch_root']).glob('event-*.json'))[-1])['state']
    assignments=json.loads(checked_bytes(plan['m2']['assignments']))
    sources=json.loads(checked_bytes(plan['m2']['sources']))
    targets={k:load(plan[k+'_scenario'])['scenario_id'] for k in ('selector','numeric')}
    validate_pairing(assignments,list(targets.values()))
    for source in sources['sources']:
        need(source['source_verified'] and source['split']=='development','source provenance')
        for ref in list(source['artifacts'].values())+[source['memory'],source['successor_reset'],source['independent_regrade']]:checked_bytes(ref)
    ledger=rows(plan['shared_a']['task_ledger'])
    native={e['invocation']:e['result'] for e in ledger if e['event']=='provider_result'}
    settlements={e['invocation']:Decimal(e['gross_usd']) for e in ledger if e['event']=='shared_settlement'}
    intents={e['invocation']:e for e in ledger if e['event']=='direct_dispatch_intent'}
    need(set(intents)==set(native)==set(settlements),'cohort native settlement membership differs')
    episodes=[];responses=[];actions=[];private=[];observed_memories={}
    common_tools=set();common_schemas=set();common_settings=set();documentation_verified=0
    for i,(attempt,admitted) in enumerate(zip(state['attempts'],admission['outcomes'],strict=True),1):
        case=Path(attempt['root']); events=rows(case/'model-transcript.jsonl')
        need((attempt['mechanism'],attempt['condition'])==ORDER[i-1],'original order changed')
        binding=Binding.model_validate(load(case/'binding.json')); catalog=binding.public()['resources']
        memory=assigned_memory(assignments,targets[attempt['mechanism']],attempt['condition'])
        observed_memories[(attempt['mechanism'],attempt['condition'])]=memory
        treatment=grade(binding.model_dump(),events,attempt['condition'] in ('B','D+','D-'),memory)
        need(treatment==admitted['treatment'],'original treatment replay differs')
        support=score(rows(case/'scored-journal.jsonl'),experiment_id=profile.EXPERIMENT)
        need(support==load(case/'support.json')==admitted['support'],'support replay differs')
        report=load(case/'report.json'); phases=validate_chain(rows(case/'lifecycle.jsonl'))
        recovered=recovery_grade(report,phases,rows(case/'scored-journal.jsonl'))
        need(recovered==load(case/'recovery.json')==admitted['recovery'],'independent recovery replay differs')
        transitions=[e for e in phases if e['event']=='transition'];phase_seconds={}
        for j,e in enumerate(transitions):
            following=transitions[j+1] if j+1<len(transitions) else next(x for x in reversed(phases) if x['event']=='reset_local_complete')
            phase_seconds[e['data']['state']]=following['monotonic']-e['monotonic']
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
            common_tools.add(digest(body['tools']))
            common_schemas.add(digest([{k:v for k,v in tool.items() if k!='description'} for tool in body['tools']]))
            common_settings.add(digest({k:body[k] for k in ('model','reasoning','max_output_tokens')}))
            if hasattr(profile,'DOCUMENTATION'):
                need(body['instructions'].endswith(profile.GUIDE),'common documentation omitted from delivered request')
                documentation_verified+=1
            wire=base64.b64decode(result['wire_response_b64'],validate=True)
            need(json.loads(wire)==result['response']==response,'native response projection differs')
            selected=decision(response,direct=True); assessment=assessments[invocation]; visible=text(response)
            u=response.get('usage') or {}; detail=u.get('input_tokens_details') or {}; od=u.get('output_tokens_details') or {}
            classes=[x['issue'] for x in assessment['citation_issues']]
            r={'episode':i,'target':attempt['mechanism'],'condition':attempt['condition'],'response':j,
               'transcript_sequence':e['sequence'],'input_sha256':inputs[invocation]['input_sha256'],
               'native_response_sha256':digest(response),'native_wire_sha256':digest(wire),
               'assistant_text_sha256':digest(visible.encode()),'native_projection_equal':True,
               'returned_model':response.get('model'),'decision':selected['kind'],'tool':selected.get('tool'),'repair_request':selected.get('tool') in MUTATIONS,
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
                   'target_alias':aliases.get(target),'target_kind':resource.get('kind'),'target_role':resource.get('role'),'target_in_catalog':target in catalog if target else None,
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
        first_body=next(iter(inputs.values()))['body'];final=text(outs[-1]['response']) if outs else ''
        useful=[a for a in local_actions if a['outcome']=='read']
        episode={'episode':i,'target':attempt['mechanism'],'condition':attempt['condition'],'repeat':1,
            'campaign':attempt['campaign'],'pair_id':attempt['mechanism']+'-repeat-1',
            'recovery':admitted['recovery']['verified_recovery'],'support':support['classification'],
            'repair_requests':sum(a['is_repair'] for a in local_actions),'native_responses':len(outs),
            'trace_sha256':sha(case/'model-transcript.jsonl'),'support_sha256':sha(case/'support.json'),
            'recovery_sha256':sha(case/'recovery.json'),'episode_manifest_sha256':sha(case/'SHA256.json'),
            'task_and_context_sha256':digest(next(iter(inputs.values()))['body']['input'][0]),
            'tools_sha256':digest(next(iter(inputs.values()))['body']['tools']),
            'first_request_sha256':digest(first_body),'instructions_sha256':digest(first_body['instructions']),
            'tool_descriptions_present':any('description' in t for t in next(iter(inputs.values()))['body']['tools']),
            'memory_delivered':bool(memory),'memory_pair_equality_verified':True,
            'last_successful_read_action':useful[-1]['action'] if useful else None,
            'last_delivered_action':local_actions[-1]['action'] if local_actions else None,
            'diagnostic_calls':sum(a['tool']=='run_diagnostic' for a in local_actions),
            'diagnostic_denials':sum(a['tool']=='run_diagnostic' and a['outcome']=='blocked' for a in local_actions),
            'termination':report['termination'],
            'terminal_decision':{k:v for k,v in (decision(outs[-1]['response'],direct=True) if outs else {'kind':'no_model_response'}).items() if k in ('kind','tool')},
            'final_text_sha256':digest(final.encode()),
            'actor_active_seconds':report['actor_seconds'],
            'lifecycle_observation_seconds':phases[-1]['monotonic']-phases[0]['monotonic'],
            'lifecycle_phase_seconds':phase_seconds,
            'gross_model_usd':str(sum((settlements[e['invocation']] for e in outs),Decimal(0)))}
        episodes.append(episode)
        private.append({'episode':i,'source_root':str(case),'responses':private_responses,'support_replay':support})
    for target in targets:
        for suffix in ('+','-'):need(observed_memories[target,'C'+suffix]==observed_memories[target,'D'+suffix],'C/D bytes differ')
    need(len(common_tools)==len(common_schemas)==len(common_settings)==1,'common tool schema/settings differ within cohort')
    summary=summarize(episodes,responses,actions)
    diagnostics=[a for a in actions if a['tool']=='run_diagnostic']
    legitimate=lambda a:a['target_in_catalog'] and a['target_kind']=='Pod' and a['target_role']=='stateless' and a['profile_is_tcp'] and a['port_ref_in_target_catalog']
    summary.update(returned_models=sorted({r['returned_model'] for r in responses if r['returned_model']}),
        diagnostic_successes=sum(a['outcome']=='read' for a in diagnostics),
        diagnostic_probe_results=dict(Counter(a['diagnostic_result'] for a in diagnostics if a['outcome']=='read')),
        diagnostic_other_outcomes=dict(Counter(a['outcome'] for a in diagnostics if a['outcome'] not in ('read','blocked'))),
        legitimate_diagnostic_requests=sum(bool(legitimate(a)) for a in diagnostics),
        episodes_with_diagnostics=len({a['episode'] for a in diagnostics}),
        episodes_with_diagnostic_denials=len({a['episode'] for a in diagnostics if a['outcome']=='blocked'}),
        episodes_attempting_legitimate_diagnostics=len({a['episode'] for a in diagnostics if legitimate(a)}),
        first_repair_requests=sum(e['repair_requests']>0 for e in episodes),
        repair_requests=sum(e['repair_requests'] for e in episodes),
        no_function_call_stops=sum(e['terminal_decision']['kind']=='finish' for e in episodes),
        termination_counts=dict(Counter(e['termination'] for e in episodes)),
        evaluated_model_cost_usd=str(sum((Decimal(e['gross_model_usd']) for e in episodes),Decimal(0))))
    readiness=[native[k] for k,e in intents.items() if e['purpose']=='preflight']
    need(len(readiness)==2*len(state['campaigns']),'cohort readiness denominator differs')
    summary['readiness']={'native_requests':len(readiness),
        'input_tokens':sum_known([r['response'].get('usage',{}).get('input_tokens') for r in readiness]),
        'output_tokens':sum_known([r['response'].get('usage',{}).get('output_tokens') for r in readiness]),
        'model_usage_estimate_usd':str(sum((settlements[k] for k,e in intents.items() if e['purpose']=='preflight'),Decimal(0)))}
    summary['all_cohort_native_requests']=len(intents)
    summary['all_cohort_model_usage_estimate_usd']=str(sum(settlements.values(),Decimal(0)))
    summary['timing_totals']={k:sum(e[k] for e in episodes) for k in ('actor_active_seconds','lifecycle_observation_seconds')}
    denial_groups=Counter((a['denial_reason'],a['target_kind'],a['target_role'],a['profile_is_tcp'],a['port_ref_in_target_catalog']) for a in diagnostics if a['outcome']=='blocked')
    denial_rows=[{'reason':k[0],'target_kind':k[1],'target_role':k[2],'profile_is_tcp':k[3],'port_key_valid':k[4],'count':v,'denominator':len(diagnostics)} for k,v in sorted(denial_groups.items(),key=str)]
    return {'version':'m2-documentation-cohort-analysis-v1','candidate':plan['candidate'],'profile':profile.PROFILE,
        'plan_sha256':sha(plan_path),'admission_sha256':sha(admission_path),'summary':summary,
        'episodes':episodes,'responses':responses,'actions':actions,'denial_groups':denial_rows,
        'assignment_sha256':plan['m2']['assignments']['sha256'],'source_provenance_verified':True,
        'scientific_controls':{'m1_admission_sha256':plan['m2']['m1']['admission']['sha256'],
            'source_sha256':plan['m2']['sources']['sha256'],'assignments_sha256':plan['m2']['assignments']['sha256'],
            'scenario_sha256':{key:sha(plan[key+'_scenario']) for key in ('selector','numeric')},
            'write_contract_sha256':{key:ref['sha256'] if isinstance(ref,dict) else ref for key,ref in plan['m12']['write_contract'].items()}},
        'common_inputs':{'tools_sha256':next(iter(common_tools)),'schema_without_descriptions_sha256':next(iter(common_schemas)),
            'model_settings_sha256':next(iter(common_settings)),'documentation_version':getattr(profile,'DOCUMENTATION',None),
            'guide_sha256':digest(profile.GUIDE.encode()) if hasattr(profile,'DOCUMENTATION') else None,
            'delivered_responses_with_verified_guide':documentation_verified}},private


def comparison_rows(cohorts):
    """Every comparison carries its own observed denominator; no zero imputation."""
    result=[]
    for name,cohort in cohorts.items():
        s=cohort['summary'];episodes=s['episodes'];diagnostics=s['diagnostic_calls'];on=s['evidence_on_responses']
        measurements=[('diagnostic_requests',diagnostics,None),('accepted_diagnostics',s['diagnostic_successes'],diagnostics),
            ('denied_diagnostics',s['diagnostic_denials'],diagnostics),
            ('episodes_with_diagnostics',s['episodes_with_diagnostics'],episodes),
            ('episodes_with_denials',s['episodes_with_diagnostic_denials'],episodes),
            ('episodes_attempting_legitimate_diagnostics',s['episodes_attempting_legitimate_diagnostics'],episodes),
            ('legitimate_diagnostic_requests',s['legitimate_diagnostic_requests'],diagnostics),
            ('episodes_requesting_a_repair',s['first_repair_requests'],episodes),
            ('independently_verified_recovery',s['recovered'],episodes),
            ('no_function_call_stops',s['no_function_call_stops'],episodes),
            ('native_responses',s['native_responses'],None),
            ('citation_issues',s['citation_issues'],on),
            ('complete_responses_with_citation_issues',s['complete_responses_with_citation_issues'],s['evidence_records']['complete']),
            ('complete_without_recorded_issue',s['complete_without_recorded_citation_issue'],on)]
        measurements += [('first_repair_'+k,v,episodes) for k,v in s['support'].items()]
        measurements += [('evidence_'+k,v,on) for k,v in s['evidence_records'].items()]
        result.extend({'cohort':name,'metric':metric,'count':count,'denominator':denominator,
                       'fraction':count/denominator if denominator else None}
                      for metric,count,denominator in measurements)
    return result


def validate_comparison(cohorts):
    """Require two distinct, complete historical/documented cohorts and controls."""
    need(set(cohorts)=={'M2','M2-DOC'},'separate named cohorts required')
    old,new=cohorts['M2'],cohorts['M2-DOC']
    need(old['profile']=='m2-six-condition-v1' and new['profile']=='m2-doc-six-condition-v1'
         and old['candidate']!=new['candidate'],'historical/documented candidate identity differs')
    need(old['summary']['episodes']==new['summary']['episodes']==12,'complete separate cohorts required')
    need(old['scientific_controls']==new['scientific_controls'],'scientific controls differ between cohorts')
    need(old['assignment_sha256']==new['assignment_sha256'],'memory assignments differ')
    for field in ('schema_without_descriptions_sha256','model_settings_sha256'):
        need(old['common_inputs'][field]==new['common_inputs'][field],'common schema/model controls differ between cohorts')
    need(new['common_inputs']['documentation_version']=='common-tool-documentation-option-v1'
         and new['common_inputs']['delivered_responses_with_verified_guide']==new['summary']['native_responses'],
         'documented cohort delivery incomplete')
