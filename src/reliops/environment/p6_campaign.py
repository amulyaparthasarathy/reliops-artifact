"""Frozen serial P6 admission and correction policy; no cloud operations."""
import re

VERSION='p6-campaign-v1'
# Full incident phase reservations, then the ORIGINAL predecessor reset window.
# Witness cleanup is additional; witness initialization must fit the reset window.
PHASE_CAPS={'install':720,'seed':240,'healthy':120,'activation':120,
            'helpers_actor_revoke_settle':855,'grade':120,'reset_through_successor':480,
            'witness_controls':180,'witness_cleanup':480}
PAIR_SECONDS=sum(PHASE_CAPS.values())


class Supervisor:
    def __init__(self,names):
        if len(names)!=4 or len(set(names))!=4 or not all(re.fullmatch(r'reliops-p4-[a-f0-9]{20}',n) for n in names):
            raise ValueError('exactly_four_opaque_names_required')
        self.names=names;self.attempts=0;self.state='ready';self.correction_deadline=None

    def admit(self,elapsed):
        if self.state!='ready' or self.attempts>=2 or elapsed+PAIR_SECONDS>5400:
            raise ValueError('attempt_admission_closed')
        self.attempts+=1;self.state='active'
        return self.names[2*(self.attempts-1)]

    def dispose(self,classification):
        if self.state!='active' or classification not in ('valid','recoverable_harness_defect'):
            self.state='closing'
            raise ValueError('terminal_disposition')
        self.pending=classification;self.state='reset'
        return self.names[2*(self.attempts-1)+1]

    def witness(self,passed,elapsed):
        if self.state!='reset' or not passed or elapsed>=5400:
            self.state='closing';raise ValueError('reset_incomplete')
        if self.pending=='valid':self.state='complete'
        elif self.attempts==1:
            self.state='correction';self.correction_deadline=elapsed+600
        else:self.state='closing'
        return self.state

    def corrected(self,elapsed,safety_unchanged,validated):
        if (self.state!='correction' or elapsed>=self.correction_deadline or
                elapsed+PAIR_SECONDS>5400 or not safety_unchanged or not validated):
            self.state='closing';raise ValueError('correction_not_admitted')
        self.state='ready'

    def close(self):
        self.state='closing'
