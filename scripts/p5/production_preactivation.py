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

def qualification_clock(environment, output):
    """Initialize only the new offline test clock, never a campaign clock."""
    path = pathlib.Path(output) / 'clock-anchor.json'
    if pathlib.Path(environment['P4_CLOCK_ANCHOR']) != path.absolute():
        raise ValueError('qualification clock must belong to its new output directory')
    save(path, load('qualification_elapsed', ROOT / 'scripts/p4/elapsed.py').sample())

def controller_commands(plan):
    """Use unmodified production argv; only local output writes are intercepted."""
    supervisor=load('preactivation_supervisor',ROOT/('scripts/m2/supervisor.py' if 'm2' in plan else 'scripts/m1/supervisor.py' if 'm1' in plan else 'scripts/shared_a/supervisor.py'))
    from m12_delayed_plan import controller_path,retired_path,enabled
    controller=load('preactivation_controller',controller_path(plan) if 'm1' in plan else ROOT/('scripts/m2/controller.py' if 'm2' in plan else 'scripts/p7/controller.py' if 'p7' in plan else 'scripts/shared_a/controller.py'))
    anchor={'wall':time.time()};cases=[]
    for campaign_index,path in enumerate(plan['campaign_paths']):
        campaign=pathlib.Path(path)
        for index in (range(12) if 'm2' in plan else range(6) if 'm1' in plan else range(4) if 'p7' in plan else (0,1)):
            prior=campaign/f'incident-{index}' if index else None
            retired=None if prior else pathlib.Path(retired_path(plan) if 'm1' in plan else plan['shared_a']['retired_witness'])
            cases.append((campaign/f'incident-{index+1}',index,False,prior,retired))
        last=12 if 'm2' in plan else 6 if 'm1' in plan else 4 if 'p7' in plan else 2
        cases.append((campaign/f'witness-{campaign_index+1}',campaign_index,True,campaign/f'incident-{last}',None))
    records=[]
    for output,index,witness,prior,retired in cases:
        p.need(not output.exists(),'preactivation output is already used')
        argv=supervisor.controller_command(plan,output,index,anchor,prior,retired,witness)
        reached=[];saved=[];original_mkdir=pathlib.Path.mkdir
        def mkdir(path,*args,**kw):
            if path==output:return None
            return original_mkdir(path,*args,**kw)
        def local_save(path,value):
            p.need(pathlib.Path(path).is_relative_to(output),'constructor wrote outside reserved root')
            saved.append((str(path),value))
        def no_lifecycle(c):
            p.need(c.root==output and c.namespace==plan['witness_namespaces' if witness else 'namespaces'][index] and
                   c.args.candidate==plan['candidate'] and c.owner==plan['owner'] and c.session==plan['session'],
                   'actual constructor binding differs')
            p.need(c.args.reset_only is witness and c.args.previous==prior and c.args.retired==retired,
                   'actual constructor predecessor/reset binding')
            reached.append({'namespace':c.namespace,'episode_id':c.episode,'initialization_id':c.initialization,
                            'scenario':c.scenario.model_dump(),'witness':witness})
            c.ledger.close()
        from contextlib import nullcontext
        from unittest.mock import MagicMock
        ledger_patch=patch.object(controller.common if 'm2' in plan else controller,'Ledger',return_value=MagicMock(events=[])) if ('m1' in plan or 'm2' in plan) and enabled(plan) else nullcontext()
        with ledger_patch, patch.object(sys,'argv',argv[2:]),patch.object(controller.p4.signal,'signal'), \
             patch.object(controller.p4.config,'load_kube_config') as kube, \
             patch.object(controller.p4.client,'ApiClient'),patch.object(controller.p4.client,'CoreV1Api'), \
             patch.object(controller.p4,'Ledger',return_value=MagicMock(events=[])),patch.object(controller.p4,'save',local_save), \
             patch.object(pathlib.Path,'mkdir',mkdir),patch.object(controller.Cycle,'run',no_lifecycle), \
             patch.object(controller.p4.subprocess,'run',side_effect=AssertionError('constructor external command')):
            controller.p4.main(controller.Cycle)
        p.need(len(reached)==1 and kube.call_count==1 and len(saved)==1 and not output.exists(),
               'controller constructor path incomplete')
        p.need(kube.call_args.kwargs['config_file']==plan['kubeconfig'],'constructor selected kubeconfig')
        records.append({'command':argv,'constructor':reached[0],'identity_write':saved[0],
                        'mocked':['Kubernetes configuration/client','local identity/lifecycle writes','run lifecycle'],
                        'external_dispatches':0})
    p.need(len({r['constructor']['episode_id'] for r in records})==len(records) and
           len({r['constructor']['initialization_id'] for r in records})==len(records),'constructor binding identity reuse')
    return records

