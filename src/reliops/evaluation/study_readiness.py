"""Offline scientific-freeze inventory checks and conditional planning arithmetic.

Readiness is not execution authorization. No receipt is synthesized for a missing
scenario. Forecasts reuse the sealed assumptions, never query prices or billing.
"""
from decimal import Decimal
import json
from pathlib import Path

from reliops.evaluation.m2_analysis import load, sha, need
from reliops.memory.verified import checked_bytes
from reliops.gateway.contract import digest

CONDITIONS=('A','B','C+','C-','D+','D-')
CHOICES=('scope','primary_endpoint_hierarchy','acceptable_loss_margin','repeats','order',
         'paired_uncertainty','multiplicity','adjudication','missing_invalid_data','rerun_policy',
         'scenario_split_freeze','memory_assignment_freeze','prompts_tools_freeze','model_native_settings',
         'budgets','retrieval_disposition','external_comparator_disposition')
COMMON=('task','fixture','tools','permissions','model','native_settings','budgets','common_instructions','reset','scorers')


def check(manifest, inventory, base):
    """Return explicit gaps; schema/receipts/byte equality must all be present."""
    errors=[]
    def error(code,detail):errors.append({'code':code,'detail':detail})
    def receipt(ref,label):
        if not isinstance(ref,dict) or not ref.get('path') or not ref.get('sha256'):
            error('missing_receipt',label);return None
        p=Path(ref['path']);p=p if p.is_absolute() else Path(base)/p
        try:
            raw=checked_bytes({'path':str(p.resolve()),'sha256':ref['sha256']})
            return raw
        except (ValueError,OSError):error('receipt_changed_or_unavailable',label);return None
    ids=[s['scenario_id'] for s in inventory]
    if len(ids)!=len(set(ids)):error('duplicate_definition','scenario IDs must be unique')
    if tuple(manifest.get('conditions',()))!=CONDITIONS:error('condition_set','all six frozen conditions required')
    development={s['lineage_id'] for s in inventory if s['split']=='development'}
    held=[s for s in inventory if s['split']=='held_out']
    admitted_total=sum(s['admission_status']=='lab_admitted' for s in inventory)
    minimum=manifest.get('original_total_definition_range',[30,40])[0]
    if admitted_total<minimum:error('validated_definition_gap',f'{admitted_total} admitted / {minimum} minimum')
    target_count=manifest.get('held_out_target_count')
    if type(target_count) is not int or target_count<1:error('unresolved_scope','positive held-out count required')
    elif len(held)!=target_count:error('held_out_inventory_gap',f'{len(held)} actual entries / {target_count} required')
    entries=manifest.get('targets',[])
    if len({t.get('scenario_id') for t in entries})!=len(entries):error('duplicate_target','freeze target entries')
    if {t.get('scenario_id') for t in entries}!={s['scenario_id'] for s in held}:error('target_inventory_mismatch','freeze and CSV differ')
    for s in held:
        sid=s['scenario_id']
        if s['lineage_id'] in development:error('split_leakage',sid)
        if s['admission_status']!='lab_admitted':error('missing_admission',sid)
        t=next((t for t in entries if t.get('scenario_id')==sid),{})
        receipt(t.get('definition'),sid+':definition')
        receipt(t.get('admission'),sid+':admission')
        receipt(t.get('split_review'),sid+':split_review')
        receipt(t.get('reset'),sid+':reset/access denial')
        pair_bytes = []
        for relation,c,d in [('applicable','C+','D+'),('look_alike','C-','D-')]:
            assignment=t.get('assignments',{}).get(relation,{})
            provenance = receipt(assignment.get('source_provenance'),sid+':'+relation+':source provenance')
            receipt(assignment.get('causal_review'),sid+':'+relation+':causal review')
            if assignment.get('source_split')!='development':error('source_split',sid+':'+relation)
            if assignment.get('source_lineage')==s['lineage_id']:error('source_target_lineage_leakage',sid+':'+relation)
            cb=receipt(assignment.get(c),sid+':'+c);db=receipt(assignment.get(d),sid+':'+d)
            if cb is None or db is None or not cb or cb!=db:error('missing_or_unequal_cd_bytes',sid+':'+relation)
            if cb and cb == db:
                pair_bytes.append(cb)
            # Join the assigned bytes to the admitted source manifest by its source ID.
            # A scenario label and a matching pair of unverified C/D digests cannot do this.
            try:
                source_manifest = json.loads(provenance) if provenance else {}
                source_rows = source_manifest['sources']
                matches = [row for row in source_rows if row['source_id'] == assignment['source_id']]
                if len(matches) != 1:
                    raise ValueError('missing or duplicate source')
                source = matches[0]
                source_memory = receipt(source['memory'], sid+':'+relation+':originating memory')
                if (source['source_verified'] is not True or source['split'] != 'development'
                        or source['lineage'] not in development or source['lineage'] != assignment['source_lineage']
                        or not source_memory or source_memory != cb):
                    raise ValueError('source membership or delivered bytes differ')
                for key in ('successor_reset', 'independent_regrade'):
                    receipt(source.get(key), sid+':'+relation+':'+key)
            except (ValueError, KeyError, TypeError):
                error('unbound_source_definition', sid+':'+relation)
        if len(pair_bytes) == 2 and pair_bytes[0] == pair_bytes[1]:
            error('identical_applicable_and_look_alike', sid)
        shared=t.get('common_inputs',{})
        if set(shared)!=set(CONDITIONS):error('missing_common_conditions',sid)
        else:
            for k in COMMON:
                values=[shared[c].get(k) for c in CONDITIONS]
                if any(not isinstance(v,str) or len(v)!=64 for v in values) or len(set(values))!=1:
                    error('mismatched_common_inputs',sid+':'+k)
                    continue
                # The per-condition digests declare expected content. Read its bytes as well.
                for condition in CONDITIONS:
                    ref = t.get('common_input_artifacts', {}).get(condition, {}).get(k)
                    raw = receipt(ref, f'{sid}:{condition}:{k}')
                    if raw is None or not raw or ref['sha256'] != values[0]:
                        error('unverified_common_input', f'{sid}:{condition}:{k}')
    choices=manifest.get('choices',{})
    for key in CHOICES:
        if choices.get(key) is None or choices.get(key)=='':error('unresolved_choice',key)
    if choices.get('repeats') not in (2,3):error('repeat_count','original alternatives require 2 or 3; explicit revised contract otherwise')
    margin=choices.get('acceptable_loss_margin')
    if margin is not None and (isinstance(margin,bool) or not isinstance(margin,(int,float)) or not 0<margin<1):error('invalid_margin','must be prospectively justified, positive and below 1')
    if not entries:
        for code in ('missing_admission','missing_source_provenance','missing_cd_equality','missing_common_inputs'):
            error(code,'no held-out target receipts or delivered input identities exist')
    return {'version':'scientific-freeze-readiness-v1','scientifically_ready':not errors,'execution_authorized':False,
            'admitted_development_definitions':sum(s['split']=='development' and s['admission_status']=='lab_admitted' for s in inventory),
            'development_lineages':len(development),'held_out_entries':len(held),
            'admitted_held_out_targets':sum(s['admission_status']=='lab_admitted' for s in held),'gaps':errors}


