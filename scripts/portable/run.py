"""Operator controller for one engineering acceptance, never a historical study slot."""
import argparse
import os
import re
import platform
import signal
import sys
import time
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]/'src'))

import install_config
import installation
from operator_host import RUNTIME_LOCK, provider_lock
from reliops.agent.accounting import Ledger
from reliops.agent.direct_profile import MODEL, URL
from reliops.agent.m2_doc_protocol import request
from reliops.agent.protocol import TASK
from reliops.agent.shared_a_policy import PROFILE as PRICE_PROFILE, charge, price
from reliops.evaluation import delayed_write_recovery, m2_trace, p5_support_v2
from reliops.evaluation.p4_support import validate_journal
from reliops.gateway.contract import decode, digest
from run_account import Allowance, require, sync_directory
from run_contract import PROFILE, EXPERIMENT, SCENARIO, CONDITION, scenario
from run_runtime import Roles, access
from run_stage import ROOT, ROLES, identity, stage, tree_id

ACTIONS = ('init', 'stage', 'status', 'baseline', 'readiness', 'episode', 'closeout')
LIVE = {'baseline','readiness','episode','closeout'}
OPERATION_CAP = 1800
CLEANUP_CAP = 1200


def read(path):
    install_config.private_file(path)
    return decode(path.read_bytes())


def private_dir(path):
    require(path.is_dir() and path == path.resolve(strict=True) and path.stat().st_uid == os.getuid() and
            not path.stat().st_mode & 0o077, 'expected private operator directory')


def scientific():
    return {'scenario':SCENARIO,'scenario_definition':scenario().model_dump(),'condition':CONDITION,'profile':PROFILE,'experiment_id':EXPERIMENT,
            'engineering_acceptance_only':True,'evidence_on':True,'memory_bytes':0,'model':MODEL,
            'endpoint':URL,'task':TASK,'request_template':request([],True,b''),'actor_seconds':600,
            'call_seconds':45,'episode_request_limit':32,'gateway_requests':32,'repairs':3,'provider_retries':0,
            'workload_estimate_ceiling':65536,'actual_input_stop_above':32768,
            'delayed_write_contract':decode((ROOT/'configs/m12/development-v1.json').read_bytes())}


def binding(record, run_id):
    require(record['source_commit'] == installation.source_commit(), 'installation/source mismatch')
    require(re.fullmatch('[0-9a-f]{64}', record['config_sha256']) and record['cluster_id'] and
            Path(record['kubeconfig']).is_absolute(), 'incomplete installation binding')
    api = record.get('api_binding')
    require(all(isinstance(record.get(key),str) and record[key] for key in ('azure_cluster_uid','kube_system_uid')) and
            isinstance(record.get('owner_nonce'),str) and re.fullmatch('[0-9a-f]{32}',record['owner_nonce']) and
            isinstance(api,dict) and set(api)=={'fqdn','ca_sha256','context'} and
            all(isinstance(value,str) and value for value in api.values()) and re.fullmatch('[0-9a-f]{64}',api['ca_sha256']),
            'incomplete cluster instance binding')
    pins = install_config.pins(ROOT)
    for key in ('source_lock_sha256','images_lock_sha256'):
        require(record['application'][key] == pins[key], 'application pin mismatch')
    return {key:record[key] for key in ('installation_id','source_commit','cluster_id','config_sha256','kubeconfig',
                                        'azure_cluster_uid','kube_system_uid','owner_nonce','api_binding')} | {
        'run_id':run_id,'application':record['application'],'scientific':scientific(),
        'operator_architecture':platform.machine(),
        'dependency_locks':{name:identity(ROOT/name) for name in (RUNTIME_LOCK, provider_lock())}}


