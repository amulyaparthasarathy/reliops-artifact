"""Read-only accounting for verified terminal campaigns in the finite completion stage."""
import argparse
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import runpy
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO/'scripts/p5'), str(REPO/'src')]
from reliops.environment.p4_ledger import validate_chain
from reliops.environment.p5_campaign import elapsed
from reliops.gateway.contract import digest
from m2_completion_retire import balances, matrix_membership
from m2_completion_capture import verify_child
from operational_handoff import cumulative_forecast
from m12_plan import need

HELPER_SHA = '7f3077302e04ca2a20d95d8aba54eb93c3e2ff2379f895081fcfa9ce59cfcf46'
HELPER = Path(__file__).with_name('export_completion_lifecycle.py')
need(hashlib.sha256(HELPER.read_bytes()).hexdigest()==HELPER_SHA,'closed native-audit reporting helper changed')
h = runpy.run_path(str(HELPER))
raw,obj,bound,checked,utc,chain = (h[k] for k in ('raw','obj','bound','check_receipt','utc','chain'))


def sha(path):return hashlib.sha256(raw(path)).hexdigest()


def jsonl(path, expected=None):
    data=raw(path)
    need((expected is None or hashlib.sha256(data).hexdigest()==expected) and data.endswith(b'\n'),
         'closed ledger bytes changed or incomplete')
    return validate_chain([json.loads(line) for line in data.splitlines()])


def audit_info(plan, c, journal, power_clock, audit_round, i, stage=None):
    rule=plan['prospective']['audit']
    rd=Path(audit_round['output'])
    af=rd/'audit.json'
    stop=c/'shutdown-prospective.json'
    receipt=checked(af)
    final,=[r for r in journal if r['action']=='audit_result' and str(af) in r['data']['evidence']]
    need(rd==c/f'audit-round-{i}' and sha(af)==audit_round['evidence'][str(af)]==final['data']['evidence'][str(af)]
         and receipt['candidate']==plan['candidate'] and receipt['power_receipt_sha256']==sha(stop)
         and final['data']['status']==audit_round['status'] and
         receipt['activity']['audit_complete']==(audit_round['status']=='finalized'), 'journal audit terminal mismatch')
    pages,native=h['native_audit'](rd,receipt,rule)
    need(sum(pages.values())<=rule['shared_activity_pages'] and len(native)<=rule['reads_per_round'],
         'shared native page budget')
    intent=obj(rd/'audit-collection-intent.json')
    need(intent['policy']==rule and intent['power_anchor']==power_clock,'audit original power anchor')
    slot=elapsed(power_clock,audit_round['clock'])
    need((300 if i==1 else 1200) <= slot < (360 if i==1 else 1260),'audit slot')
    res=obj(rd/'completion-policy-reservation.json')
    child=obj(rd/'completion-policy-result.json')
    parent=res['event']
    need(parent['phase']=='audit' and parent['parent']==child['parent']==str(rd) and
         bound(child['reservation'])==rd/'completion-policy-reservation.json' and
         res['queries_reserved']==parent['supplemental']==2*len(res['intents'])<=16,'typed audit supplement')
    debits=[]
    last_dispatch=max((rd/'readiness-commands').glob('*.dispatch.json'),
                      key=lambda f:obj(f)['ordinal'])
    previous=obj(last_dispatch.with_name(last_dispatch.name.replace('.dispatch.json','.finish.json')))['clock']
    for item in child['proofs']:
        evidence=obj(bound(item));debits.extend(evidence['debits'])
        need(stage is not None,'supplemental proof needs authenticated closed stage')
        previous=verify_child(plan,res,item,stage,previous)
    elapsed(previous,child['completed'])
    if stage is not None:
        need(parent in stage and [e for e in stage if e['event']=='m2_completion_read' and e.get('parent')==str(rd)
             and e['kind']=='policy']==debits and any(e['event']=='m2_completion_read_parent_closed' and
             e['parent']==str(rd) and bound(e['evidence'])==rd/'completion-policy-result.json' for e in stage),
             'audit reserve or actual supplemental dispatch differs')
    need(len(debits)<=res['queries_reserved'] and 0<=receipt['evaluated']-intent['clock']['wall']<=170 and
         elapsed(power_clock,final['clock'])<1500,'parent or absolute deadline')
    return {'slot':i,'status':audit_round['status'],'slot_start_utc':utc(audit_round['clock']['wall']),
            'final_audit_utc':utc(final['clock']['wall']),'elapsed_power_to_slot_s':slot,
            'elapsed_power_to_result_s':elapsed(power_clock,final['clock']),
            'collection_through_evaluation_s':receipt['evaluated']-intent['clock']['wall'],
            'resource_activity_pages':pages['activity'],'node_activity_pages':pages['node-activity'],
            'independent_state_reads':2,'primary_reads':len(native),'q_reserved':res['queries_reserved'],
            'supplemental_queries_actual':len(debits),'audit_sha256':sha(af),'native_rows_sha256':digest(native)}