def forecast(plan,analysis,evidence_root):
    # This is the existing offline forecast and task-ledger audit, with zero future
    # retired starts; no reinterpretation of stage limits for a new study.
    import sys
    root=Path(__file__).resolve().parents[3]
    sys.path.insert(0,str(root/'scripts/p5'))
    from task_budget import audit
    from operational_handoff import cumulative_forecast
    from reliops.agent.shared_a_policy import charge
    audited=audit(plan)
    current=cumulative_forecast(plan,audited['running_seconds'],remaining_startups=0)
    expected=analysis['accounting']['forecast_after_unused_reservation_retirement']
    need(current==expected,'forecast replay changed')
    ledgers=[Path(evidence_root)/'run-03/model.jsonl',Path(evidence_root)/'run-04/model.jsonl']
    stage=Decimal(0)
    for ledger in ledgers:
        events=[json.loads(x) for x in ledger.read_bytes().splitlines()]
        intents=[e['invocation'] for e in events if e['event']=='direct_dispatch_intent']
        settlements=[e for e in events if e['event']=='shared_settlement']
        need(len(intents)==len(set(intents))==len(settlements) and set(intents)=={e['invocation'] for e in settlements},'native holds/duplicates')
        stage+=sum((Decimal(e['gross_usd']) for e in settlements),Decimal(0))
    cumulative=Decimal(plan['m12']['prior_model_commitment_usd'])+stage
    need(cumulative==Decimal(analysis['accounting']['cumulative_model_usd']),'model commitments changed')
    prices=load(plan['shared_a']['price_inventory'])
    need(digest(prices)==plan['shared_a']['price_sha256'],'price basis changed')
    per_request=charge(prices)
    assumptions=analysis['accounting']['planning_assumptions']
    full_start=Decimal(str(assumptions['nodes']))*Decimal(str(assumptions['node_hour_usd']))*Decimal('2.5')*Decimal(str(assumptions['multiplier']))
    running=Decimal(str(analysis['accounting']['stage_new_running_seconds']))/3600
    # Recorded first campaign anchor to last successful audit, not actor duration.
    from datetime import datetime
    campaigns=analysis['campaigns']
    anchor=load(Path(plan['campaign_paths'][0])/'clock-anchor.json')
    span_seconds=(datetime.fromisoformat(campaigns[-1]['audit_rounds'][-1]['evaluated_utc']).timestamp()-anchor['wall'])
    need(abs(span_seconds-14806.222317)<0.001,'campaign span changed')
    options=[]
    for episodes,repeats in [(240,2),(360,3)]:
        campaigns_count=episodes//4 # conditional observed rate, not guaranteed capacity
        requests=episodes*32+campaigns_count*2
        future_model=per_request*requests
        options.append({'name':f'original-20-target-{repeats}-repeat','held_out_targets':20,'repeats':repeats,'conditions':6,
            'episodes':episodes,'candidate_scenario_ids':[],'admitted_held_out_targets':0,
            'additional_definitions_required':[26,36],'minimum_passing_admission_cycles':[78,108],
            'assignment_entries_required':40,'conditional_main_campaigns':campaigns_count,
            'main_startup_reservations':campaigns_count,'normal_hours_reserved':campaigns_count*2,
            'fallback_hours_reserved':campaigns_count*.5,'evaluated_request_slots':episodes*32,
            'readiness_request_slots':campaigns_count*2,'total_main_request_slots':requests,
            'conditional_observed_running_hours':float(running*Decimal(episodes)/12),
            'conditional_campaign_to_audit_hours':span_seconds/3600*episodes/12})
        options[-1].update(
            future_main_azure_reservation_usd=str(full_start*campaigns_count),
            azure_with_main_reservations_usd=str(Decimal(str(current['aggregate_bound_usd']))+full_start*campaigns_count),
            model_with_all_future_request_reservations_usd=str(cumulative+future_model),
            conditional_model_usage_estimate_usd=str(Decimal('0.24531925')*Decimal(episodes)/12),
            additional_admission_campaigns_at_observed_six_cycles=[13,18],
            additional_documentation_control_episodes=12,additional_documentation_control_campaigns=3,
            explicit_engineering_failure_startup_reserve=2,
            total_plan_startup_slots=[campaigns_count+18,campaigns_count+23],
            complete_plan_readiness_slots=[2*(campaigns_count+18),2*(campaigns_count+23)],
            complete_plan_native_slots=[episodes*32+384+2*(campaigns_count+18),episodes*32+384+2*(campaigns_count+23)],
            listed_components_azure_with_reservations_usd=[str(Decimal(str(current['aggregate_bound_usd']))+full_start*(campaigns_count+n)) for n in (18,23)],
            listed_components_model_maximum_usd=[str(cumulative+per_request*(episodes*32+384+2*(campaigns_count+n))) for n in (18,23)],
            observed_compute_only_azure_projection_usd=str(Decimal(str(current['aggregate_bound_usd']))+running*Decimal(episodes)/12*Decimal('0.72')),
            unestimated_extra_source_or_scope_work=None,
            status='not feasible within current envelope/inventory; conditional arithmetic, not an execution plan')
    return {'version':'post-m2-conditional-forecast-v1','current_azure_forecast':current,
        'cumulative_model_commitment_usd':str(cumulative),'billing':None,'project_ceiling_usd':500,
        'azure_partition_usd':400,'model_partition_usd':100,'remaining_execution_authority':0,
        'nominal_azure_headroom_usd':str(Decimal('400')-Decimal(str(current['aggregate_bound_usd']))),
        'full_future_starts_that_fit_azure_headroom':int((Decimal('400')-Decimal(str(current['aggregate_bound_usd'])))/full_start),
        'observed_campaign_anchor_to_audit_seconds':span_seconds,
        'per_native_request_reservation_usd':str(per_request),'price_basis_sha256':plan['shared_a']['price_sha256'],
        'saved_price_valid_until':prices['valid_until'],'price_future_validity_not_established':True,
        'per_future_start_reservation_usd':str(full_start),'options':options,
        'narrow_option':{'name':'existing-development-case-study','target_ids':['m1-dev-selector-002','m1-dev-numeric-002'],
            'lineages':['p4-dev-routing-001'],'conditions':6,'repeats':1,'episodes':12,'held_out_targets':0,
            'existing_source_memories':2,'existing_assignments':4,'new_admission_cycles':0,'new_campaigns':0,
            'new_startup_reservations':0,'new_request_reservations':0,'new_spending':0,
            'claim':'Descriptive development case study; no memory benefit, independent reliability or held-out inference.'}}
