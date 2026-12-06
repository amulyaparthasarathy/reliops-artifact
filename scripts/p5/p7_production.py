"""Qualify the actual immutable production plan without cloud/provider dispatch.

External controller clients and lifecycle execution are mocked. Real parser,
constructor, private scenario/configuration validators, executable imports and
isolated-role commands are used. Fresh live gates remain mandatory afterward.
"""
import argparse,datetime,importlib.util,json,os,pathlib,subprocess,sys,tempfile,time,zipfile
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
import readiness_policy as p
from reliops.gateway.contract import digest,encode
ROOT=pathlib.Path(__file__).resolve().parents[2]

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def ref(path):return {'path':str(pathlib.Path(path).absolute()),'sha256':digest(pathlib.Path(path).read_bytes())}
def save(path,value):
    with pathlib.Path(path).open('xb') as f:f.write(encode(value));f.flush();os.fsync(f.fileno())

from production_preactivation import controller_commands,unused_batch_root

def qualify(plan,path,output):
    from plan_shared_a import validate,validate_bindings
    from startup_inputs import validate as startup_validate
    from task_budget import contract,state
    from p7_plan import bound
    from managed_lifecycle import handoff
    from handoff_wait import verify_budget
    from reliops.agent.authorization import read
    from reliops.agent.shared_a_calendar import plan_remaining
    from reliops.agent.p7_policy import price,charge
    from trusted_env import build
    p.need(sys.executable==plan['python'],'preactivation interpreter differs')
    validate(plan,live=plan['shared_a']['execution_enabled']);validate_bindings(plan)
    startup_validate(plan);c=contract(plan);s,_=state(plan)
    p.need(c['version']=='p7-task-budget-v1' and len(s['activations'])<3 and len(s['starts'])<12,
           'prospective recovery capacity absent')
    p.need(plan['task_activation']==len(s['activations'])+1 and
           all(x['campaign'] in s['settlements'] for x in s['starts']),'preactivation ordinal/exposure')
    # The bounded read-only collector creates an empty private batch directory.
    unused_batch_root(plan['batch_root'])
    p.need(all(not pathlib.Path(x).exists() for x in plan['campaign_paths']) and
           not pathlib.Path(plan['shared_a']['task_ledger']).exists(),'preactivation reused live state')
    old=json.loads(bound(c['predecessor']).read_bytes());prices=price(json.loads(pathlib.Path(plan['shared_a']['price_inventory']).read_bytes()))
    authorization=read(plan['shared_a']['readiness'],plan['candidate'],digest(prices))
    now=time.time();plan_remaining(plan,'activate',now=now);plan_remaining(plan,'campaign',now=now)
    from reliops.agent.shared_a_calendar import epoch
    p.need(min(epoch(authorization['expires_at']),epoch(prices['valid_until']))-now>=7200,
           'price/model authority cannot cover full campaign')
    p.need(plan_remaining(plan,'normal',now=now)>=7200 and plan_remaining(plan,'audit',now=now)>=8700,
           'absolute lifecycle/audit reservation cannot fit')
    with patch.dict(os.environ,build(plan,path,output,{'HOME':plan['azure_context']['home'],'AZURE_CONFIG_DIR':plan['azure_context']['path']}),clear=True):
        supervisor=load('qualification_supervisor',ROOT/'scripts/shared_a/supervisor.py');supervisor.verify_closure(plan)
        commands=controller_commands(plan)
    budgets=verify_budget(plan)
    # The actual immutable inventory pins all dependencies and role files.
    # Additionally compare every project module to source and the selected wheel.
    wheel=pathlib.Path(plan['production_qualification']['wheel']['path'])
    p.need(digest(wheel.read_bytes())==plan['production_qualification']['wheel']['sha256'],'project wheel changed')
    site=pathlib.Path(plan['python']).parent.parent/'lib/python3.12/site-packages';project=[]
    with zipfile.ZipFile(wheel) as z:
        for name in z.namelist():
            if not name.startswith('reliops/') or not name.endswith('.py'):continue
            p.need(z.read(name)==(site/name).read_bytes()==(ROOT/'src'/name).read_bytes(),'source/wheel/install mismatch '+name)
            project.append(name)
    # Stat-only credential inspection; contents remain exclusively worker-owned.
    from reliops.agent.sandbox import command
    roles={'actor':command(plan['shared_a']['actor_runtime'],'actor'),
           'provider':command(plan['shared_a']['provider_runtime'],'provider',credential=plan['shared_a']['credential'],profile=plan['shared_a']['profile'])}
    p.need(plan['shared_a']['credential'] not in roles['actor'] and
           roles['provider'].count(plan['shared_a']['credential'])==1 and '--unshare-net' in roles['actor'] and
           '/credential/openai.env' in roles['provider'],'actual provider isolation command')
    from reliops.agent.p7_protocol import request,validate_request
    bodies={condition:request([{'role':'user','content':'Preactivation contract inspection; never dispatched.'}],condition) for condition in ('A','B')}
    for condition,body in bodies.items():validate_request(body,condition)
    from reliops.agent.p7_stage import Stage
    from reliops.agent.p7_audit import replay
    from decimal import Decimal
    stage=Stage(plan['p7']['stage_ledger'])
    try:
        counts=replay(stage.events)
        committed=Decimal(counts['cumulative_model_commitment_usd'])
        p.need(Decimal(counts['model_commitment_usd'])+charge(prices)<=20 and committed+charge(prices)<=100,
               'next full native reservation cannot fit')
    finally:stage.close()
    # Focused real packaged-role/native fixture and failure-path tests. These
    # never substitute for native provider readiness or fresh Kubernetes gates.
    env={'HOME':plan['azure_context']['home'],'PATH':'/usr/bin:/bin','PYTHONDONTWRITEBYTECODE':'1',
         'PYTHONPATH':str(ROOT/'tests/p7')+':'+str(ROOT/'tests/shared_a'),'SHARED_A_RUNTIME_ROOT':str(pathlib.Path(plan['python']).parent.parent.parent),
         'P6_PROVIDER_RUNTIME':plan['shared_a']['provider_runtime'],'P3_CLIENT_RUNTIME':plan['client_runtime'],
         'P6_ACTOR_RUNTIME':plan['shared_a']['actor_runtime'],
         'P7_QUALIFICATION_PLAN':str(path),'P2_RENDER':'/srv/reliops-archive/render/rendered.yaml'}
    tests=['test_protocol','test_p7_accounting','test_p7_lifecycle','test_p7_launcher','test_p7_production']
    output.mkdir(mode=0o700)
    with (output/'focused-tests.log').open('xb') as log:
        completed=subprocess.run([plan['python'],'-B','-m','unittest','-v',*tests],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=240)
    p.need(completed.returncode==0,'production focused qualification failed; see retained log')
    save(output/'controller-commands.json',commands)
    # Local checks may finish while a real operational gate remains blocked.
    # Such a receipt can never activate: only passed=True is accepted below.
    gate_errors=[];h=None;financial=None
    try:
        _,h=handoff(plan);financial=p.forecast(plan,now=now)
    except (ValueError,KeyError,TypeError) as exc:gate_errors.append(str(exc))
    if not plan['shared_a']['execution_enabled']:gate_errors.append('execution disabled')
    result={'version':'p7-production-preactivation-v1','passed':not gate_errors,
            'local_checks_passed':True,'operational_gate_errors':gate_errors,'recorded_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'plan':ref(path),'candidate':plan['candidate'],'program':ref(__file__),'controller_commands':ref(output/'controller-commands.json'),
            'test_log':ref(output/'focused-tests.log'),'test_modules':tests,'project_modules_matched':len(project),
            'wheel':ref(wheel),'role_commands':roles,'native_request_contract':{condition:{k:v for k,v in body.items() if k!='input'} for condition,body in bodies.items()},
            'predecessor':c['predecessor'],'prior_activations':c['prior_activations'],'prior_startups':c['prior_startups'],'new_activations_used':len(s['activations']),
            'new_startups_used':len(s['starts']),'handoff_budget':budgets,'handoff_earliest_entry':h['earliest_successor_entry'] if h else None,
            'financial':financial,'model_committed_usd':str(committed),'per_request_reservation_usd':str(charge(prices)),
            'source_runtime_closure_verified':True,'external_operational_dispatches':0,'live_readiness_substituted':False,
            'review':'automated actual-input qualification; not human review or CI'}
    save(path.parent/'PREACTIVATION.json',result)
    if result['passed']:
        stage=Stage(plan['p7']['stage_ledger'])
        try:stage.qualify_candidate(plan['candidate'],digest(path.read_bytes()),ref(path.parent/'PREACTIVATION.json'))
        finally:stage.close()
    return result

def verify_receipt(plan,path):
    path=pathlib.Path(path);receipt=path.parent/'PREACTIVATION.json';r=json.loads(receipt.read_bytes())
    p.need(r['version']=='p7-production-preactivation-v1' and r['passed'] is True and
           r['plan']==ref(path) and r['candidate']==plan['candidate'] and r['program']==ref(__file__) and
           r['source_runtime_closure_verified'] is True and r['external_operational_dispatches']==0 and
           r['live_readiness_substituted'] is False,'actual production qualification binding')
    from operational_handoff import bound
    for key in ('controller_commands','test_log','wheel'):bound(r,key)
    return ref(receipt)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('plan',type=pathlib.Path);parser.add_argument('output',type=pathlib.Path)
    args=parser.parse_args();result=qualify(json.loads(args.plan.read_bytes()),args.plan,args.output)
    print(json.dumps({'passed':result['passed'],'candidate':result['candidate'],'receipt':str(args.plan.parent/'PREACTIVATION.json')}))