def authority_policy(path, record, frozen, purpose, *, synthetic=False):
    require(path is not None, 'missing run-specific provider authority')
    install_config.outside_git(Path(path), ROOT)
    authority = read(Path(path))
    require(set(authority) == {'approved','run_id','installation_id','source_commit','cluster_id','freeze_sha256',
                               'expires_at','episode_requests','max_usd','price','source_copy'}, 'invalid authority fields')
    require(authority['approved'] is True and all(authority[key] == frozen[key] for key in (
        'run_id','source_commit','installation_id','cluster_id')) and authority['freeze_sha256'] == digest(frozen),
        'provider authority does not match this run')
    quote = price(authority['price'], live=not synthetic)
    require(quote['profile'] == PRICE_PROFILE and quote['model'] == MODEL and quote['endpoint'] == URL and
            quote['synthetic'] is synthetic and (synthetic or quote['source'].startswith(('https://openai.com/',
            'https://developers.openai.com/', 'https://platform.openai.com/'))), 'invalid price source')
    evidence = Path(authority['source_copy'])
    install_config.outside_git(evidence, ROOT)
    install_config.private_file(evidence)
    require(identity(evidence) == quote['source_sha256'], 'reviewed pricing evidence differs')
    quota = authority['episode_requests']
    maximum = Decimal(authority['max_usd'])
    hold = charge(quote)
    require(type(quota) is int and 1 <= quota <= 32 and maximum.is_finite() and
            maximum >= (1+quota)*hold, 'readiness and episode full-context reservations exceed total approval')
    until = datetime.fromisoformat(quote['valid_until'])
    require(until.tzinfo is not None and type(authority['expires_at']) in (int,float), 'invalid approval deadline')
    expires = min(time.time()+remaining(record), authority['expires_at'], until.timestamp())
    require(expires > time.time(), 'authorization expired')
    requests = 1 if purpose == 'readiness' else quota
    return {'source_commit':frozen['source_commit'], 'run_id':frozen['run_id'], 'purpose':purpose,
            'authority_sha256':digest(authority), 'expires_at':expires, 'request_limit':requests,
            'terms':{'request_hold_usd':str(hold),'allocated_usd':str(requests*hold),'price_sha256':digest(quote),
                     'maximum_input_tokens':quote['maximum_input_tokens'],'max_usd':str(maximum),
                     'price_source_sha256':quote['source_sha256'],'input_upper_usd_per_million':quote['input_upper_usd_per_million'],
                     'output_upper_usd_per_million':quote['output_upper_usd_per_million']}}


def remaining(record):
    return min(record['session_expires_at']-time.time(), record['session_monotonic_end']-time.monotonic())-record['cleanup_seconds']


class PhaseDeadline(BaseException):
    pass


@contextmanager
def command_timer(deadline):
    def expired(*_):
        raise PhaseDeadline()
    def arm(end):
        left = min(deadline,end) - time.monotonic()
        if left <= 0:
            raise PhaseDeadline()
        signal.setitimer(signal.ITIMER_REAL, left)
    require(not signal.getitimer(signal.ITIMER_REAL)[0], 'controller timer conflict')
    previous = signal.signal(signal.SIGALRM, expired)
    try:
        arm(deadline)
        yield arm
    except PhaseDeadline as exc:
        raise TimeoutError('acceptance command deadline; check status and close out the same run') from exc
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def snapshot(root, ledger):
    results = {'events':len(ledger.events), 'last':ledger.events[-1]['event'] if ledger.events else None,
               'freeze_sha256':ledger.events[0].get('freeze_sha256') if ledger.events else None,
               'lanes':{}, 'accounting':{}}
    for lane in ('baseline','readiness','episode'):
        entries = [row for row in ledger.events if row.get('lane') == lane]
        if entries:
            results['lanes'][lane] = {'last':entries[-1]['event'], 'attempted':any(r['event']=='admitted' for r in entries),
                                      'graded':any(r['event']=='graded' for r in entries),
                                      'accepted':any(r['event']=='accepted' for r in entries),
                                      'closed':any(r['event']=='closed' for r in entries),
                                      'reset_verified':any(r.get('reset_verified') is True for r in entries)}
            for entry in entries:
                if entry['event']=='graded':
                    results['lanes'][lane].update(recovery=entry['recovery'],support=entry['support'])
            state = results['lanes'][lane]
            if lane == 'readiness':
                state['disposition'] = ('compatible' if state['accepted'] else 'failed' if state['last']=='failed' else 'interrupted_or_in_progress')
            elif state['closed']:
                state['disposition'] = 'valid' if state['accepted'] and state['reset_verified'] else 'closed_incomplete'
            else:
                state['disposition'] = 'requires_closeout'
        path = root/lane/'allowance.jsonl'
        if path.is_file():
            with closing(Allowance(path)) as account:
                intents = [row for row in account.events if row['event']=='dispatch_intent']
                results['accounting'][lane] = {'reserved_requests':len(intents),'unresolved':len(account.pending()),
                    'held_usd':str(sum((Decimal(row['reserved_usd']) for row in intents), Decimal(0)))}
    return results


