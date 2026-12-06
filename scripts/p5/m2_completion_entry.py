"""New-stage prequalification against the byte-bound PR 53 final collection."""
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import time

from collect_readiness import Collector, collect_common
from m12_plan import bound, need, load, ROOT
from m2_doc_access import SOURCES
from production_preactivation import ref, save
from prospective_io import checked, read, seal, transition, credential_evidence
from reliops.experiments import m2_completion_policy as policy, m2_completion_reads as meter
from reliops.experiments.m12_stage import Stage
from scoped_reads import check


def predecessor(stage, *, historical=False):
    first = stage.policy(historical=historical)
    h = first['predecessor']
    retired = policy.read(h['anchors']['retirement'])
    plan = policy.read(retired['plan'])
    present = policy.read(retired['present_closeout'])
    need(present['candidate'] == plan['candidate'] and present['research_admitted'] is False
         and present['historical_audit_recertified'] is False, 'retired candidate disposition')
    return retired, plan, present


def validate_prior(plan, present):
    import prospective
    root = bound(present['collection']).parent
    capture = checked(root, 'COLLECTION.json')
    c = Path(plan['campaign_paths'][0])
    reader = lambda key: read(root, key)
    state = prospective.current_state(plan, reader, 'Stopped')
    activity = prospective.activity(plan, reader, capture['finished'],
        transitions=[transition(plan, c, 'start'), transition(plan, c, 'stop')],
        prior=checked(c,'prospective-baseline.json')['activity']['event_hashes'],
        credential=credential_evidence(plan,c), credential_required=True)
    need(state == present['state'] and activity == present['activity'] and activity['audit_complete'],
         'retired present-state proof replay differs')
    return capture


class MeteredCollector(Collector):
    def request(self, label, args, optional=False):
        check(self.plan, label, args)
        meter.debit(self.stage, str(self.root), args, kind='primary')
        return super().request(label,args,optional)


def collect(stage_path, root, ordinal=1):
    """Initial fresh pass. All carried obligations must independently pass on sealed proof.

    A newly observed obligation cannot consume a query reserved for some other intent.
    The sealed primary collection remains available for a new bounded diagnostic.
    """
    stage = Stage(stage_path)
    try:
        retired, plan, prior = predecessor(stage)
        need(ordinal == 1 and not plan['billing_query'], 'initial completion entry binding')
        origin = bound(prior['collection']).parent.parent/'READ_PLAN.json'
        disabled = json.loads(origin.read_bytes())
        need(disabled == plan | {'owner_approved':False,
             'shared_a':plan['shared_a'] | {'execution_enabled':False}}, 'disabled historical collection context')
        from m2_recovery_access import current_static, historical_static
        expected = current_static(plan, historical_static(plan))
        cidrs = expected['aks-before']['apiServerAccessProfile']['authorizedIpRanges']
        need(len(cidrs) == 1 and ipaddress.ip_network(cidrs[0]).prefixlen == 32, 'historical API range')
        validate_prior(plan, prior)
        rule = plan['m2_recovery']['access']
        from trusted_env import build
        env = build(disabled,origin,root)
        os.environ['P5_PLAN'] = str(origin)
        root.mkdir(mode=0o700)
        with load('completion_entry_leases', ROOT/'scripts/m2/launch.py').leases(plan):
            window = meter.window(stage, ordinal)
            # 2 egress + 14 fixed state + 4 child pages + 40 activity pages.
            # Reserve the inherited complete-pass margin, with Q=0 after the full replay above.
            parent = meter.open_parent(stage,ordinal=ordinal,phase='handoff',root=root,primary=62,
                                       deadline=window['deadline'],window=window['window'],intents=[])
            save(root/'reservation.json',parent)
            try:
                addresses = []
                for index,url in enumerate(SOURCES,1):
                    cmd = [str(bound(rule['curl'])),'-q','-4','--fail','--silent','--show-error','--max-time','10',url]
                    intent = meter.debit(stage,str(root),cmd,kind='primary')
                    result = subprocess.run(cmd,env=env,capture_output=True,timeout=12)
                    save(root/f'egress-{index}.json',{'intent':intent,'ended':time.time(),'code':result.returncode,
                                                      'stdout':result.stdout.decode(),'stderr':result.stderr.decode()})
                    if result.returncode == 0 and len(result.stdout) <= 128:
                        addr = ipaddress.ip_address(result.stdout.decode().strip())
                        if addr.version == 4 and addr.is_global: addresses.append(str(addr)+'/32')
                collector = MeteredCollector(disabled,root)
                collector.stage = stage
                collect_common(collector,disabled['activity_anchor_epoch'])
                seal(root,'COLLECTION.json',{'version':'m2-doc-completion-prequalification-v1',
                     'origin':ref(origin),'authority':stage.events[0]['authority'],'ordinal':ordinal,
                     'collection_complete':True,'egress':{'sources_agree':len(addresses)==2 and len(set(addresses))==1,
                     'matches_saved_binding':addresses==cidrs*2},'finished':time.time(),'qualified_candidate':False})
                meter.close_parent(stage,str(root),ref(root/'COLLECTION.json'))
            except BaseException as error:
                save(root/'FAILURE.json',{'error':str(error),'completed':time.time(),'power_mutations':0})
                meter.close_parent(stage,str(root),ref(root/'FAILURE.json'))
                raise
    finally:
        stage.close()


