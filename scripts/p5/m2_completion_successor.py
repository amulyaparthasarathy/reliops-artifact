"""Read-only re-entry after the first completion candidate's preallocation rejection."""
import ipaddress
import json
import tarfile
from importlib.util import source_from_cache
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from m12_plan import ROOT, bound, digest, need
from production_preactivation import ref, save

VERSION = 'm2-doc-completion-preallocation-successor-v1'
TASK = 'm2-doc-completion-task-budget-v1'
REFS = ('previous_plan', 'collection', 'failure', 'reproduction', 'attribution', 'evidence_archive', 'history')


def value(reference):
    path = Path(reference['path'])
    need(path.is_absolute() and not path.is_symlink(), 'successor proof path')
    raw = path.read_bytes()
    need(digest(raw) == reference['sha256'], 'successor proof bytes differ')
    return json.loads(raw)


def no_research(old, events):
    candidate = old['candidate']
    lifecycle = old['m2_recovery']['campaigns'][0]['campaign']
    allocated = [e for e in events if e['event'] == 'm12_campaign' and e['candidate'] == candidate]
    starts = [e for e in events if e['event'] == 'm12_start' and e['candidate'] == candidate]
    need(len(allocated) == len(starts) == 1 and allocated[0]['kind'] == 'lifecycle'
         and allocated[0]['campaign'] == starts[0]['campaign'] == lifecycle,
         'old research allocation or extra lifecycle')
    old_paths = {lifecycle, *old['campaign_paths']}
    for e in events:
        if e['event'] in ('m2_recovery_matrix', 'm12_cell', 'm12_model_hold', 'm12_model_settled'):
            need(e.get('candidate') != candidate and e.get('campaign') not in old_paths
                 and not any(Path(e.get('root', '')).is_relative_to(p) for p in old_paths),
                 'old cell or native request allocation')
    need(not any(Path(p).exists() for p in old['campaign_paths']) and
         not Path(old['shared_a']['task_ledger']).exists() and
         not list(Path(old['batch_root']).iterdir()), 'old research allocation path or journal')


def stage_events(old, failure, record):
    prefix = bound(failure['stage_prefix']).read_bytes()
    raw = Path(old['m12']['stage_ledger']).read_bytes()
    need(raw.startswith(prefix) and raw.endswith(b'\n'), 'stage prefix changed or partial')
    events = [json.loads(line) for line in raw.splitlines()]
    previous = '0' * 64
    for i, event in enumerate(events, 1):
        need(event['sequence'] == i and event['previous'] == previous and
             digest({k:v for k,v in event.items() if k != 'sha256'}) == event['sha256'], 'stage chain')
        previous = event['sha256']
    last = json.loads(prefix.splitlines()[-1])
    need(last['event'] == 'm2_recovery_research_entry' and last['candidate'] == old['candidate'] and
         last['evidence'] == failure['post_lifecycle_entry'], 'preallocation prefix boundary')
    qualified, = [e for e in events if e['event'] == 'm12_qualified' and e['candidate'] == old['candidate']]
    activated, = [e for e in events if e['event'] == 'm12_activation' and e['candidate'] == old['candidate']]
    admitted, = [e for e in events if e['event'] == 'm2_recovery_lifecycle_admitted' and e['candidate'] == old['candidate']]
    rejected, = [e for e in events if e['event'] == 'm2_completion_predispatch_failure' and e['candidate'] == old['candidate']]
    need(qualified['ordinal'] == 1 and qualified['evidence'] == failure['qualification']
         and activated['plan'] == record['previous_plan'] and admitted['evidence'] == failure['normal_lifecycle']
         and rejected['evidence'] == record['failure'] and rejected['reproduction'] == record['reproduction']
         and rejected['matrix_intent'] == failure['matrix_intent'] and rejected['prospective_ordinal'] == 1
         and all(rejected[k] == 0 for k in ('research_campaigns_allocated','research_startups','provider_requests','cells')),
         'stage preallocation rejection joins')
    no_research(old, events)
    return events


