"""Finite P5 accounting. Pure state transitions; no infrastructure dispatch."""
import copy
import math

VERSION = 'p5-campaign-v1'
M1_VERSION = 'm1-campaign-v1'
M1_AMENDED_VERSION = 'm1-campaign-v2'
M1_ORDER = ('selector',) * 3 + ('numeric',) * 3
MECHANISMS = ('selector', 'selector', 'selector', 'numeric')
RESERVATION = 1515 + 480 + 600
# Installation, seed, preflight, trusted gateway gate, and the post-injection
# reservation. Actual elapsed time, never this estimate, governs reset proof.
SETUP_RESERVATION = 720 + 240 + 120 + 120 + RESERVATION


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


def advance(state, action, *, clock, **data):
    """Persist the returned state BEFORE the corresponding external dispatch.

    A failed setup consumes its slot. An interrupted intent cannot be resumed.
    The reducer is replayed by the supervisor and admission checker.
    """
    s = copy.deepcopy(state)
    m1 = s['version'] in (M1_VERSION, M1_AMENDED_VERSION)
    order = M1_ORDER if m1 else MECHANISMS
    setup_reserve = 4155 if m1 else SETUP_RESERVATION
    activation_reserve = 2955 if m1 else RESERVATION
    campaign_cap = 16 if s['version'] == M1_AMENDED_VERSION else 8 if m1 else 2
    need(s['version'] in (VERSION, M1_VERSION, M1_AMENDED_VERSION) and data.pop('candidate', s['candidate']) == s['candidate'], 'candidate changed')
    if action == 'fail':
        s['closed'] = True
        s['failure'] = data['reason']
        return s
    need(not s['closed'], 'batch closed')
    if action == 'campaign':
        if m1: need(len(s['attempts']) < 6, 'M1 has no unallocated cycle')
        need(len(s['campaigns']) < campaign_cap and not s['pending_reset'], 'startup cap or active predecessor reset')
        need(not s['campaigns'] or s['campaigns'][-1]['shutdown_verified'], 'prior shutdown unverified')
        need(data['gate_a'] is True and data['owner'] == s['owner'], 'management gate/owner missing')
        s['campaigns'].append({'anchor':clock,'shutdown_verified':False,'gate_a':True})
        return s
    need(s['campaigns'] and not s['campaigns'][-1]['shutdown_verified'], 'no active campaign')
    campaign = s['campaigns'][-1]
    age = elapsed(campaign['anchor'], clock)
    need(age < 7200, 'campaign deadline')
    if action == 'attempt':
        need(len(s['attempts']) < len(order) and age < 5400 and 7200-age >= setup_reserve, 'attempt/cutoff/reservation limit')
        need(not s['attempts'] or s['attempts'][-1]['disposition'] == 'passed', 'unresolved/failed prior attempt')
        index = len(s['attempts'])
        need(data['mechanism'] == order[index], 'mechanism order')
        if s['pending_reset']:
            need(elapsed(s['pending_reset']['anchor'],clock) < 480, 'reset clock expired')
        s['attempts'].append({'mechanism':data['mechanism'],'root':data['root'],
                              'campaign':len(s['campaigns']),'disposition':'intent'})
    elif action == 'inject':
        need(s['attempts'] and s['attempts'][-1]['disposition']=='intent', 'no injection slot')
        need(not s['pending_reset'] and data['gate_b'] is True, 'reset/application gate missing')
        need(age < 5400 and 7200-age >= activation_reserve, 'injection cutoff/reservation')
        s['attempts'][-1]['disposition'] = 'injected'
    elif action == 'result':
        need(s['attempts'] and s['attempts'][-1]['disposition'] in ('intent','injected'), 'no open attempt')
        s['attempts'][-1]['disposition'] = data['disposition']
        if data['disposition'] != 'passed':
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
        if m1: need(not any(w['campaign'] == len(s['campaigns']) for w in s['witnesses']), 'M1 witness per campaign limit')
        need(s['pending_reset'] and len(s['witnesses']) < campaign_cap and 7200-age >= 480, 'witness cap/reservation')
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
