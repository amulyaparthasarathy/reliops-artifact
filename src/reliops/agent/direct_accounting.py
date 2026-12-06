"""Prospective count/time authority; historical financial entries stay untouched."""
import math
import time
from pathlib import Path
from .accounting import Ledger, Blocked
from .direct_profile import PROFILE

AUTHORITY = 'owner-p6-direct-openai-2026-11-03'
POLICY = {'version': PROFILE, 'authority': AUTHORITY, 'model_dollar_ceiling': None,
          'new_dispatch_limit': 76, 'preflight_limit': 12, 'optional_openrouter_limit': 3,
          'attempt_limit': 2, 'per_attempt_limit': 32, 'preflight_window_seconds': 3600,
          'call_seconds': 45, 'output_tokens': 4096, 'concurrency': 1,
          'direct_models_reads': 2, 'new_openrouter_key_catalog_reads': 0}


def validate_policy(events):
    amendments = [e for e in events if e['event']=='direct_policy_amendment']
    if len(amendments)!=1 or not set(POLICY)<=set(amendments[0]) or any(amendments[0].get(k)!=v for k,v in POLICY.items()):
        raise Blocked('direct_policy_invalid')
    amendment=amendments[0]
    baseline=sum(e['event']=='reservation' for e in events if e['sequence']<amendment['sequence'])
    if amendment.get('historical_inference_attempts')!=baseline:
        raise Blocked('historical_count_changed')
    return amendment