def task_prefix(old, failure):
    saved = value(failure['task_prefix'])
    root = Path(old['task_budget']['root'])
    names = ['event-%04d.json' % i for i in (1,2,3)]
    need(saved['root'] == str(root) and sorted(saved['files']) == names, 'task prefix membership')
    rows = []
    previous = '0' * 64
    for i, name in enumerate(names, 1):
        reference = saved['files'][name]
        row = value(reference)
        need(Path(reference['path']) == root/name and row['sequence'] == i and row['previous'] == previous
             and row['contract'] == digest(old['task_budget']) and
             digest({k:v for k,v in row.items() if k != 'sha256'}) == row['sha256'], 'task prefix chain')
        previous = row['sha256']
        rows.append(row)
    need([r['action'] for r in rows] == ['activate','start','settle'], 'old lifecycle task prefix')
    act,start,settle = [r['data'] for r in rows]
    campaign = old['m2_recovery']['campaigns'][0]['campaign']
    need(act['ordinal'] == start['activation'] == 1 and act['candidate'] == old['candidate']
         and act['production_qualification'] == failure['qualification'] and
         all({'path':r['plan'],'sha256':r['plan_sha256']} == failure['previous_plan'] for r in (act,start))
         and start['campaign'] == settle['campaign'] == campaign and settle['kind'] == 'normal',
         'original lifecycle settlement')
    for path in sorted(root.glob('event-*.json'))[3:]:
        row = json.loads(path.read_bytes())
        need(row['data'].get('activation') != 1 and row['data'].get('campaign') not in
             {campaign, *old['campaign_paths']}, 'old task acquired another allocation')
    bound({'path':settle['proof_path'],'sha256':settle['proof_sha256']})
    counts = value(failure['settlement_accounting'])
    need(counts['additional_startups'] == counts['activations'] == 1 and
         counts['cumulative_startups'] == old['task_budget']['prior_startups'] + 1 == 32 and
         counts['running_seconds'] == old['task_budget']['prior_running_seconds'] + settle['running_seconds']
         == 57818.864614248276, 'original cumulative settlement differs')
    return counts


def archive_members(old, failure, record):
    run = Path(old['batch_root']).parent
    inv = value(failure['inventory'])
    need(Path(inv['root']) == run and set(inv['files']) ==
         {str(p.relative_to(run)) for p in run.rglob('*') if p.is_file()}, 'original run membership')
    members = {}
    for name, reference in inv['files'].items():
        path = bound(reference)
        need(path == run/name and path.is_relative_to(run) and '..' not in Path(name).parts,
             'run archive scope')
        members['run/'+name] = reference
    fresh = bound(record['collection'])
    capture = value(record['collection'])
    need(set(capture['files']) | {fresh.name} == {str(p.relative_to(fresh.parent)) for p in
         fresh.parent.rglob('*') if p.is_file()}, 'fresh capture archive membership')
    members['fresh/'+fresh.name] = record['collection']
    for name, h in capture['files'].items():
        need(not Path(name).is_absolute() and '..' not in Path(name).parts, 'fresh archive member')
        members['fresh/'+name] = {'path':str(fresh.parent/name),'sha256':h}
    cache_dir = bound(record['failure']).parent/'generated-caches'
    additions = value(failure['extra_runtime_files'])
    site = Path(old['python']).parent.parent/'lib/python3.12/site-packages'
    need(len(additions) == len({item['rel'] for item in additions}) == 21, 'generated bytecode membership')
    for item in additions:
        rel = Path(item['rel'])
        original = site/rel
        source = Path(source_from_cache(str(original)))
        need(Path(item['root']) == site and not rel.is_absolute() and '..' not in rel.parts and
             rel.parts[0] == 'reliops' and rel.parent.name == '__pycache__' and rel.suffix == '.pyc' and
             str(original) not in old['closure'] and str(source) in old['closure'], 'generated bytecode origin')
        members['bytecode/'+str(rel)] = {'path':str(cache_dir/rel),'sha256':item['sha256']}
    need({str(p.relative_to(cache_dir)) for p in cache_dir.rglob('*') if p.is_file()} ==
         {i['rel'] for i in additions}, 'saved cold cache membership')
    return members