def campaign(plan_ref, campaign, kind, ordinal, close_ref, tasks, stage=None, expected_tail=None):
    plan=obj(bound(plan_ref));c=Path(campaign);terminal=bound(close_ref);close=obj(terminal)
    need(close['candidate']==plan['candidate'] and terminal.parent==c,'campaign terminal plan binding')
    lifecycle=kind=='lifecycle'
    if lifecycle:
        route,=[r for r in plan['m2_recovery']['campaigns'] if r['campaign']==str(c)]
        batch=Path(route['batch']); idx=0
        need(close['normal_lifecycle_admitted'] and not close['fallback_only'] and terminal.name=='LIFECYCLE_ADMITTED.json'
             and close['evaluated_cells']==close['model_requests']==0 and close['batch']==str(batch),'normal lifecycle receipt')
    else:
        batch=Path(plan['batch_root']);idx=plan['campaign_paths'].index(str(c))
        need(close['version']=='m2-admission-v1' and terminal.name=='M2_CAMPAIGN_COMPLETE.json' and
             close['campaigns_complete'] and close['campaigns']==idx+1 and expected_tail,'research closeout')
    journal=chain(sorted(batch.glob('event-*.json')))
    need(journal[-1]['sha256']==(close['journal_sha256'] if lifecycle else expected_tail),'closed campaign history terminal hash')
    state=journal[-1]['state']['campaigns'][idx]
    need(state['shutdown_verified'] and state['publication_status']=='ready' and state['audit_status']=='finalized',
         'closed campaign missing publication, power or audit')
    settlement,=[r for r in tasks if r['action']=='settle' and r['data']['campaign']==str(c)]
    start,=[r for r in tasks if r['action']=='start' and r['data']['campaign']==str(c)]
    act,=[r for r in tasks if r['action']=='activate' and r['data']['ordinal']==start['data']['activation']]
    need(act['data']['candidate']==plan['candidate'] and act['data']['ordinal']==ordinal and
         all(r['data']['plan']==plan_ref['path'] and r['data']['plan_sha256']==plan_ref['sha256'] for r in (start,act)),
         'original task start/activation join')
    settled=settlement['data']
    powerfile=c/'power-proof/power.json'
    shutdownfile=c/'shutdown-prospective.json'
    power=checked(powerfile);shutdown=checked(shutdownfile)
    t=settled['stopped_at'];power_clock=state['power_anchor']
    need(settled['kind']=='normal' and settled['proof_sha256']==sha(powerfile) and Path(settled['proof_path'])==powerfile
         and t==power['completed_local']==power_clock['wall'] and shutdown['power_anchor']==power_clock
         and shutdown['files']['power-proof/power.json']==sha(powerfile)
         and state['shutdown_evidence'][str(shutdownfile)]==sha(shutdownfile) and
         shutdown['power_sha256']==digest(power) and shutdown['candidate']==plan['candidate'],'original stop and power settlement')
    native_start=datetime.fromisoformat(raw(c/'commands/start.start').decode().strip()).timestamp()
    stop_intent=obj(c/'stop-intent.json')
    need(stop_intent['action']=='stop' and stop_intent['candidate']==plan['candidate'] and
         settled['running_seconds']==t-min(start['data']['reserved_at'],native_start) and
         shutdown['files']['stop-intent.json']==sha(c/'stop-intent.json') and
         shutdown['files']['commands/start.start']==sha(c/'commands/start.start'),'original exposure clocks')
    aks=obj(powerfile.parent/'independent-aks.json');vmss=obj(powerfile.parent/'independent-vmss.json')
    need(aks['id'].lower()==power['cluster_id'].lower() and aks['powerState']['code']=='Stopped' and
         aks['provisioningState']=='Succeeded' and len(vmss)==1 and vmss[0]['sku']['capacity']==0 and
         vmss[0]['id'].lower()==power['vmss_id'].lower(),'original independent state differs')
    rounds=[audit_info(plan,c,journal,power_clock,v,i,stage) for i,v in enumerate(state['audit_rounds'],1)]
    need(1<=len(rounds)<=2 and rounds[-1]['status']=='finalized','finite audit finalization')
    typed={}
    if stage is not None:
        parents=[e for e in stage if e['event']=='m2_completion_read_parent' and
                 Path(e['parent']).is_relative_to(c)]
        for e in parents:
            group=typed.setdefault(e['phase'],{'collections':0,'supplemental_reserved':0,'supplemental_actual':0})
            group['collections']+=1
            group['supplemental_reserved']+=e['supplemental']
            group['supplemental_actual']+=sum(t['event']=='m2_completion_read' and t.get('parent')==e['parent']
                                               and t['kind']=='policy' for t in stage)
    counts={'native_request_reservations':0,'cell_allocations':0} if lifecycle else {
            'native_request_reservations':sum(e['event']=='m12_model_hold' and e.get('campaign')==str(c) for e in stage),
            'cell_allocations':sum(e['event']=='m12_cell' and Path(e['root']).is_relative_to(c) for e in stage)}
    return {'candidate_ordinal':ordinal,'allocations':counts,'scoped_supplemental_by_phase':typed if stage is not None else None,'campaign_kind':kind,'campaign_number_within_kind':
            (plan['m2_recovery']['campaigns'].index(route)+1 if lifecycle else idx+1),
            'status':'independently_admitted','original_power_state':'Succeeded/Stopped','vmss_capacity':0,
            'start_reserved_utc':utc(start['data']['reserved_at']),'native_start_clock_utc':utc(native_start),
            'campaign_anchor_utc':utc(state['anchor']['wall']),'stop_intent_utc':utc(stop_intent['observed_local']),
            'original_power_utc':utc(t),'normal_settlement_recorded_utc':utc(settlement['epoch']),
            'normal_settled_running_seconds':settled['running_seconds'],'intervals_additive':False,
            'elapsed_anchor_to_power_s':elapsed(state['anchor'],power_clock),'audit_rounds':rounds,
            'full_startup_reservation_seconds':9000,'full_startup_planning_reservation_usd':'1.80',
            'source_sha256':{'plan':plan_ref['sha256'],'closeout':close_ref['sha256'],'journal_terminal':journal[-1]['sha256'],
                             'shutdown':sha(shutdownfile),'power':sha(powerfile),'task_settlement':settlement['sha256']}}