def unused_batch_root(path):
    path=pathlib.Path(path)
    if not path.exists():return
    p.need(not path.is_symlink() and path.is_dir() and path.stat().st_uid==os.getuid() and
           not path.stat().st_mode&0o077 and not any(path.iterdir()),
           "preactivation reused live state")

def qualify(plan,path,output):
    from plan_shared_a import validate,validate_bindings
    from startup_inputs import validate as startup_validate
    from task_budget import contract,state
    from research_recovery import predecessor
    from managed_lifecycle import handoff
    from handoff_wait import verify_budget
    from reliops.agent.authorization import read
    from reliops.agent.shared_a_calendar import plan_remaining
    from reliops.agent.shared_a_policy import price,charge
    from trusted_env import build
    p.need(sys.executable==plan['python'],'preactivation interpreter differs')
    validate(plan,live=plan['shared_a']['execution_enabled']);validate_bindings(plan)
    startup_validate(plan);c=contract(plan);s,_=state(plan)
    p.need(c['version']=='shared-a-task-budget-v3' and len(s['activations'])<4 and len(s['starts'])<4,
           'prospective recovery capacity absent')
    p.need(plan['task_activation']==len(s['activations'])+1 and
           all(x['campaign'] in s['settlements'] for x in s['starts']),'preactivation ordinal/exposure')
    # The bounded read-only collector creates an empty private batch directory.
    unused_batch_root(plan['batch_root'])
    p.need(all(not pathlib.Path(x).exists() for x in plan['campaign_paths']) and
           not pathlib.Path(plan['shared_a']['task_ledger']).exists(),'preactivation reused live state')
    old=predecessor(c['predecessor']);prices=price(json.loads(pathlib.Path(plan['shared_a']['price_inventory']).read_bytes()))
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
    from reliops.agent.direct_profile import request,validate_request
    body=request([{'role':'user','content':'Preactivation contract inspection; never dispatched.'}]);validate_request(body)
    from reliops.agent.accounting import Ledger
    cash=Ledger(plan['shared_a']['research_budget']['ledger'])
    try:
        p.need(cash.events[0]['contract']==plan['shared_a']['research_budget'],'preactivation cash ledger binding')
        from decimal import Decimal
        settled={e['invocation']:Decimal(e['gross_usd']) for e in cash.events if e['event']=='research_model_settlement'}
        held=[e for e in cash.events if e['event']=='research_model_hold']
        committed=Decimal(cash.events[0]['contract']['prior_model_commitment_usd'])+sum((settled.get(e['invocation'],Decimal(e['reserved_usd'])) for e in held),Decimal(0))
        p.need(committed+charge(prices)<=100,'next full native reservation cannot fit')
    finally:cash.close()
    # Focused real packaged-role/native fixture and failure-path tests. These
    # never substitute for native provider readiness or fresh Kubernetes gates.
    env={'HOME':plan['azure_context']['home'],'PATH':'/usr/bin:/bin','PYTHONDONTWRITEBYTECODE':'1',
         'PYTHONPATH':str(ROOT/'tests/shared_a'),'SHARED_A_RUNTIME_ROOT':str(pathlib.Path(plan['python']).parent.parent.parent),
         'P6_PROVIDER_RUNTIME':plan['shared_a']['provider_runtime'],'P3_CLIENT_RUNTIME':plan['client_runtime'],
         'P6_ACTOR_RUNTIME':plan['shared_a']['actor_runtime'],
         'P2_RENDER':'/srv/reliops-archive/render/rendered.yaml'}
    tests=['test_integration','test_controller','test_production','test_authorization_publication','test_operations']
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
    result={'version':'shared-a-production-preactivation-v1','passed':not gate_errors,
            'local_checks_passed':True,'operational_gate_errors':gate_errors,'recorded_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'plan':ref(path),'candidate':plan['candidate'],'program':ref(__file__),'controller_commands':ref(output/'controller-commands.json'),
            'test_log':ref(output/'focused-tests.log'),'test_modules':tests,'project_modules_matched':len(project),
            'wheel':ref(wheel),'role_commands':roles,'native_request_contract':{k:v for k,v in body.items() if k!='input'},
            'predecessor':c['predecessor'],'prior_activations':3,'prior_startups':9,'new_activations_used':len(s['activations']),
            'new_startups_used':len(s['starts']),'handoff_budget':budgets,'handoff_earliest_entry':h['earliest_successor_entry'] if h else None,
            'financial':financial,'model_committed_usd':str(committed),'per_request_reservation_usd':str(charge(prices)),
            'source_runtime_closure_verified':True,'external_operational_dispatches':0,'live_readiness_substituted':False,
            'review':'automated actual-input qualification; not human review or CI'}
    save(path.parent/'PREACTIVATION.json',result)
    return result

def verify_receipt(plan,path):
    path=pathlib.Path(path);receipt=path.parent/'PREACTIVATION.json';r=json.loads(receipt.read_bytes())
    p.need(r['version']=='shared-a-production-preactivation-v1' and r['passed'] is True and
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