def validate_defect(old, failure, record):
    need(failure['previous_plan'] == record['previous_plan'] and old['task_activation'] == 1 and
         old['task_budget']['version'] == TASK and digest(old['closure']) == old['candidate'] and
         not old['m2_recovery']['replacement'] and failure['zero_research_campaigns'] is True and
         all(failure[k] == 0 for k in ('native_requests','cells','research_startups')),
         'wrong predecessor or research already allocated')
    q = value(failure['qualification'])
    need(q['plan'] == record['previous_plan'] and q['candidate'] == old['candidate'] and
         q['passed'] and q['source_runtime_closure_verified'] and q['source'] ==
         old['production_qualification']['source_freeze'], 'actual predecessor qualification')
    source = value(q['source'])
    source_program = Path(q['program']['path']).relative_to(ROOT)
    need(str(source_program) == 'scripts/p5/m2_production.py' and
         source['files'][str(source_program)]['sha256'] == q['program']['sha256'],
         'historical qualification program differs from frozen source')
    need(source['clean'] and len(source['commit']) == 40, 'predecessor frozen source')
    with tarfile.open(bound(failure['source_archive'])) as archive:
        for name,entry in source['files'].items():
            member = archive.getmember(name)
            need(member.isfile() and digest(archive.extractfile(member).read()) == entry['sha256'],
                 'archived source differs from predecessor freeze')
    dispatch = value(failure['dispatch'])
    result = value(failure['failed_result'])
    log = bound(failure['launcher_log']).read_text()
    intent = value(failure['matrix_intent'])
    need(intent['plan'] == record['previous_plan'] and intent['candidate_ordinal'] == 1 and
         dispatch['command'] == [old['python'],'-B',str(ROOT/'scripts/m2/launch.py'),'provider-readiness',
                                 record['previous_plan']['path'],old['campaign_paths'][0]] and
         dispatch['automatic_retries'] == 0 and dispatch['at'] <= result['finished'] and
         result['exit_code'] != 0 and 'ValueError: incomplete execution closure' in log and
         'verify_closure' in log and 'CalledProcessError' in log, 'actual preallocation launcher failure')
    repro = value(record['reproduction'])
    need(repro['version'] == 'completion-generated-bytecode-rejection-v1' and repro['failure'] == record['failure']
         and repro['previous_plan'] == record['previous_plan'] and
         'Gate B wrote bytecode' in bound(repro['original_result']).read_text() and
         bound(repro['corrected_result']).read_text().rstrip().endswith('OK'), 'original/corrected reproduction')
    bound(repro['program'])
    trace = value(record['attribution'])
    campaign = Path(old['m2_recovery']['campaigns'][0]['campaign'])
    need(trace['plan_sha256'] == record['previous_plan']['sha256'] and trace['cold_cache_modules'] == 21
         and trace['additions_inventory_sha256'] == failure['extra_runtime_files']['sha256']
         and trace['gate_result_byte_content_reproduced'] and trace['all_paths_and_hashes_match']
         and trace['imported_modules_equal_new_cache_paths']
         and trace['source_gate_sha256'] == source['files']['scripts/p4/preflight.py']['sha256']
         and trace['gate_result_sha256'] == ref(campaign/'gate-b.json')['sha256']
         and trace['shell_receipt_sha256'] == ref(campaign/'startup.command.json')['sha256'],
         'bytecode source attribution differs')


def collection_commands(old, root, capture, events):
    from m2_doc_access import SOURCES
    from prospective_io import read
    from reliops.environment.p5_campaign import elapsed
    from scoped_reads import check
    parent = read(root,'completion-policy-reservation')['event']
    window = read(root,'window')
    need(parent in events and window in events and parent['phase'] == 'handoff' and
         parent['ordinal'] == window['ordinal'] == 2 and parent['window'] == window['window']
         and parent['primary'] == 62 and parent['parent'] == str(root)
         and capture['finished'] <= parent['deadline'] <= window['deadline'], 'fresh ordinal-2 pass scope')
    debits = [e for e in events if e['event'] == 'm2_completion_read' and
              e['parent'] == str(root) and e['kind'] == 'primary']
    need(capture['scoped_reads'] == len(debits) <= parent['primary'], 'primary debit count')
    addresses = []
    for i, url in enumerate(SOURCES,1):
        debit = read(root,f'egress-{i}.intent')
        row = read(root,f'egress-{i}')
        need(debit == debits[i-1] and debit['command'] == [str(bound(old['m2_recovery']['access']['curl'])),
             '-q','-4','--fail','--silent','--show-error','--max-time','10',url] and
             debit['reserved_at'] <= row['started'] <= row['finished'] <= parent['deadline'] and
             row['exit_code'] == 0 and len(row['stdout']) <= 128, 'fresh egress dispatch')
        address = ipaddress.ip_address(row['stdout'].strip())
        need(address.version == 4 and address.is_global, 'fresh egress address')
        addresses.append(str(address)+'/32')
    effective = read(root,'aks-before')['apiServerAccessProfile']['authorizedIpRanges']
    need(len(effective) == 1 and addresses == effective * 2 and
         read(root,'egress-result') == capture['egress'] == {'sources_agree':True,
         'matches_saved_binding':True,'requests':2,'mutation_authorized_by_observation':False},
         'fresh stopped access binding')
    commands = root/'readiness-commands'
    names = {p.name.removesuffix('.command.json') for p in commands.glob('*.command.json')}
    extensions = ('.start.json','.dispatch.json','.finish.json','.exit.json','.stdout','.stderr')
    need(all({p.name.removesuffix(s) for p in commands.glob('*'+s)} == names for s in extensions) and
         len(names) + 2 == len(debits), 'fresh native receipt membership')
    previous = None
    for i, name in enumerate(sorted(names, key=lambda n:read(commands,n+'.start')),1):
        argv = read(commands,name+'.command')
        check(old,name,argv)
        start = read(commands,name+'.dispatch')
        finish = read(commands,name+'.finish')
        debit = debits[i+1]
        need(start['ordinal'] == i and start['argv'] == debit['command'] == argv and
             debit['reserved_at'] <= read(commands,name+'.start') == start['clock']['wall'] and
             finish['clock']['wall'] <= capture['finished'] and
             finish['exit_code'] == read(commands,name+'.exit') == 0 and
             0 <= elapsed(start['clock'],finish['clock']) <= 30 and 0 < start['timeout_seconds'] <= 30,
             'fresh native dispatch, clock or result')
        if previous: elapsed(previous,start['clock'])
        previous = finish['clock']
        body = json.loads((commands/(name+'.stdout')).read_bytes())
        if name.startswith(('activity-','node-activity-')):
            label,page = name.rsplit('-',1)
            need(read(root,label)['pages'][int(page)] == {'url':argv[-1],'body':body,'exit_code':0},
                 'fresh activity native page differs')
        else:
            need(read(root,name) == body, 'fresh native response differs')