def partial(stage_root):
    # These are immutable closed task slots. No current ledger is opened, even when research runs.
    tasks=chain([stage_root/'task-budget'/f'event-{i:04}.json' for i in range(1,7)])
    anchors=[('production-01c','run-01','0b45426df1a2f110c7b897894b1df02dceba5c30d3989a923c90f0ea83b5f2f3',
              'b9c120f556666d0a1aef3ed1ecc3bbd34b541ad721ea0860f579f65b4479ce22'),
             ('prep-ordinal-02/production-02','prep-ordinal-02/run-02','f154a94f7a3fca3d673bf192d2a01539f62ea2a14797b58a6bd5d16e1db6ec46',
              '889951c4e3ce720ca48c28de54d116e789b31ccf41597686dba47c09bb457015')]
    result=[]
    for i,(prod,run,qsha,csha) in enumerate(anchors,1):
        qfile=stage_root/prod/'PREACTIVATION.json';q=obj(bound({'path':str(qfile),'sha256':qsha}))
        c=stage_root/run/'lifecycle-01';ad=c/'LIFECYCLE_ADMITTED.json'
        need(q['passed'] and q['source_runtime_closure_verified'] and sha(stage_root/run/'LIFECYCLE_REPLAY_01.json')==csha,
             'production qualification or independent lifecycle replay')
        result.append(campaign(q['plan'],c,'lifecycle',i,{'path':str(ad),'sha256':csha},tasks))
    return {'schema':'m2-doc-closed-campaign-accounting-v1','scope':'two closed normal lifecycles',
            'campaigns':result,'stage_retirement':None,'new_matrix_comparison':None,'billing':None}


