"""Specific allocated-failure successor for the premature writer deletion wait."""
import json
import pathlib
import time
from m12_plan import ROOT,bound,digest,load,need
from m12_successor import batch_state,sealed_inventory

VERSION='m12-retirement-wait-successor-v1'
CLASSIFICATION='trusted_owned_writer_grace_defect'
CORRECTION={'maximum_local_grace_seconds':30,'native_wait_seconds':25,'command_seconds':30,
            'reset_seconds':480,'additional_native_reads':0,'additional_application_writes':0}


def functional(cycle):
    from reliops.environment import delayed_write as c
    from reliops.environment.delayed_write_ledger import validate
    from reliops.evaluation.p5_support_v2 import score
    import sys
    sys.path.insert(0,str(ROOT/'scripts/m12'))
    from evidence import native_operations
    report=json.loads((cycle/'functional-report.json').read_bytes())
    phases=[json.loads(x) for x in (cycle/'lifecycle.jsonl').read_bytes().splitlines()];validate(phases)
    journal=[json.loads(x) for x in (cycle/'scored-journal.jsonl').read_bytes().splitlines()]
    archived=[json.loads(x) for x in (cycle/'archived-audit/events.jsonl').read_bytes().splitlines()]
    need(archived[:len(journal)]==journal,'failed common trace changed')
    native=native_operations((cycle/'fixture-state.tar.gz').read_bytes());ops={};responses={}
    for intent in [e for e in phases if e['event']=='app_intent']:
        op=intent['data']['operation'];phase=op['phase']
        response,=[e for e in phases if e['event']=='app_response' and e['data']['op_id']==op['op_id']]
        joined,result=c.operation_join(op,intent,response,native[phase]['attempt'],native[phase]['result'],report)
        need(native[phase]['dispatch']==dict(native[phase]['attempt'],deadline_monotonic=op['deadline_monotonic']),
             'failed native dispatch differs')
        need(phase not in ops,'duplicate failed operation');ops[phase]=joined;responses[phase]=result
    need(set(ops)=={'healthy_preflight','fault_activation','final_grade'},'failed application phases')
    for key in ('protected_snapshot','final_snapshot'):
        c.membership(report[key],report['episode_id'],report['initialization_id'],report['namespace'])
    selected=('fault_activation','final_grade')
    additions=c.reconcile(report['protected_snapshot'],report['final_snapshot'],
        {k:ops[k] for k in selected},{k:responses[k] for k in selected})
    need(set(additions)==set(selected) and c.timelines(report['final_http'],report['final_snapshot']),
         'failed functional effect evidence differs')
    support=score(journal)
    need(support['classification']=='supported' and sum(e['event']=='read_request' for e in journal)==25 and
         sum(e['event']=='repair_request' for e in journal)==1,'failed playbook outcome differs')
    measurement=c.activation_measurement(report['activation_absence_captures'],[report['final_snapshot']],
        ops['fault_activation'],report['protected_snapshot'])
    return {'support':support,'functional_posts':6,'functional_timelines_complete':True,
            'native_activation_attribution_verified':True,'activation_measurement':measurement,
            'terminal_effect_accounting_complete':False,'recovery_admitted':False}


