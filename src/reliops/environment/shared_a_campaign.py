"""Finite P5 accounting. Pure state transitions; no infrastructure dispatch."""
import copy
import math

VERSION = 'shared-a-campaign-v1'
P7_VERSION = 'p7-campaign-v1'
M2_VERSION = 'm2-campaign-v1'
M2_SUCCESSOR_VERSION = 'm2-campaign-v2'
MECHANISMS = ('selector', 'numeric')
# Component arithmetic is shared by admission, the controller and the packet.
COMPONENTS = {'startup_publication':2700, 'provider_readiness':120,
              'installation':720, 'seeding':240, 'healthy_preflight':120, 'healthy_gateway_gate':120,
              'activation':120, 'actor':600, 'termination_grace':60, 'settle':15,
              'independent_grade':120, 'reset':480, 'final_witness_cleanup':480,
              'emergency_cleanup':480, 'shutdown':600, 'post_stop_audit':1500}
RESERVATION = sum(COMPONENTS[k] for k in ('activation','actor','termination_grace','settle',
                  'independent_grade','reset','final_witness_cleanup','emergency_cleanup','shutdown'))
SETUP_RESERVATION = RESERVATION + sum(COMPONENTS[k] for k in
                                    ('installation','seeding','healthy_preflight','healthy_gateway_gate'))


def need(value, reason):
    if not value:
        raise ValueError(reason)


def elapsed(anchor, current):
    need(anchor['boot_id'] == current['boot_id'], 'clock epoch changed')
    spans = [current[k]-anchor[k] for k in ('wall', 'monotonic', 'boottime')]
    need(all(math.isfinite(n) for n in spans) and min(spans[1:]) >= 0, 'clock regression')
    return max(spans)


def initial(candidate, owner):
    need(bool(candidate) and bool(owner), 'candidate and owner required')
    return {'version':VERSION,'candidate':candidate,'owner':owner,'campaigns':[],
            'attempts':[],'witnesses':[],'pending_reset':None,'closed':False}


def initial_p7(candidate,owner):
    return initial(candidate,owner)|{'version':P7_VERSION}


def initial_m2(candidate,owner):
    return initial(candidate,owner)|{'version':M2_VERSION}


def initial_m2_successor(candidate,owner):
    return initial(candidate,owner)|{'version':M2_SUCCESSOR_VERSION}


def advance(state, action, *, clock, **data):
    """Persist the returned state BEFORE the corresponding external dispatch.

    A failed setup consumes its slot. An interrupted intent cannot be resumed.
    The reducer is replayed by the supervisor and admission checker.
    """
    s = copy.deepcopy(state)
    p7=s['version']==P7_VERSION
    m2=s['version'] in (M2_VERSION,M2_SUCCESSOR_VERSION)
    cap=12 if m2 else 4 if p7 else 2
    campaigns_cap=4 if s['version']==M2_SUCCESSOR_VERSION else 16 if m2 else cap
    need(s['version'] in (VERSION,P7_VERSION,M2_VERSION,M2_SUCCESSOR_VERSION) and data.pop('candidate', s['candidate']) == s['candidate'], 'candidate changed')
    if action == 'fail':
        s['closed'] = True
        s['failure'] = data['reason']
        return s
    need(not s['closed'], 'batch closed')
    if action == 'campaign':
        need(len(s['campaigns']) < campaigns_cap and not s['pending_reset'], 'startup cap or active predecessor reset')
        if p7 or m2:need(len(s['attempts'])<cap,'campaign without eligible cell')
        need(not s['campaigns'] or s['campaigns'][-1]['shutdown_verified'], 'prior shutdown unverified')
        need(data['gate_a'] is True and data['owner'] == s['owner'], 'management gate/owner missing')
        s['campaigns'].append({'anchor':clock,'shutdown_verified':False,'gate_a':True})
        return s
    need(s['campaigns'] and not s['campaigns'][-1]['shutdown_verified'], 'no active campaign')
    campaign = s['campaigns'][-1]
    age = elapsed(campaign['anchor'], clock)
    need(age < 7200, 'campaign deadline')
    if action == 'attempt':
        need(len(s['attempts']) < cap and age < 5400 and 7200-age >= SETUP_RESERVATION, 'attempt/cutoff/reservation limit')
        need(not s['attempts'] or s['attempts'][-1]['disposition'] == 'valid', 'unresolved/failed prior attempt')
        index = len(s['attempts'])
        if p7 or m2:
            if m2: from reliops.agent.m2_protocol import ORDER
            else: from reliops.agent.p7_policy import ORDER
            need((data['mechanism'],data.get('condition'))==ORDER[index],'P7 frozen cell order')
        else:need(data['mechanism'] == MECHANISMS[index], 'mechanism order')
        if s['pending_reset']:
            need(elapsed(s['pending_reset']['anchor'],clock) < 480, 'reset clock expired')
        s['attempts'].append({'mechanism':data['mechanism'],'root':data['root'],
                              'campaign':len(s['campaigns']),'disposition':'intent'})
        if p7 or m2:s['attempts'][-1]['condition']=data['condition']
    elif action == 'inject':
        need(s['attempts'] and s['attempts'][-1]['disposition']=='intent', 'no injection slot')
        need(not s['pending_reset'] and data['gate_b'] is True, 'reset/application gate missing')
        need(age < 5400 and 7200-age >= RESERVATION, 'injection cutoff/reservation')
        s['attempts'][-1]['disposition'] = 'injected'
    elif action == 'result':
        need(s['attempts'] and s['attempts'][-1]['disposition'] in ('intent','injected'), 'no open attempt')
        s['attempts'][-1]['disposition'] = data['disposition']
        s['attempts'][-1]['outcome'] = data.get('outcome')
        if data['disposition'] != 'valid':
            s['closed'] = True
        else:
            need(data['export_verified'] is True and data['audit_verified'] is True, 'export/audit absent')
            # Use the controller's original cleanup clock, never result time.
            need(elapsed(data['reset_anchor'],clock) <= 480, 'reset clock expired')
            s['pending_reset'] = {'anchor':data['reset_anchor'],'root':s['attempts'][-1]['root']}
    elif action == 'reset':
        need(s['pending_reset'] and data['previous'] == s['pending_reset']['root'], 'wrong predecessor')
        need(data['verified'] is True and elapsed(s['pending_reset']['anchor'],clock) <= 480, 'fresh reset failure')
        s['pending_reset'] = None
    elif action == 'witness':
        need(s['pending_reset'] and len(s['witnesses']) < campaigns_cap and 7200-age >= 480, 'witness cap/reservation')
        if p7 or m2:need(not any(w['campaign']==len(s['campaigns']) for w in s['witnesses']),'P7 witness per campaign cap')
        need(not s['witnesses'] or s['witnesses'][-1]['cleaned'], 'unresolved witness')
        s['witnesses'].append({'root':data['root'],'campaign':len(s['campaigns']),'cleaned':False})
    elif action == 'witness_clean':
        need(s['witnesses'] and not s['witnesses'][-1]['cleaned'] and not s['pending_reset'] and data['verified'] is True, 'witness cleanup incomplete')
        s['witnesses'][-1]['cleaned'] = True
    elif action == 'shutdown':
        need(not s['pending_reset'] and all(w['cleaned'] for w in s['witnesses']), 'cannot park reset or witness')
        need(data['independent_verified'] is True, 'independent shutdown missing')
        campaign['shutdown_verified'] = True
        campaign['shutdown_evidence'] = data.get('evidence')
    else:
        raise ValueError('unknown campaign transition')
    return s
