"""Twelve-cell reducer with the same finite successful/failed closeout audit."""
from reliops.environment.shared_a_campaign import initial_m2, advance as experimental
from campaign_audit import advance as audited, FAILED_CLOSEOUT
from m12_audit import VERSION


def initial(candidate,owner,audit=False):
    if not audit: raise ValueError('M2 requires finite audit')
    return initial_m2(candidate,owner)|{'audit_version':VERSION,'failed_closeout_audit':FAILED_CLOSEOUT}


def advance(state,action,*,clock,**data):
    return audited(state,action,clock=clock,reducer=experimental,**data)