def close_lane(factory, record, root, lane, ledger):
    directory = root/lane
    directory.mkdir(mode=0o700,exist_ok=True)
    private_dir(directory)
    fixture = factory(record, root, lane)
    ledger.append('closeout_intent', lane=lane)
    try:
        proof = fixture.closeout()
        install_config.write_json(root/lane/'closeout.json', proof)
        require(proof.get('cleanup_complete') is True, 'fixture cleanup is incomplete')
    except BaseException as exc:
        ledger.append('closeout_failed',lane=lane,error=type(exc).__name__)
        raise
    verified = all(proof.get(key) is True for key in ('reset_verified','old_access_denied','protected_state_verified'))
    ledger.append('closed', lane=lane, proof_sha256=digest(proof),reset_verified=verified)
    if verified:
        ledger.append('reset_verified',lane=lane)
    require(verified,'resources closed, but reset, protected state or old-access denial unverified; do not retry')


def incident(record, root, lane, ledger, roles, factory, policy, credential):
    directory = root/lane
    fixture = factory(record,root,lane)
    for phase, field in (('healthy','healthy'), ('activate','activated')):
        ledger.append('phase_intent',lane=lane,phase=phase)
        result = getattr(fixture,phase)()
        install_config.write_json(directory/(phase+'.json'), result)
        require(result.get(field) is True, f'{phase} not verified')
        ledger.append('phase_complete',lane=lane,phase=phase,phase_result_sha256=digest(result))
    dirs, session = access(root, fixture.gateway(), lane)
    original = read(dirs['config']/'binding.json')
    outcome = (roles.baseline(root/'stage',dirs) if lane == 'baseline' else
               roles.model(root/'stage', directory,policy,credential,dirs=dirs,session=session))
    install_config.write_json(directory/'outcome.json',outcome)
    events = [decode(line) for line in (dirs['audit']/'events.jsonl').read_bytes().splitlines()]
    require(validate_journal(events) == session['episode_id'] and events[-1]['event']=='revoked' and
            events[0]['binding_sha256'] == digest(original), 'gateway identity or revocation missing')
    install_config.write_json(directory/'gateway-events.json', events)
    inputs = fixture.grade_inputs(outcome)
    install_config.write_json(directory/'grade-inputs.json',inputs)
    require(inputs['report']['episode_id'] == session['episode_id'], 'grade inputs not bound to actor')
    recovery = delayed_write_recovery.grade(inputs['report'],inputs['phase_events'],events)
    support = p5_support_v2.score(events, experiment_id=original['experiment_id'])
    grades = {'recovery':recovery, 'support':support}
    if lane == 'episode':
        with closing(Ledger(directory/'trace.jsonl')) as trace:
            grades['treatment'] = m2_trace.grade(original, trace.events, True, b'')
            provider_inputs = [(row['invocation'],row['input_sha256'],row['reservation_sha256'])
                               for row in trace.events if row['event']=='provider_input']
            model_outputs = [(row['invocation'],digest(row['response'])) for row in trace.events if row['event']=='model_output']
            delivered = [row for row in trace.events if row['event']=='delivered']
            confirmed = [row for row in events if row['event']=='delivered']
            require([r['acknowledgement']['delivery_sha256'] for r in delivered] == [r['event_sha256'] for r in confirmed],
                    'actor receipt/gateway evidence differs')
    install_config.write_json(directory/'grades.json',grades)
    ledger.append('graded',lane=lane,grades_sha256=digest(grades),recovery=recovery['disposition'],support=support['classification'])
    require(recovery['measurements_complete'] and (lane!='baseline' or
            (recovery['verified_recovery'] and support['classification']=='supported')), 'independent acceptance gate failed')
    if lane=='episode':
        with closing(Allowance(directory/'allowance.jsonl')) as account:
            intents = [(row['invocation'],row['input_sha256'],row['sha256']) for row in account.events if row['event']=='dispatch_intent']
            raw_results = [(row['invocation'],digest(row['result']['response'])) for row in account.events if row['event']=='provider_result']
            require(0 < len(intents)==len(raw_results)==outcome['calls'] and intents==provider_inputs and raw_results==model_outputs and
                    not account.pending() and outcome['termination'] != 'provider_error' and
                    (outcome['termination']!='format_or_transport_error' or grades['treatment']['native_common_action_unparseable']),
                    'infrastructure or provider failure; retain grading, no retry')
    ledger.append('accepted',lane=lane)


