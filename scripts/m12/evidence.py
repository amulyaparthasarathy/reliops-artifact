"""Join prospective projections to actual saved native captures before admission."""
import json
import io
import pathlib
import sys
import tarfile
from reliops.gateway.contract import digest
from reliops.evaluation.p4_recovery import require

ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'infra/socialnetwork'))
import protected_records


def read(path):return json.loads(path.read_bytes())


def native_operations(raw):
    result={}
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as archive:
        members={}
        for member in archive.getmembers():
            name=member.name.removeprefix('./')
            require(name not in members,'duplicate native export member')
            members[name]=member
        for phase in ('healthy_preflight','fault_activation','final_grade'):
            result[phase]={}
            for key in ('attempt','dispatch','response'):
                member=members[phase+'.'+key+'.json']
                require(member.isfile() and member.size<=32768,'native phase export type/size')
                result[phase]['result' if key=='response' else key]=json.loads(archive.extractfile(member).read())
    return result


def verify_native(root,report,events):
    root=pathlib.Path(root)
    starts={p.name.removesuffix('.native-start.json') for p in root.glob('*.native-start.json')}
    commands={p.name.removesuffix('.command.json') for p in root.glob('*.command.json')}
    require(starts==commands=={p.name.removesuffix('.native-end.json') for p in root.glob('*.native-end.json')},'native command trace incomplete')
    records={}
    for prefix in commands:
        argv=read(root/(prefix+'.command.json'));result=read(root/(prefix+'.result.json'))
        start=read(root/(prefix+'.native-start.json'));end=read(root/(prefix+'.native-end.json'))
        durations=[end[k]-start[k] for k in ('monotonic','boottime')]
        duration=max(durations)
        require(min(durations)>=0 and abs(durations[0]-durations[1])<1 and
                'fsyncUnlock' not in ' '.join(argv) and 'UNPAUSE' not in argv,'native clock/unlock command')
        records[prefix]={'argv':argv,'result':result,'started':start['monotonic'],'finished':end['monotonic'],'duration':duration,
                         'raw':(root/(prefix+'.stdout')).read_bytes(),
                         'input':(root/(prefix+'.stdin')).read_bytes() if (root/(prefix+'.stdin')).exists() else None}
    def command(label):
        matches=[v for k,v in records.items() if k.split('-',1)[1]==label]
        require(len(matches)==1,'missing/duplicate native capture: '+label)
        row=matches[0];require(row['result'].get('returncode')==0,'failed native capture: '+label)
        return row
    exported=command('fixture-state-export')['raw']
    require(exported==(root/'fixture-state.tar.gz').read_bytes() and
            native_operations(exported)==report['native_operations'],'native phase export projection differs')
    workers=[c for c in records.values() if '/fixture/delayed_phase.py' in c['argv']]
    require(len(workers)==3,'native worker dispatch count differs')
    for phase,native in report['native_operations'].items():
        c,=[c for c in workers if json.loads(c['input'])==native['dispatch']]
        responses=[e for e in events if e['event']=='app_response' and e['data']['op_id']==native['dispatch']['op_id']]
        require(c['result'].get('returncode')==0 and json.loads(c['raw'])==responses[0]['data']['response'] and
                c['argv'][-4:]==['python3','/fixture/delayed_phase.py','phase','/dev/stdin'],
                'native worker output/command differs')
    def mongo(label,rows,counts=None):
        c=command(label);lines=c['raw'].decode().strip().splitlines()
        require(len(lines)>=2 and lines[0].startswith('P4COUNT:') and lines[0]==lines[-1],'native Mongo boundary')
        count=int(lines[0].split(':')[1]);parsed=protected_records.parse_records('\n'.join(lines[1:-1])) if len(lines)>2 else []
        kind=label.rsplit('-',1)[-1]
        deployment,db=({'users':('user-mongodb','user'),'posts':('post-storage-mongodb','post')}.get(kind) or
                       (('social-graph-mongodb','social-graph') if 'social' in label else ('user-timeline-mongodb','user-timeline')))
        query=f'var c=db.getSiblingDB("{db}").getCollection("{db}"); print("P4COUNT:"+c.count()); c.find({{}}).sort({{_id:1}}).limit(6).forEach(printjsononeline); print("P4COUNT:"+c.count());'
        require(0<=count<=6 and len(parsed)==count and parsed==rows and
                c['argv'][-7:]==['exec','deployment/'+deployment,'--','mongo','--quiet','--eval',query] and
                report['namespace'] in c['argv'], 'native Mongo rows/query differ')
        if counts is not None:require(counts=={'before':count,'after':count},'native count projection differs')
        return c
    for key,label in (('seed_snapshot','seed-snapshot'),('protected_snapshot','healthy_preflight-after'),('final_snapshot','final_grade-after'),('terminal_snapshot','terminal-snapshot')):
        snap=report[key];require(read(root/(label+'.json'))==snap,'snapshot projection changed')
        for kind in ('users','posts'):
            c=mongo(label+'-'+kind,snap[kind],snap['native_counts'][kind])
            require(snap['capture_started']<=c['started']<=c['finished']<=snap['capture_finished'],'snapshot native clock binding')
    for index,label in enumerate(('fault_activation-after','activation-reconcile-0','activation-reconcile-1')):
        snap=report['activation_absence_captures'][index]
        require(read(root/(label+'.json'))==snap,'absence observation changed')
        for kind in ('users','posts'):
            c=mongo(label+'-'+kind,snap[kind],snap['native_counts'][kind])
            require(snap['capture_started']<=c['started']<=c['finished']<=snap['capture_finished'],'absence native clock binding')
    require(digest(read(root/'pre-retirement-configuration.json'))==report['pre_retirement_configuration_sha256'], 'configuration evidence changed')
    proof=report['retirement'];stores=report['terminal_stores']
    before=read(root/'retirement-before-destruction.json')
    require(all(proof[k]==v for k,v in before.items()),'retirement prefix changed')
    def native_object(value):
        return any(json.loads(c['raw'])==value for c in records.values()
                   if c['result'].get('returncode')==0 and '-o' in c['argv'] and 'json' in c['argv'] and c['raw'].strip())
    require(native_object(read(root/'pre-retirement-configuration.json')),'configuration capture not native')
    for rows in (proof['owned_before'],proof['owned_after_retirement'],proof['pods_after_capture']):
        require(any(json.loads(c['raw']).get('items')==rows for c in records.values()
                    if c['result'].get('returncode')==0 and '-o' in c['argv'] and 'json' in c['argv'] and c['raw'].strip()),'ownership inventory not native')
    require(native_object(proof['namespace_before']),'namespace ownership not native')
    for name,fence in proof['stores'].items():
        c=command('fence-'+name)
        require(c['argv'][-len(fence['argv']):]==fence['argv'] and fence['pod_name'] in c['argv'] and report['namespace'] in c['argv'] and
                fence['started']<=c['started']<=c['finished']<=fence['finished'] and c['duration']<=30,
                'store fence native command/time differs')
        raw=c['raw'].decode().strip()
        if name.endswith('mongodb'):
            response=protected_records.parse_records(raw)[0]
            if isinstance(response.get('lockCount'),dict):response['lockCount']=int(response['lockCount']['$numberLong'])
            require(response==fence['response'],'Mongo fence response differs')
            lock=command('terminal-lock-'+name)
            require(protected_records.parse_records(lock['raw'].decode())[0]==fence['terminal_lock'],'terminal lock projection differs')
        else:
            require(raw==fence['response'],'Redis fence response differs')
            capture=command('terminal-'+name)
            pod,=[r for r in proof['owned_after_retirement'] if r['kind']=='Pod' and r['metadata']['uid']==fence['pod_uid']]
            request=json.loads(capture['input'])
            require(json.loads(capture['raw'])==stores['redis'][name] and
                    request['host']==pod['status']['podIP'] and 0<request['seconds']<=25 and
                    capture['argv'][-3:]==['--','python3','/fixture/terminal_redis.py'] and
                    stores['capture_started']<=capture['started']<=capture['finished']<=stores['capture_finished'],
                    'terminal Redis projection/binding/time differs')
    mongo('protected-social-graph',stores['protected_social_graph'])
    for key in ('social_graph','user_timeline'):
        c=mongo('terminal-'+key,stores[key])
        require(stores['capture_started']<=c['started']<=c['finished']<=stores['capture_finished'],'terminal store time differs')
    for key,prefix,eventname in (('writer_deletes','retire-','writer_delete_intent'),('helper_deletes','retire-helper-','terminal_helper_delete_intent')):
        for name,record in proof[key].items():
            require(read(root/(prefix+name+'.json'))==record,'retirement native delete changed')
            intents=[e['data'] for e in events if e['event']==eventname and e['data']['name']==name]
            require(len(intents)==1 and all(record[k]==v for k,v in intents[0].items()),'retirement delete reservation differs')
    require(not command('namespace-confirm-absent')['raw'].strip() and
            json.loads(command('old-pods-absent')['raw'])==proof['pods_after'],'terminal absence native proof differs')
    require(command('old-pods-absent')['finished']<=proof['namespace_absent_at'],'terminal absence clock differs')
    return {'version':'m12-native-retirement-evidence-v1','verified':True,'command_count':len(commands)}