def full_grade(record):
    """Recompute from primary bytes during preparation and actual qualification."""
    import prospective
    import task_budget
    from m2_completion_capture import verify as verify_policy
    from m2_recovery_lifecycle import aggregate
    from prospective_io import checked,read

    old = value(record['previous_plan'])
    failure = value(record['failure'])
    validate_defect(old,failure,record)
    events = stage_events(old,failure,record)
    counts = task_prefix(old,failure)
    lifecycle = value(failure['normal_lifecycle'])
    campaign = Path(old['m2_recovery']['campaigns'][0]['campaign'])
    need(value(failure['replay']) == lifecycle == aggregate(old,campaign) and
         lifecycle['normal_lifecycle_admitted'] and not lifecycle['fallback_only'] and
         lifecycle['model_requests'] == lifecycle['evaluated_cells'] == 0, 'normal lifecycle independent replay')
    need(task_budget.audit(old,at=value(failure['failed_result'])['finished']) == counts, 'settlement replay')
    entry = value(failure['post_lifecycle_entry'])
    need(entry['candidate'] == old['candidate'] and entry['lifecycle'] == failure['normal_lifecycle'],
         'original post-lifecycle entry')
    prior_root = bound(entry['collection']).parent
    prior = checked(prior_root,'COLLECTION.json')
    prior_reader = lambda name:read(prior_root,name)
    prior_end = max(prior_reader(k)['finished'] for k in ('activity','node-activity','collection'))
    need(prior['origin'] == record['previous_plan'] and prior['collection_complete'] and
         prior['authority'] == old['task_budget']['authority'] and
         entry['earliest_entry'] == prior_end + 1800 and
         value(failure['dispatch'])['at'] >= entry['earliest_entry'] and
         entry['state'] == prospective.current_state(old,prior_reader,'Stopped') and
         entry['activity'] == prospective.activity(old,prior_reader,prior['finished'],
                                      prior=lifecycle['activity']['event_hashes']) and entry['activity']['audit_complete'],
         'original stopped research entry or cooldown differs')
    verify_policy(old,prior_root)
    root = bound(record['collection']).parent
    capture = checked(root,'COLLECTION.json')
    reader = lambda name:read(root,name)
    need(capture['collection_complete'] and capture['authority'] == old['task_budget']['authority'] and
         capture['origin'] == record['previous_plan'] and reader('collection')['started'] >
         value(failure['failed_result'])['finished'], 'successor collection must follow launcher rejection')
    collection_commands(old,root,capture,events)
    verify_policy(old,root)
    state = prospective.current_state(old,reader,'Stopped')
    activity = prospective.activity(old,reader,capture['finished'],prior=entry['activity']['event_hashes'])
    need(activity['audit_complete'], 'fresh unexplained activity')
    reference = max(reader(k)['finished'] for k in ('collection','activity','node-activity'))
    return {'version':VERSION,'errors':[],'eligible':True,'state_valid':True,'activity_complete':True,
            'previous_candidate':old['candidate'],'state':state,'activity':activity,'accounting':counts,
            'prior_startups':counts['cumulative_startups'],'prior_running_seconds':counts['running_seconds'],
            'power_verified_at':reader('collection')['finished'],'cooldown_reference':reference,
            'earliest_successor_entry':reference+1800,'historical_audit_recertified':False,
            'historical_uncertainty_unchanged':True,'retained_costs_carried_once':True,
            'research_startup_dispatched':False,'research_settlement_required':False}