def native_usage(events):
    from reliops.agent.shared_a_policy import charge
    holds={e['invocation']:e for e in events if e['event']=='m12_model_hold'}
    groups=defaultdict(list);ledgers={}
    for paid in (e for e in events if e['event']=='m12_model_settled'):
        key=paid['invocation'];hold=holds[key]
        path=Path(paid['batch_ledger'])
        if path not in ledgers:
            series=jsonl(path)
            intents={e['invocation']:e for e in series if e['event']=='direct_dispatch_intent'}
            need(len(intents)==sum(e['event']=='direct_dispatch_intent' for e in series),'duplicate native invocation')
            ledgers[path]=(intents,{e['sha256']:e for e in series},series[0]['prices'])
        intents,records,prices=ledgers[path]
        actual=records[paid['native_sha256']];settled=records[paid['settlement_sha256']]
        req=intents[key];native=actual['result'];response=native['response'];usage=response['usage']
        need(actual['event']=='provider_result' and settled['event']=='shared_settlement' and
             req['stage_hold_sha256']==hold['sha256'] and req['candidate']==hold['candidate'] and
             req['invocation']==actual['invocation']==settled['invocation']==native['client_request_id']==key and
             native['native_dispatches']==1 and native['provider_response_id']==response['id']==settled['response_id']
             and Decimal(req['reserved_usd'])==Decimal(hold['usd']) and
             Decimal(settled['gross_usd'])==Decimal(paid['usd'])==charge(prices,usage['input_tokens'],usage['output_tokens']),
             'provider result, reservation or settlement changed')
        need(usage['input_tokens']+usage['output_tokens']==usage['total_tokens'],'native token totals')
        data={'input_tokens':usage['input_tokens'],'output_tokens':usage['output_tokens'],'total_tokens':usage['total_tokens'],
              'cache_read_input_tokens':(usage.get('input_tokens_details') or {}).get('cached_tokens'),
              'cache_write_input_tokens':(usage.get('input_tokens_details') or {}).get('cache_write_tokens'),
              'reasoning_output_tokens':(usage.get('output_tokens_details') or {}).get('reasoning_tokens')}
        need(all(v is None or type(v) is int and v>=0 for v in data.values()),'negative/invalid native usage')
        groups[hold['purpose']].append((data,Decimal(paid['usd']),paid['sha256']))
    summary={}
    for kind in ('readiness','episode'):
        paid=groups[kind]
        summary[kind]={'reservations':sum(r['purpose']==kind for r in holds.values()),'usage_receipts':len(paid),
                       'settled_conservative_model_usd':str(sum((c for _,c,_ in paid),Decimal(0))),
                       'source_settlement_set_sha256':digest([h for _,_,h in paid]),
                       'categories':{k:{'known_sum':sum(x[k] for x,_,_ in paid if x[k] is not None),
                           'reported_count':sum(x[k] is not None for x,_,_ in paid),
                           'missing_count':sum(x[k] is None for x,_,_ in paid)} for k in
                           ('input_tokens','output_tokens','total_tokens','cache_read_input_tokens',
                            'cache_write_input_tokens','reasoning_output_tokens')}}
    return summary