def predecessor(record):
    need(record['version']==VERSION and record['classification']==CLASSIFICATION,'writer-wait successor version/classification')
    authority=json.loads(bound(record['authority']).read_bytes())
    need(authority['version']=='m12-nov22-continuation-transcription-v1' and
         authority['source']=='current user submission' and authority['exact_original_bytes_claimed'] is False and
         authority['lifecycle_route']=='ordinary','engineering continuation authority')
    old_path=bound(record['plan']);old=json.loads(old_path.read_bytes())
    need(old['m12']['write_contract']['version']=='m12-delayed-write-v1' and
         authority['policy']==old['m12']['policy'] and authority['calendar']==old['m12']['calendar'],
         'engineering contract/authority continuity')
    seal=sealed_inventory(record['inventory']);campaign=pathlib.Path(record['campaign']);cycle=pathlib.Path(record['cycle'])
    need(str(campaign) in old['campaign_paths'] and cycle.parent==campaign,'engineering predecessor membership')
    for f in (old_path,cycle/'SHA256.json',campaign/'power-proof/power.json',bound(record['qualification'])):
        need(seal['files'][str(f.relative_to(seal['root']))]['sha256']==digest(f.read_bytes()),'engineering predecessor outside seal')
    actual={str(f.relative_to(cycle)):digest(f.read_bytes()) for f in cycle.rglob('*') if f.is_file() and f!=cycle/'SHA256.json'}
    need(not any(f.is_symlink() for f in cycle.rglob('*')) and actual==json.loads((cycle/'SHA256.json').read_bytes()),
         'failed cycle changed')
    need(record['power']=={'path':str(campaign/'power-proof/power.json'),'sha256':digest((campaign/'power-proof/power.json').read_bytes())},
         'engineering original power receipt')
    q=json.loads(bound(record['qualification']).read_bytes())
    need(q['passed'] is True and q['candidate']==old['candidate'] and q['plan']==record['plan'] and
         q['program']['sha256']==old['closure'][q['program']['path']]['sha256'], 'failed qualified version binding')
    for test in q['tests']:bound(test['log']);need(test['exit_code']==0,'failed qualification was not passed')
    original=bound(record['original_controller'])
    need(digest(original.read_bytes())==old['closure'][str(ROOT/'scripts/m12/controller.py')]['sha256'],
         'original writer implementation changed')
    need(record['correction']['bounds']==CORRECTION,'writer correction changes numerical limits')
    bound(record['correction']['program'])
    reproduced=json.loads(bound(record['reproduction']).read_bytes())
    need(reproduced['original_controller']==record['original_controller'] and
         reproduced['corrected_controller']==record['correction']['program'] and
         reproduced['original_wait_failed'] is True and reproduced['corrected_wait_passed'] is True and
         reproduced['external_dispatches']==0 and reproduced['bounds']==CORRECTION,'writer-wait reproduction missing')
    configuration=json.loads((cycle/'pre-retirement-configuration.json').read_bytes())
    from reliops.environment.terminal_store import MONGO,REDIS
    writers={d['metadata']['name']:d for d in configuration['items'] if d['kind']=='Deployment' and d['metadata']['name'] not in MONGO+REDIS}
    need(len(writers)==18 and all(d['spec']['template']['spec']['terminationGracePeriodSeconds']==30 for d in writers.values()),
         'failed native writer grace differs')
    for name,d in writers.items():
        deleted=json.loads((cycle/('retire-'+name+'.json')).read_bytes())
        need(deleted['body']=={'preconditions':{'uid':d['metadata']['uid']},'propagationPolicy':'Foreground'} and
             deleted['returncode']==0,'failed native writer delete binding')
    command,=cycle.glob('*-writers-deleted.command.json');argv=json.loads(command.read_bytes())
    need(argv[argv.index('wait'):]==['wait','--for=delete',*['deployment/'+n for n in sorted(writers)],'--timeout=25s'],
         'original finite writer wait differs')
    base=str(command).removesuffix('.command.json')
    read=lambda suffix:json.loads(pathlib.Path(base+suffix).read_bytes())
    need(read('.start.json')['timeout']==30 and read('.result.json')['returncode']!=0 and
         'timed out waiting for the condition on deployments/compose-post-service' in pathlib.Path(base+'.stderr').read_text(),
         'original writer timeout missing')
    start=read('.native-start.json')['monotonic'];end=read('.native-end.json')['monotonic']
    first=json.loads((cycle/'retire-compose-post-service.json').read_bytes())['started']
    need(25<=end-start<=30 and 0<end-first<=30,'original wait did not precede declared grace completion')
    failure=json.loads((cycle/'terminal-reconciliation-failure.json').read_bytes())
    need(failure['type']=='RuntimeError' and any(f['function']=='_retire_and_capture' for f in failure['frames']) and
         not (cycle/'recovery.json').exists() and not (cycle/'report.json').exists(), 'missing terminal grade/failure changed')
    state=batch_state(old)
    need(state['closed'] and state['pending_reset'] is None and not state['witnesses'] and state['attempts']==[
        {'mechanism':'selector','root':str(cycle),'campaign':1,'disposition':'terminal'}], 'failed allocated batch differs')
    local=json.loads((cycle/'reset-local.json').read_bytes())
    from attempt import common
    need(local['shared_state_unchanged'] is False and all(local[k] is True for k in common.LOCAL if k!='shared_state_unchanged') and
         not (cycle/'runtime').exists(),'failed local isolation/reset gap differs')
    try:load('engineering_old_admission',ROOT/'scripts/p5/admit.py').aggregate(old['batch_root'],old['candidate'],old['owner'],old)
    except ValueError as exc:need(str(exc)=='failed/incomplete attempt accounting','original admission failure differs')
    else:raise ValueError('failed writer cycle unexpectedly admitted')
    from prospective_io import regrade_campaign
    need(state['campaigns'][0]['audit_status']=='finalized' and state['campaigns'][0]['shutdown_verified'],
         'failed-closeout safety audit/shutdown missing')
    regrade_campaign(old,campaign,state['campaigns'][0])
    from task_budget import audit,state as task_state
    from prospective_stop import verify_power_only
    counts=audit(old);task,_=task_state(old);power=verify_power_only(campaign)
    settlement=task['settlements'][str(campaign)]
    need(settlement['running_seconds']>0 and power['candidate']==old['candidate'],'engineering original settlement')
    return {'version':VERSION,'classification':CLASSIFICATION,'previous_candidate':old['candidate'],
        'predecessor_admitted':False,'prior_reset_completed':False,'prior_final_grade_missing':True,
        'original_admission_failure_reproduced':True,'failed_closeout_audit_verified':True,
        'failed_experiment_recertified':False,'power_verified_at':power['completed_local'],
        'accounting':counts,'settlement':settlement,'diagnosis':functional(cycle)}