def verify_archive(archive, members):
    with ZipFile(bound(archive)) as z:
        need(len(z.namelist()) == len(members) and set(z.namelist()) == set(members),
             'sealed run, fresh collection or generated cache archive membership')
        for name, item in members.items():
            need(digest(z.read(name)) == item['sha256'], 'sealed canonical evidence differs')


def prepare(previous_plan_ref, failure_ref, collection_ref, destination, entry_path):
    """Seal an evidence snapshot and result independently of prospective plan/candidate bytes."""
    destination = Path(destination)
    home = destination.parent
    failure = value(failure_ref)
    old = value(previous_plan_ref)
    repro = ref(home/'REPRODUCTION.json')
    attribution = ref(bound(value(repro)['program']).parent/'TRACE.json')
    record = {'version':VERSION,'previous_plan':previous_plan_ref,'failure':failure_ref,
              'collection':collection_ref,'reproduction':repro,'attribution':attribution}
    result = full_grade(record)
    members = archive_members(old,failure,record)
    archive = home/'PREALLOCATION_EVIDENCE.zip'
    if not archive.exists():
        with ZipFile(archive,'x',compression=ZIP_DEFLATED,compresslevel=1) as z:
            for name,item in sorted(members.items()):
                z.writestr(name,bound(item).read_bytes())
    record['evidence_archive'] = ref(archive)
    verify_archive(record['evidence_archive'],members)
    history = {'version':VERSION,'bindings':dict(record),'canonical_members':len(members),'handoff':result}
    def publish(path, data):
        if Path(path).exists():
            need(json.loads(Path(path).read_bytes()) == data, 'existing successor artifact differs')
        else:save(path,data)
    history_path = home/'PREALLOCATION_HISTORY.json'
    publish(history_path,history)
    record['history'] = ref(history_path)
    publish(destination,record)
    publish(Path(entry_path),result)
    return result


def activity_reference(collection):
    capture = value(collection)
    path = Path(collection['path']).with_name('activity.json')
    return value({'path':str(path),'sha256':capture['files']['activity.json']})


def verify(plan, record, *, independent=False):
    need(record['version'] == VERSION and plan['task_activation'] == 2 and plan['task_budget']['version'] == TASK
         and record == value(plan['m2_recovery']['replacement']), 'completion successor version, candidate or record')
    for item in [plan['m2_recovery']['replacement'], *(record[k] for k in REFS)]:
        need(plan['closure'].get(item['path'],{}).get('sha256') == item['sha256'],
             'successor proof outside new closure')
        bound(item)
    history = value(record['history'])
    need(history['version'] == VERSION and history['bindings'] == {k:v for k,v in record.items() if k != 'history'},
         'sealed successor history binding')
    old = value(record['previous_plan'])
    need(plan['candidate'] != old['candidate'] and plan['m12']['stage_ledger'] == old['m12']['stage_ledger'] and
         all(plan[k] == old[k] for k in ('m2','task_budget','owner','subscription_id','tenant_id',
                 'user_object_id_sha256','resource_inventory','group_inventory','azure_context')),
         'successor changed science, stage, owner or scope')
    failure = value(record['failure'])
    stage_events(old,failure,record)
    counts = task_prefix(old,failure)
    result = history['handoff']
    need(result['previous_candidate'] == old['candidate'] and result['accounting'] == counts and
         result['prior_startups'] == counts['cumulative_startups'] and
         result['prior_running_seconds'] == counts['running_seconds'] and
         result['earliest_successor_entry'] == result['cooldown_reference'] + 1800 and
         result['eligible'] and result['activity']['audit_complete'] and
         not result['research_startup_dispatched'] and not result['research_settlement_required'],
         'preallocation handoff or original clocks')
    if independent:
        corrected_source = value(plan['production_qualification']['source_freeze'])['files']
        for name in ('scripts/p4/preflight.sh','scripts/p5/management.sh'):
            changed = ref(ROOT/name)
            need(corrected_source[name]['sha256'] == plan['closure'][changed['path']]['sha256'] ==
                 changed['sha256'] != old['closure'][changed['path']]['sha256'],
                 'corrected Gate B source outside successor freeze')
        members = archive_members(old,failure,record)
        verify_archive(record['evidence_archive'],members)
        need(len(members) == history['canonical_members'] and result == full_grade(record),
             'independent successor history replay differs')
    return result