def verify_initial_commands(stage, root, plan, capture):
    """Join each scoped debit to its original native command and body."""
    from m2_recovery_access import current_static, historical_static
    grouped = [e for e in stage.events if e.get('parent') == str(root)]
    parent, = [e for e in grouped if e['event'] == meter.OPEN]
    debits = [e for e in grouped if e['event'] == meter.READ]
    need(parent == read(root,'reservation') and parent['phase'] == 'handoff'
         and parent['ordinal'] == capture['ordinal'] == 1 and parent['intents'] == []
         and parent['primary'] == 62 and all(e['kind']=='primary' for e in debits),
         'initial pass scope and reservation')
    addresses = []
    curl = bound(plan['m2_recovery']['access']['curl'])
    for index,url in enumerate(SOURCES,1):
        response = read(root,'egress-'+str(index))
        debit = debits[index-1]
        need(response['intent'] == debit and debit['command'] ==
             [str(curl),'-q','-4','--fail','--silent','--show-error','--max-time','10',url]
             and debit['reserved_at'] <= response['ended'] <= parent['deadline']
             and response['code'] == 0 and len(response['stdout'].encode()) <= 128, 'egress receipt differs')
        addr = ipaddress.ip_address(response['stdout'].strip())
        need(addr.version == 4 and addr.is_global, 'egress source response')
        addresses.append(str(addr)+'/32')
    expected = current_static(plan,historical_static(plan))['aks-before']['apiServerAccessProfile']['authorizedIpRanges']
    need(capture['egress'] == {'sources_agree':len(set(addresses))==1,
         'matches_saved_binding':addresses==expected*2}, 'initial effective binding')
    commands = root/'readiness-commands'
    names = {p.name.removesuffix('.command.json') for p in commands.glob('*.command.json')}
    need(all({p.name.removesuffix(ext) for p in commands.glob('*'+ext)} == names
             for ext in ('.exit.json','.start.json','.stdout','.stderr')), 'initial native receipt set')
    ordered = sorted(names,key=lambda name:read(commands,name+'.start'))
    need(len(debits) == len(ordered)+2,'initial primary debit count')
    for name,debit in zip(ordered,debits[2:]):
        argv = read(commands,name+'.command')
        check(plan,name,argv)
        need(debit['command'] == argv and debit['reserved_at'] <= read(commands,name+'.start') <= capture['finished']
             and read(commands,name+'.exit')==0,'initial command/dispatch binding')
        body = json.loads((commands/(name+'.stdout')).read_bytes())
        if name.startswith(('activity-','node-activity-')):
            label,page = name.rsplit('-',1)
            need(read(root,label)['pages'][int(page)] == {'url':argv[-1],'body':body,'exit_code':0},
                 'initial native activity page differs')
        else:
            need(read(root,name)==body,'initial native read body differs')
    need(capture['finished'] <= parent['deadline'], 'initial collection deadline')

def grade(stage_path, collection):
    import prospective
    stage = Stage(stage_path)
    try:
        _, plan, prior = predecessor(stage,historical=True)
        validate_prior(plan,prior)
        root = bound(collection).parent
        capture = checked(root,'COLLECTION.json')
        closes = [e for e in stage.events if e['event']==meter.CLOSE and e['parent']==str(root)]
        need(len(closes)==1 and closes[0]['evidence']==collection and capture['authority']==stage.events[0]['authority'],
             'new prequalification missing stage receipts')
        verify_initial_commands(stage,root,plan,capture)
        reader = lambda key: read(root,key)
        current = prospective.current_state(plan,reader,'Stopped')
        need(capture['collection_complete'] and reader('collection')['started'] >
             policy.read(prior['collection'])['finished'], 'collection predates predecessor')
        activity = prospective.activity(plan,reader,capture['finished'],prior=prior['activity']['event_hashes'])
        need(activity['audit_complete'] and capture['egress']['sources_agree'], 'entry activity or egress incomplete')
        end = max(reader(k)['finished'] for k in ('activity','node-activity','collection'))
        return {'version':'m2-doc-completion-entry-v1','eligible':True,'state_valid':True,'activity_complete':True,
                'errors':[],'state':current,'activity':activity,'prior_startups':31,'prior_running_seconds':stage.events[0]['predecessor']['running_seconds'],
                'power_verified_at':reader('collection')['finished'],'cooldown_reference':end,'earliest_successor_entry':end+1800,
                'historical_audit_recertified':False,'retained_costs_carried_once':True}
    finally:stage.close()