def bind_plan(plan):
    reference=plan['engineering_successor'];record=json.loads(bound(reference).read_bytes())
    need(record['version']==VERSION and record['classification']==CLASSIFICATION and
         record['correction']['bounds']==CORRECTION,'engineering plan version/bounds')
    old=json.loads(bound(record['plan']).read_bytes())
    need(old['m12']['write_contract']==plan['m12']['write_contract'],'engineering change to common scientific contract')
    for ref in [reference,record['authority'],record['plan'],record['inventory'],record['power'],record['qualification'],
                record['original_controller'],record['reproduction'],record['correction']['program']]:
        bound(ref);need(plan['closure'].get(ref['path'],{}).get('sha256')==ref['sha256'],'engineering input outside closure')
    need(plan['closure'][str(ROOT/'scripts/m12/controller.py')]['sha256']==record['correction']['program']['sha256'],
         'qualified correction differs from reproduction')
    return record['cycle']


def handoff(manifest,*,allow_pending=False):
    record=json.loads(bound(manifest['engineering_successor']).read_bytes())
    need(manifest['version']==VERSION and manifest['failed_plan']==record['plan'] and
         manifest['failed_inventory']==record['inventory'] and manifest['failed_campaign']==record['campaign'],
         'engineering handoff binding')
    verified=predecessor(record)
    from m12_successor import handoff as finite_handoff
    result=finite_handoff(manifest,allow_pending=allow_pending)
    need(result['prior_startups']==verified['accounting']['cumulative_startups'] and
         result['prior_running_seconds']==verified['accounting']['running_seconds'] and
         result['power_verified_at']==verified['power_verified_at'],'engineering handoff accounting differs')
    return result|{'prior_reset_completed':False,'predecessor_verification_sha256':digest(verified),
                   'failed_closeout_audit_verified':True}


def verify(plan,previous,record):
    need(record==json.loads(bound(plan['engineering_successor']).read_bytes()),'engineering activation record changed')
    result=predecessor(record);old=bound(record['plan'])
    need(str(old)==previous['plan'] and digest(old.read_bytes())==previous['plan_sha256'] and
         result['previous_candidate']!=plan['candidate'],'engineering successor candidate/ordinal')
    from managed_lifecycle import handoff as current_handoff
    fresh=current_handoff(plan)[1]
    need(fresh['version']==VERSION and fresh['eligible'] and fresh['prior_reset_completed'] is False and
         fresh['predecessor_verification_sha256']==digest(result) and time.time()>=fresh['earliest_successor_entry'],
         'engineering fresh handoff/original cooldown')
    return result|{'fresh_handoff_verified':True}