def execute(action, installation_path, run_id, *, config=None, factory=None, roles=None, authority=None,
            credential=None, provider_python=None, transport=None):
    started = time.monotonic()
    options = dict(config=config,factory=factory,roles=roles,authority=authority,credential=credential,
                   provider_python=provider_python,transport=transport)
    if action not in LIVE:
        return _execute(action,installation_path,run_id,**options)
    deadline = started + (CLEANUP_CAP if action=='closeout' else OPERATION_CAP)
    with command_timer(deadline) as arm, ExitStack() as after:
        def closeout(parent_end):
            nonlocal result
            now = time.monotonic()
            end = min(parent_end,now+CLEANUP_CAP)
            arm(end)
            result = _execute('closeout',installation_path,run_id,**options,started=now,deadline=end,arm=arm)
        result = _execute(action,installation_path,run_id,**options,started=started,deadline=deadline,arm=arm,
                          on_admit=lambda end: after.callback(closeout,end))
    return result


def _execute(action, installation_path, run_id, *, config, factory, roles, authority, credential, provider_python,
             transport, started=None, deadline=None, arm=None, on_admit=None):
    require(action in ACTIONS and re.fullmatch('[a-z][a-z0-9-]{0,47}',run_id), 'invalid action or run id')
    path = Path(installation_path).absolute()
    install_config.outside_git(path,ROOT)
    require(path.name == 'installation.json','expected installation.json')
    private_dir(path.parent)
    require(path.is_file(), 'missing installation record')
    if action in LIVE:
        require(config is not None, 'operational action requires installation config')
        selected_bytes = Path(config).read_bytes()
        record = read(path)
        require(digest(selected_bytes) == record['config_sha256'], 'different installation config')
        selected = decode(selected_bytes)
        require(Path(selected['private_root']) == path.parent, 'config private root differs')
        duration = (min(selected['cleanup_seconds'],record['cleanup_seconds']) if action=='closeout'
                    else selected['operation_seconds'])
        deadline = min(deadline,started+duration)
        work_end = deadline if action=='closeout' else min(deadline,time.monotonic()+remaining(record))
        arm(work_end)
        guard = installation.verified_installation(Path(config), transport=transport, **({'cleanup':True} if action=='closeout' else {}))
    else:
        guard = install_config.lock(path.parent, False)
    with guard as verified:
        if action in LIVE:
            arm(work_end)
        record = read(path)
        require(action not in LIVE or record == verified, 'verified installation differs')
        require(action in ('status','closeout') or record['state']=='installed','application not installed')
        runs = path.parent/'runs'
        if action=='init':
            runs.mkdir(mode=0o700,exist_ok=True)
        private_dir(runs)
        root = runs/run_id
        if action=='init':
            frozen = binding(record,run_id)
            enrollment = path.parent/'acceptance.json'
            assignment = {'run_id':run_id,'freeze_sha256':digest(frozen)}
            if enrollment.exists():
                require(read(enrollment)==assignment,'installation already has an acceptance run')
            else:
                require(not list(runs.iterdir()), 'unowned acceptance directory exists')
                install_config.write_json(enrollment,assignment)
            root.mkdir(mode=0o700,exist_ok=True)
            private_dir(root)
            if not (root/'freeze.json').exists():
                require(not list(root.iterdir()), 'incomplete freeze with unexpected evidence')
                install_config.write_json(root/'freeze.json',frozen)
        private_dir(root)
        frozen = read(root/'freeze.json')
        require(read(path.parent/'acceptance.json')=={'run_id':run_id,'freeze_sha256':digest(frozen)}, 'enrollment changed')
        require(action=='init' or (root/'controller.jsonl').exists(),'missing controller ledger')
        with closing(Ledger(root/'controller.jsonl')) as ledger:
            if action=='init' and not ledger.events:
                require({p.name for p in root.iterdir()}=={'controller.jsonl','freeze.json'}, 'missing account history')
                ledger.append('initialized',freeze_sha256=digest(frozen))
                sync_directory(root)
                sync_directory(root.parent)
            require(ledger.events and ledger.events[0].get('freeze_sha256') == digest(frozen) and
                    frozen['run_id']==run_id, 'freeze or ledger mismatch')
            if action in ('init','status'):
                return snapshot(root,ledger)
            require(frozen == binding(record,run_id), 'installation or scientific inputs changed')
            if action=='stage':
                require(provider_python is not None, 'stage requires --provider-python from separate pinned venv')
                require(not any(row['event']=='staged' for row in ledger.events), 'role stage already exists')
                if (root/'stage').exists():
                    hashes = {role:tree_id(root/'stage'/role) for role in ROLES}
                    require(ledger.events[-1]['event']=='stage_ready' and ledger.events[-1]['hashes']==hashes,
                            'unmatched stage; no adoption')
                    ledger.append('staged',hashes=hashes)
                    return snapshot(root,ledger)
                from tempfile import mkdtemp
                temporary = Path(mkdtemp(dir=root,prefix='build-'))/'stage'
                hashes = stage(temporary,provider_python)
                ledger.append('stage_ready',hashes=hashes)
                temporary.rename(root/'stage')
                temporary.parent.rmdir()
                ledger.append('staged',hashes=hashes)
                return snapshot(root,ledger)
            if factory is None and action != 'readiness':
                from fixture_adapter import Fixture
                factory = Fixture
            def happened(event, lane):
                return any(row['event']==event and row.get('lane')==lane for row in ledger.events)
            if action=='closeout':
                for lane in ('baseline','episode'):
                    if happened('admitted',lane) and not happened('closed',lane):
                        arm(work_end)
                        close_lane(factory,record,root,lane,ledger)
                return snapshot(root,ledger)
            require(not happened('admitted',action),'slot consumed; closeout only, never replay')
            if action!='baseline':
                require(any(row['event']=='closed' and row['lane']=='baseline' and row.get('reset_verified') is True
                            for row in ledger.events) and happened('accepted','baseline'), 'baseline incomplete')
            if action=='episode':
                require(happened('accepted','readiness'), 'separate provider compatibility proof missing')
            stages = [row for row in ledger.events if row['event']=='staged']
            require(len(stages)==1 and {role:tree_id(root/'stage'/role) for role in ROLES}==stages[0]['hashes'],
                    'stage missing or changed')
            policy = None
            if action!='baseline':
                require(credential is not None, 'designated provider credential path required')
                install_config.outside_git(Path(credential), ROOT)
                require(not Path(credential).is_relative_to(path.parent), 'keep provider credential outside installation evidence')
                policy = authority_policy(authority,record,frozen,action,synthetic=transport is not None and roles is not None)
                if action=='episode':
                    require(any(row['event']=='admitted' and row['lane']=='readiness' and
                                row['authority_sha256']==policy['authority_sha256'] for row in ledger.events),
                            'readiness authority changed')
            arm(min(work_end,time.monotonic()+remaining(record)))
            directory = root/action
            require(not directory.exists() and not directory.is_symlink(), 'unowned lane directory exists')
            ledger.append('admitted',lane=action,authority_sha256=policy['authority_sha256'] if policy else None)
            if action != 'readiness':
                on_admit(deadline)
            try:
                directory.mkdir(mode=0o700)
                sync_directory(root)
                if action=='readiness':
                    result = (roles or Roles()).model(root/'stage',directory,policy,credential)
                    require(result['compatible'] is True, 'provider readiness failed')
                    ledger.append('accepted',lane=action)
                else:
                    incident(record,root,action,ledger,roles or Roles(),factory,policy,credential)
            except BaseException as exc:
                ledger.append('failed',lane=action,error=type(exc).__name__)
                raise
            return snapshot(root,ledger)


def main():
    import json
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=ACTIONS)
    parser.add_argument('--installation', required=True,type=Path,dest='installation_path')
    parser.add_argument('--run-id',required=True)
    for field in ('authority','credential','provider-python','config'):
        parser.add_argument('--'+field,type=Path)
    try:
        print(json.dumps(execute(**vars(parser.parse_args())),indent=2))
    except (ValueError, KeyError, RuntimeError, OSError, ArithmeticError) as exc:
        parser.exit(1,f'Action stopped ({type(exc).__name__}): {exc}\n')


if __name__=='__main__':
    main()
