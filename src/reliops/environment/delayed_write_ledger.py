"""Separate durable reader/writer for the prospective activation contract."""
import os
import time

from reliops.environment.p4_ledger import Ledger as HistoricalLedger, validate_chain
from reliops.environment.delayed_write import Operation, VERSION
from reliops.gateway.contract import digest, encode
from reliops.gateway.journal import utc


class Ledger(HistoricalLedger):
    def __init__(self, path, episode_id, initialization_id):
        super().__init__(path, episode_id, initialization_id)
        if any(e['version'] != VERSION for e in self.events):
            self.close()
            raise ValueError('historical ledger cannot use prospective reader')

    def append(self, event, **fields):
        item = {'version': VERSION, 'sequence': len(self.events)+1,
                'previous': self.events[-1]['sha256'] if self.events else '0'*64,
                'episode_id': self.episode, 'initialization_id': self.initialization,
                'utc': utc(), 'monotonic': time.monotonic(), 'event': event, 'data': fields}
        item['sha256'] = digest(item)
        raw = encode(item)+b'\n'
        while raw:
            raw = raw[os.write(self.fd, raw):]
        os.fsync(self.fd)
        self.events.append(item)
        return item

    def reserve(self, operation):
        op = Operation.model_validate(operation)
        if op.episode_id != self.episode or op.initialization_id != self.initialization or op.deadline_monotonic <= time.monotonic():
            raise ValueError('stale operation binding/deadline')
        if op.phase not in ('healthy_preflight','fault_activation','final_grade'):
            raise ValueError('seed is separately reserved by unchanged native fixture')
        prior = [e['data']['operation'] for e in self.events if e['event'] == 'app_intent']
        if any(p['phase'] == op.phase or p['op_id'] == op.op_id or p['token'] == op.token for p in prior):
            raise ValueError('phase operation/token already spent; never retry')
        if (op.endpoint != 'http://nginx-thrift:8080/api/post/compose' or op.target != 'p2_alice' or
                op.payload != {'post_type':'0','text':'ReliOps P4 '+op.token} or
                op.actor != ('independent_grader' if op.phase == 'final_grade' else 'trusted_controller') or
                op.expected_effect != ('absent_at_capture' if op.phase == 'fault_activation' else 'complete')):
            raise ValueError('operation differs from prospective phase contract')
        return self.append('app_intent', operation=op.model_dump())


def validate(events):
    validate_chain(events)
    if not events or any(e['version'] != VERSION for e in events):
        raise ValueError('prospective ledger version required')
    return events