def retired(stage_root, terminal, final_sha, stage_sha, research_tails):
    terminal=Path(terminal);end=obj(bound({'path':str(terminal),'sha256':final_sha}))
    need(end.get('version')=='m2-doc-completion-admitted-replay-v1' and end['post_retirement_replay_identical']
         and end['model_and_stage_authority_retired'],'requires complete successor retirement')
    pre=end['plan'];plan=obj(bound(pre));rf=bound(end['stage_retirement']);ret=obj(rf);ad=obj(bound(end['admission']))
    need(terminal==Path(plan['batch_root']).parent/'M2_RETIREMENT.json' and
         rf==stage_root/'RETIREMENT.json' and Path(plan['m12']['stage_ledger'])==stage_root/'stage.jsonl'
         and ret['plan']==pre and
         ret['status']=='retired_admitted' and ret['complete_new_matrix'] and ret['remaining_live_authority']==0 and
         ret['authority']==plan['task_budget']['authority'] and ret['predecessor']==plan['task_budget']['predecessor'] and
         ret['billing'] is None and ret['candidate']==plan['candidate']==ad['candidate'] and
         obj(bound(ret['admission_before_retirement']))==ad,'two retirements and complete admission mismatch')
    history=obj(bound(ret['predecessor']))
    events=jsonl(Path(plan['m12']['stage_ledger']),stage_sha)
    need(events[-1]['event']=='m12_retired' and events[-1]['evidence']==end['stage_retirement'] and
         events[-1]['unused_execution_authority_retired'] and events[0]['authority']==ret['authority'] and
         events[0]['event']=='m2_completion_authority' and events[0]['predecessor']==history,
         'retired stage chain or predecessor differs')
    marked,=[e for e in events if e['event']=='m12_m2_admitted']
    need(marked['evidence']==ret['admission_before_retirement'] and marked['candidate']==plan['candidate'],
         'independent admission stage binding')
    life=matrix_membership(plan,ad,events)
    need([e['evidence'] for e in life]==ret['normal_lifecycles'],'winning lifecycle membership')
    tasks=chain(sorted(Path(plan['task_budget']['root']).glob('event-*.json')))
    need(all(t['contract']==digest(plan['task_budget']) for t in tasks),'wrong task contract')
    from reliops.experiments import m2_completion_reads as meter
    meter.verify(events)
    balance=balances(events)
    need(json.loads(json.dumps(balance))==ret['consumption'],'stage counters mismatch')
    consumed,unused=balance['consumed'],balance['unused']
    settled=[e['data'] for e in tasks if e['action']=='settle']
    starts=[e['data'] for e in tasks if e['action']=='start']
    by_task={s['campaign']:s for s in settled}
    need(len(settled)==len(starts)==len(by_task)==consumed['startups'] and all(s['campaign'] in by_task for s in starts)
         and len(set(s['campaign'] for s in starts))==len(starts),'missing original startup/settlement')
    for e in (e for e in events if e['event']=='m12_running_settled'):
        s=by_task[e['campaign']]
        need(e['kind']==s['kind'] and e['stopped_at']==s['stopped_at'] and e['running_seconds']==s['running_seconds']
             and bound(e['proof'])==Path(s['proof_path']) and e['proof']['sha256']==s['proof_sha256'],
             'stage/task running settlement mismatch')
    need(sum(e['event']=='m12_running_settled' for e in events)==len(starts),'missing stage running settlement')
    seconds=history['running_seconds']+sum(s['running_seconds'] for s in settled)
    task=ret['task_accounting']
    need(task['running_seconds']==seconds and task['additional_startups']==consumed['startups'] and
         task['cumulative_startups']==history['startups']+consumed['startups'] and
         task['remaining_startups']==unused['startups'],'task cumulative exposure differs')
    reserved=cumulative_forecast(plan,seconds,unused['startups']);net=cumulative_forecast(plan,seconds,0)
    need(reserved==ret['forecast_before_retirement'] and net==ret['forecast_after_retirement'] and
         Decimal(str(reserved['aggregate_bound_usd']))-Decimal(str(net['aggregate_bound_usd']))==
         Decimal(ret['unused_startup_reservations_retired_usd'])==Decimal('1.80')*unused['startups'] and
         Decimal(history['model_usd'])+Decimal(balance['stage_native_bound_usd'])==Decimal(ret['model_bound_usd']) and
         Decimal(str(net['aggregate_bound_usd']))+Decimal(ret['model_bound_usd'])==Decimal(ret['combined_bound_usd']),
         'financial reservation, historical carry or released amount differs')
    qualified={e['candidate']:e for e in events if e['event']=='m12_qualified'}
    activation={e['candidate']:e['plan'] for e in events if e['event']=='m12_activation'}
    closures={e['campaign']:e for e in events if e['event']=='m12_campaign_closed'}
    result=[];used_tails=set()
    for alloc in [e for e in events if e['event']=='m12_campaign']:
        c=alloc['campaign'];candidate=alloc['candidate'];kind=alloc['kind'];ord_=qualified[candidate]['ordinal']
        close=closures.get(c)
        if not close or not close.get('admitted'):
            result.append({'candidate_ordinal':ord_,'campaign_kind':kind,'status':'campaign_not_admitted',
                    'normal_settled_running_seconds':by_task[c]['running_seconds'] if c in by_task else None,
                    'original_settlement_kind':by_task[c]['kind'] if c in by_task else None,
                    'independent_final_audit':None})
            continue
        pre=activation[candidate];q=obj(bound(qualified[candidate]['evidence']))
        need(q['plan']==pre and q['candidate']==close['candidate']==candidate and q['passed'],'campaign qualification or closure')
        tail=None
        if kind=='research':
            batch=Path(obj(bound(pre))['batch_root']);tail=obj(sorted(batch.glob('event-*.json'))[-1])['sha256']
            need(tail in research_tails,'research journal terminal differs from supplied seal')
            used_tails.add(tail)
        result.append(campaign(pre,c,kind,ord_,close['evidence'],tasks,events,tail))
    need(set(research_tails)==used_tails,'unrelated research journal seal')
    model=jsonl(Path(plan['shared_a']['task_ledger']))
    need(model[-1]['event']=='shared_complete' and model[-1]['evidence']==ret['admission_before_retirement'],
         'winning model authority retirement differs')
    usage=native_usage(events)
    return {'schema':'m2-doc-closed-campaign-accounting-v1','scope':'retired stage','campaigns':result,
            'stage_retirement':{'status':'retired_admitted','independently_admitted_cells':12,'remaining_live_authority':0,
            'counters':consumed,'unused_retired':unused,'reads_by_ordinal':balance['reads_by_ordinal'],
            'windows_by_ordinal':balance['window_count_by_ordinal'],'task_accounting':task,
            'native_usage':usage,'stage_model_settlements_usd':balance['native_settlements_usd'],
            'outstanding_native_holds':balance['native_holds'],'outstanding_native_upper_usd':balance['unresolved_native_usd'],
            'financial':{'full_startup_reservation_seconds_each':9000,'initial_twenty_startups_usd':'36.00',
            'unused_startups_released_usd':ret['unused_startup_reservations_retired_usd'],
            'azure_bound_before_release_usd':str(reserved['aggregate_bound_usd']),'azure_bound_after_release_usd':str(net['aggregate_bound_usd']),
            'incremental_stage_compute_bound_after_release_usd':str(net['m12_incremental_compute_bound_usd']),
            'model_bound_usd':ret['model_bound_usd'],'combined_bound_usd':ret['combined_bound_usd'],
            'historical_azure_upper_usd':history['azure_usd'],'historical_model_upper_usd':history['model_usd'],
            'azure_stage_cap_usd':'40','model_stage_cap_usd':'25','native_cost_basis':'conservative usage upper bound'},
            'source_sha256':{'matrix_retirement':final_sha,'stage_retirement':sha(rf),'closed_stage_bytes':stage_sha,
            'settlement_journal_terminal':tasks[-1]['sha256'],'admission':end['admission']['sha256'],
            'winning_model_retirement_terminal':model[-1]['sha256']}},
            'timing_intervals_additive':False,'billing':None}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--stage-root', type=Path, required=True,
                   help='private completion stage directory containing the original bound evidence')
    p.add_argument('mode',choices=('closed-lifecycles','retired-stage'));p.add_argument('output',type=Path)
    p.add_argument('--matrix-retirement',type=Path);p.add_argument('--retirement-sha256');p.add_argument('--stage-sha256')
    p.add_argument('--research-journal-terminal',action='append',default=[])
    p.add_argument('--private-inventory',type=Path)
    p.add_argument('--inventory-sha256')
    a=p.parse_args()
    stage_root=a.stage_root.resolve(strict=True)
    need(stage_root.is_dir(), 'private stage root is not a directory')
    if a.matrix_retirement:
        path=a.matrix_retirement if a.matrix_retirement.is_absolute() else stage_root/a.matrix_retirement
        a.matrix_retirement=path.absolute()
        need(a.matrix_retirement.is_relative_to(stage_root) and '..' not in path.parts,
             'matrix retirement outside supplied private stage')
    if a.private_inventory or a.inventory_sha256:
        need(a.mode=='retired-stage' and a.private_inventory and a.inventory_sha256 and a.matrix_retirement and
             not any((a.stage_sha256,a.retirement_sha256,a.research_journal_terminal)),
             'choose either verified inventory or separate retirement, stage and journal identities')
        manifest=obj(bound({'path':str(a.private_inventory),'sha256':a.inventory_sha256}))
        root=Path(manifest['root'])
        need(root==stage_root, 'sealed inventory belongs to a different private stage')
        def member(path):
            path=Path(path)
            h=manifest['files'][str(path.relative_to(root))]['sha256']
            return obj(bound({'path':str(path),'sha256':h})),h
        end,a.retirement_sha256=member(a.matrix_retirement)
        plan,_=member(end['plan']['path'])
        stage=Path(plan['m12']['stage_ledger'])
        a.stage_sha256=manifest['files'][str(stage.relative_to(root))]['sha256']
        rows=jsonl(stage,a.stage_sha256)
        need(rows[-1]['event']=='m12_retired','inventory does not cover retired stage')
        for candidate in {e['candidate'] for e in rows if e['event']=='m12_campaign' and e['kind']=='research' and
                any(x['event']=='m12_campaign_closed' and x['campaign']==e['campaign'] and x['admitted']
                    for x in rows)}:
            activation,=[e for e in rows if e['event']=='m12_activation' and e['candidate']==candidate]
            activated,_=member(activation['plan']['path'])
            batch=Path(activated['batch_root'])
            names=sorted(batch.glob('event-*.json'))
            declared={str((root/k).relative_to(batch)) for k in manifest['files']
                      if (root/k).parent==batch and (root/k).name.startswith('event-') and (root/k).suffix=='.json'}
            need({p.name for p in names}==declared,'research journal membership changed after seal')
            a.research_journal_terminal.append(member(names[-1])[0]['sha256'])
    if a.mode=='closed-lifecycles':
        need(not any((a.matrix_retirement,a.retirement_sha256,a.stage_sha256,a.research_journal_terminal)),
             'closed lifecycle mode accepts no retirement inputs')
        report=partial(stage_root)
    else:
        need(all((a.matrix_retirement,a.retirement_sha256,a.stage_sha256,a.research_journal_terminal)),
             'closed retirement and source seals required')
        report=retired(stage_root,a.matrix_retirement,a.retirement_sha256,a.stage_sha256,a.research_journal_terminal)
    if a.output==Path('-'):
        print(json.dumps(report,sort_keys=True,indent=2))
    else:
        with a.output.open('x') as f:
            json.dump(report,f,sort_keys=True,indent=2);f.write('\n')


if __name__=='__main__':main()
