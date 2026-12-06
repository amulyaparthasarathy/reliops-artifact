"""One byte-checked historical handoff within one bounded Gate A.

Only immutable predecessor proof is reused. Every current native collection and
activity grade still runs. The scope cannot survive a command or process, and
all closure and sealed predecessor bytes are checked again before each use.
The M2-only version consumes a frozen result that production qualification
independently replays. The legacy version still replays inside this command.
"""
import copy,json,pathlib,time
from m12_plan import digest,need
VERSION='m12-gate-a-replay-scope-v1'


def identity(plan):
    value=copy.deepcopy(plan)
    # These two fields are populated by the same Gate A from its verified prior
    # observation and ledger; neither changes the historical handoff inputs.
    value.pop('prospective_prior_events',None)
    if 'stop_observation' in value:value['stop_observation'].pop('digest',None)
    return digest(value)


class Scope:
    def __init__(self,plan):
        from m2_handoff_replay import SCOPE
        need(plan.get('handoff_replay_policy') in (VERSION,SCOPE) and
             plan.get('m12',{}).get('write_contract',{}).get('version')=='m12-delayed-write-v1',
             'unknown bounded handoff replay policy')
        self.started=time.monotonic();self.active=True;self.identity=identity(plan)
        self.seals=[];self.chains={};self.cycles={}
        # Discover only byte-bound inventory records, not filesystem guesses.
        for name,record in plan['closure'].items():
            path=pathlib.Path(name)
            if 'inventory' not in path.name.lower() or path.suffix!='.json':continue
            raw=path.read_bytes();need(digest(raw)==record['sha256'],'handoff inventory changed')
            value=json.loads(raw)
            if not isinstance(value,dict) or not isinstance(value.get('root'),str) or not isinstance(value.get('files'),dict):continue
            files=value['files']
            if not all(isinstance(v,str) or isinstance(v,dict) and isinstance(v.get('sha256'),str) for v in files.values()):continue
            root=pathlib.Path(value['root']);self.seals.append((root,files))
            for relative in files:
                member=root/relative
                if member.name.startswith('event-') and member.suffix=='.json':
                    self.chains[member.parent]=sorted(x.name for x in member.parent.glob('event-*.json'))
                if member.name=='SHA256.json':
                    self.cycles[member.parent]=json.loads(member.read_bytes())
        if plan['handoff_replay_policy']==VERSION:
            from managed_lifecycle import handoff
            self.result=handoff(plan)
        else:
            from m2_handoff_replay import read
            self.result=read(plan)
        self.use(plan)

    def use(self,plan):
        need(self.active and time.monotonic()-self.started<180 and identity(plan)==self.identity,
             'handoff scope expired, closed or bound to another plan')
        from supervisor import verify_closure
        verify_closure(plan)
        for root,files in self.seals:
            for relative,record in files.items():
                need(not pathlib.Path(relative).is_absolute() and '..' not in pathlib.Path(relative).parts,'handoff inventory path')
                path=root/relative;expected=record if isinstance(record,str) else record['sha256']
                need(not path.is_symlink() and digest(path.read_bytes())==expected,'sealed predecessor changed during Gate A')
        for root,names in self.chains.items():
            need(sorted(x.name for x in root.glob('event-*.json'))==names,'predecessor ledger membership changed')
        for root,files in self.cycles.items():
            actual={str(p.relative_to(root)):digest(p.read_bytes()) for p in root.rglob('*') if p.is_file() and p!=root/'SHA256.json'}
            need(not any(p.is_symlink() for p in root.rglob('*')) and actual==files,'predecessor cycle membership changed')
        return copy.deepcopy(self.result)

    def close(self):self.active=False;self.result=None