def clock():
    return {'wall':time.time(),'monotonic':time.monotonic(),
            'boottime':time.clock_gettime(time.CLOCK_BOOTTIME),
            'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip()}


def elapsed(start, now):
    if start['boot_id']!=now['boot_id']:
        raise Blocked('provider_window_boot_changed')
    deltas=[now[k]-start[k] for k in ('wall','monotonic','boottime')]
    if any(not math.isfinite(v) for v in deltas) or min(deltas[1:])<0:
        raise Blocked('provider_clock_invalid')
    return max(deltas)


class DirectLedger(Ledger):
    def amend(self, authority):
        if authority!=AUTHORITY or any(e['event']=='direct_policy_amendment' for e in self.events):
            raise Blocked('direct_amendment_not_authorized_or_repeated')
        return self.append('direct_policy_amendment', **POLICY,
            historical_inference_attempts=sum(e['event']=='reservation' for e in self.events),
            historical_unresolved_usd=str(self.committed()), supersedes_prospective_dollar_and_65_call_gates=True)

    def policy(self):
        return validate_policy(self.events)

    def window_remaining(self, *, now=None):
        self.policy()
        starts=[e for e in self.events if e['event']=='direct_readiness_window']
        if len(starts)>1:raise Blocked('provider_window_restarted')
        return 3600 if not starts else max(0,3600-elapsed(starts[0]['anchor'],now or clock()))

    def pending(self):
        closed={e['invocation'] for e in self.events if e['event']=='direct_dispatch_closed'}
        return [e for e in self.events if e['event']=='direct_dispatch_intent' and e['invocation'] not in closed]

    def reserve_direct(self, invocation, body_hash, *, purpose, candidate, price_hash,
                       estimate, seconds, attempt=0, now=None, correction_deadline=None):
        self.policy();now=now or clock()
        calls=[e for e in self.events if e['event']=='direct_dispatch_intent']
        if self.pending():raise Blocked('inflight_or_interrupted_dispatch')
        if any(e.get('invocation')==invocation for e in self.events):raise Blocked('invocation_reused')
        if len(calls)>=76:raise Blocked('new_dispatch_limit')
        if type(estimate) is not int or not 0<=estimate<=32768:raise Blocked('workload_estimate_exceeded')
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<seconds<=45:
            raise Blocked('provider_deadline')
        if purpose=='preflight':
            if sum(e['purpose']=='preflight' for e in calls)>=12:raise Blocked('preflight_call_limit')
            if any(e['event']=='direct_readiness' and e.get('passed') for e in self.events):
                if correction_deadline is None or not any(e['event']=='direct_correction_window' and
                    e['deadline']==correction_deadline and e.get('reset_verified') is True for e in self.events):
                    raise Blocked('readiness_already_established')
                if correction_deadline-now['monotonic']<seconds:raise Blocked('correction_window_expired')
            elif self.window_remaining(now=now)<seconds:raise Blocked('readiness_window_expired')
        elif purpose=='episode':
            admitted=[e for e in self.events if e['event']=='direct_attempt_intent' and e['attempt']==attempt]
            if len(admitted)!=1 or admitted[0]['candidate']!=candidate:raise Blocked('attempt_not_admitted')
            if sum(e['purpose']=='episode' and e['attempt']==attempt for e in calls)>=32:raise Blocked('attempt_call_limit')
            starts=[e for e in self.events if e['event']=='direct_actor_start' and e['attempt']==attempt]
            if len(starts)!=1 or now['monotonic']+seconds>starts[0]['deadline']:
                raise Blocked('actor_time_limit')
        else:raise Blocked('direct_purpose_forbidden')
        if not any(e['event']=='direct_readiness_window' for e in self.events):
            self.append('direct_readiness_window',anchor=now)
        return self.append('direct_dispatch_intent',invocation=invocation,purpose=purpose,provider='OpenAI',profile=PROFILE,
            candidate=candidate,input_sha256=body_hash,price_sha256=price_hash,attempt=attempt,
            local_workload_estimate=estimate,estimated_cost_usd=None,cost_uncertainty='output_and_cache_usage_not_yet_known',
            remaining_new_calls=75-len(calls),remaining_preflight_calls=12-sum(e['purpose']=='preflight' for e in calls)-(purpose=='preflight'),
            timeout_seconds=seconds,deadline_monotonic=now['monotonic']+seconds,clock=now)

    def close_dispatch(self, invocation, *, response_recorded=False, worker_exited=False, status):
        if not any(e['invocation']==invocation for e in self.pending()):raise Blocked('dispatch_not_pending')
        if not worker_exited and not (response_recorded and any(e['event']=='provider_result' and
                e['invocation']==invocation for e in self.events)):
            raise Blocked('failed_worker_exit_unverified')
        return self.append('direct_dispatch_closed',invocation=invocation,response_recorded=response_recorded,
                           worker_exited=worker_exited,status=status)

    def admit_attempt(self, attempt, candidate, namespace, *, actor_deadline=None):
        self.policy()
        old=[e for e in self.events if e['event']=='direct_attempt_intent']
        if type(attempt) is not int or attempt!=len(old)+1 or attempt>2:raise Blocked('attempt_admission_limit')
        if not any(e['event']=='direct_readiness' and e.get('passed') and e['candidate']==candidate for e in self.events):
            raise Blocked('same_candidate_readiness_required')
        if attempt==2 and not any(e['event']=='direct_correction_window' and e.get('reset_verified') for e in self.events):
            raise Blocked('reset_complete_harness_correction_required')
        return self.append('direct_attempt_intent',attempt=attempt,candidate=candidate,namespace=namespace,actor_deadline=actor_deadline)

    def start_actor(self, attempt, candidate, deadline):
        # Separate append records actual actor start without changing the consumed attempt.
        old=[e for e in self.events if e['event']=='direct_attempt_intent' and e['attempt']==attempt]
        if len(old)!=1 or old[0]['candidate']!=candidate or any(e['event']=='direct_actor_start' and e['attempt']==attempt for e in self.events):
            raise Blocked('actor_start_not_admitted')
        if not 0<deadline-time.monotonic()<=600:raise Blocked('actor_deadline')
        return self.append('direct_actor_start',attempt=attempt,candidate=candidate,deadline=deadline)

    def usage(self, invocation, response, prices):
        from .direct_pricing import estimate_usage
        estimate=estimate_usage(response,prices)
        return self.append('direct_usage',invocation=invocation,provider_response_id=response.get('id'),
                           accounting=estimate,confirmed_billing_debit=None)
