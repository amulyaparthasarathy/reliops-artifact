"""Offline completion of a fully dispatched handoff after local publication failure.

No native request, new window, retry, cached-page substitution or clock restart.
Replay the actual collector with its external requests replaced by exact saved
responses from one pass. Reject any absent/failed dispatch before publication.
"""
import datetime
import json
import pathlib
import tempfile
from unittest.mock import patch
from collect_readiness import Collector,collect_common,save
from reliops.gateway.contract import digest
from readiness_policy import need,activity_url,continuation
from prospective_io import seal


def reconstruct(plan,root,window,failure,dispatch):
    root=pathlib.Path(root)
    need(root.parent==pathlib.Path(window['root']) and failure['type']=='FileNotFoundError' and
         failure['error']=="[Errno 2] No such file or directory: '"+plan['batch_root']+"'" and
         plan['billing_query'] is False,'not a local post-collection publication failure')
    repo=pathlib.Path(__file__).resolve().parents[2]
    for name in ('collect_readiness','handoff_wait','prospective_io'):
        path=repo/'scripts/p5'/(name+'.py')
        need(dispatch['source_hashes']['scripts/p5/'+name+'.py']==digest(path.read_bytes()),'collector changed since native capture')
    finished=datetime.datetime.fromisoformat(failure['at']).timestamp()
    need(0<=finished-window['anchor']['wall']<=170,'original complete collection exceeded time bound')
    commands=root/'readiness-commands'
    names={p.name.removesuffix('.command.json') for p in commands.glob('*.command.json')}
    calls=[json.loads(p.read_bytes()) for p in (pathlib.Path(plan['handoff_budget'])/'calls').glob('call-*.json')]
    reserved={c['label']:c for c in calls if c['root']==str(root)}
    need(names==set(reserved),'native dispatch/reservation membership differs')
    requested=[]
    def read(path):return json.loads(path.read_bytes())
    class Replay(Collector):
        def request(self,label,args,optional=False):
            need(not optional and label in names and label not in requested,'missing/repeated native handoff dispatch')
            need(read(commands/(label+'.command.json'))==args==reserved[label]['command'] and
                 read(commands/(label+'.exit.json'))==0,'failed/changed native handoff request')
            need(0<=reserved[label]['age']<1500 and window['anchor']['wall']<=read(commands/(label+'.start.json'))<=finished,
                 'native handoff clock differs')
            requested.append(label)
            return read(commands/(label+'.stdout')),0
        def activity(self,label,group,anchor):
            value=read(root/(label+'.json'))
            need(window['anchor']['wall']<=value['started']<=value['end']<=value['finished']<=finished and
                 value['start']==plan['prospective']['history_start'],'activity observation clock differs')
            first=activity_url(plan['subscription_id'],group,value['start'],value['end']);url=first
            for i,page in enumerate(value['pages']):
                need(page['url']==url and page['exit_code']==0,'native activity chain differs')
                body,_=self.request(label+'-'+str(i),['az','rest','--method','get','--url',url])
                need(body==page['body'],'activity body differs')
                url=body.get('nextLink')
                if url:continuation(url,first)
                else:need(i==len(value['pages'])-1,'extra activity pages')
            need(value['pages'] and not url,'incomplete activity chain')
            save(self.root/(label+'.json'),value)
        def billing(self):save(self.root/'billing.json',{'status':'not_requested','billed_usd':None,'current_billed_spend':'unavailable'})
    readback=read(commands/'aks-before.start.json')
    with tempfile.TemporaryDirectory() as temp:
        collector=Replay.__new__(Replay);collector.root=pathlib.Path(temp);collector.plan=plan;collector.started=window['anchor']['wall']
        with patch('time.time',side_effect=[readback,finished]),patch('subprocess.run',side_effect=AssertionError('offline publication must not dispatch')):
            collect_common(collector,plan['activity_anchor_epoch'])
        need(set(requested)==names,'extra native dispatch outside complete collector')
        need(requested==[k for k in sorted(reserved,key=lambda k:reserved[k]['sequence'])],'native command order differs')
        for p in collector.root.glob('*.json'):
            if p.name not in ('billing.json','collection.json'):
                need(p.read_bytes()==(root/p.name).read_bytes(),'native read projection differs: '+p.name)
        return {name:read(collector.root/(name+'.json')) for name in ('billing','collection')}|{
            'proof':{'version':'m12-handoff-publication-v1','native_dispatches':len(requested),'additional_reads':0,
                     'window_anchor':window['anchor'],'original_failure':failure,'readback_source':'aks-before.start.json',
                     'completion_upper_bound_source':'original local publication failure timestamp',
                     'started_source':'original enclosing window anchor','partial_chains_combined':False}}


def publish(plan,root,window,failure,dispatch):
    value=reconstruct(plan,root,window,failure,dispatch);root=pathlib.Path(root)
    need(not any((root/name).exists() for name in ('billing.json','collection.json','capture.json','publication-correction.json')),
         'publication receipt already exists')
    save(root/'billing.json',value['billing']);save(root/'collection.json',value['collection'])
    save(root/'publication-correction.json',value['proof'])
    seal(root,'capture.json',{'version':'p5-operational-capture-v2','evaluated':value['collection']['finished'],
          'full':True,'cached_state_source':None,'experimental_gate':False,
          'window_age':value['collection']['finished']-window['anchor']['wall'],
          'publication_correction':True,'published_at':datetime.datetime.now(datetime.timezone.utc).isoformat()})
    return value['proof']
