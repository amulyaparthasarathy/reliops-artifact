"""Diagnostic-only USD policy; reuses durable append/lock/hash-chain primitives.

No historical P6 allowance, ledger migration or reconciliation is used here.
"""
import os
import copy
from decimal import Decimal, localcontext, ROUND_CEILING
from functools import wraps
from pathlib import Path
import time
from reliops.gateway.contract import digest, encode
from .accounting import Ledger
from .compatibility_contract import (HOSTS, Rejected, exact, require, usd, integer,
                                     stamp, sha, private_directory, noncredential_input)

CATEGORIES = ['input', 'cache_read', 'cache_write', 'output', 'fee_fraction', 'fixed_request_usd']


def precise(operation):
    # Rates/fees have at most 18 fractional places. 128 digits covers their
    # products, token factors, divisions and the seven-slot sum without rounding
    # down. This context is local; historical financial modules are unaffected.
    @wraps(operation)
    def wrapped(*args, **kwargs):
        with localcontext() as context:
            context.prec = 128
            context.rounding = ROUND_CEILING
            return operation(*args, **kwargs)
    return wrapped


def amount_text(amount):
    return format(amount, 'f')


def reported_amount(value):
    from .diagnostics import money
    text = money(value)
    require(text is not None, 'invalid_reported_charge')
    # Normalize legitimate JSON exponent notation only after finite numeric
    # validation. No monetary value is converted through a binary float here.
    return usd(amount_text(Decimal(text)))


def validate_prices(prices, plan, mode, *, now=None, owner=None):
    now = time.time() if now is None else now
    exact(prices, 'version status currency reviewed_by reviewed_at expires_at sources hosts')
    require(prices['version'] == 'compatibility-price-v2' and prices['currency'] == 'USD', 'price_schema')
    require(prices['status'] == ('SYNTHETIC' if mode == 'simulate' else 'OWNER_REVIEWED'), 'price_not_reviewed')
    require(prices['reviewed_by'] == owner, 'price_owner_mismatch')
    require(stamp(prices['reviewed_at']) <= now < stamp(prices['expires_at']) and
            0 < stamp(prices['expires_at'])-stamp(prices['reviewed_at']) <= 7*86400, 'price_expired_or_future')
    require(isinstance(prices['sources'], list) and 1 <= len(prices['sources']) <= 12, 'price_provenance_required')
    for source in prices['sources']:
        exact(source, 'url sha256 claims')
        sha(source['sha256'])
        require(isinstance(source['claims'], str) and 20 <= len(source['claims']) <= 2000, 'price_claims_required')
        from urllib.parse import urlsplit
        url = urlsplit(source['url'])
        allowed = {'developers.openai.com', 'platform.openai.com', 'openrouter.ai'}
        require(url.scheme == ('synthetic' if mode == 'simulate' else 'https') and
                (mode == 'simulate' or url.hostname in allowed) and not url.username and not url.password,
                'price_source_required')
    require(isinstance(prices['hosts'], dict) and set(prices['hosts']) == set(HOSTS), 'price_hosts')
    for host, rate in prices['hosts'].items():
        exact(rate, 'model profile_sha256 endpoint service_tiers unfiltered_route_bound input_contract_bound output_contract_bound bound_basis categories cache_semantics reasoning_in_output conservative_missing_cache_supported fee_fraction fixed_request_usd tiers')
        p = plan['profiles'][host]
        require(rate['model'] == p['model']['wire_id'] and rate['profile_sha256'] == plan['profile_hashes'][host] and
                rate['endpoint'] == p['provider']['endpoint'], 'price_profile_mismatch')
        require(isinstance(rate['service_tiers'], list) and 'default' in rate['service_tiers'] and
                set(rate['service_tiers']) <= {'default', 'flex', 'priority'} and
                type(rate['unfiltered_route_bound']) is bool and rate['categories'] == CATEGORIES and
                rate['cache_semantics'] == 'disjoint-input-subsets' and rate['reasoning_in_output'] is True and
                rate['conservative_missing_cache_supported'] is True, 'incomplete_billable_contract')
        integer(rate['input_contract_bound'], 1, 10**8)
        integer(rate['output_contract_bound'], 4096, 10**8)
        require(isinstance(rate['bound_basis'], str) and 40 <= len(rate['bound_basis']) <= 2000, 'provider_contract_bound_required')
        require(usd(rate['fee_fraction']) <= 1, 'fee_out_of_range')
        usd(rate['fixed_request_usd'])
        require(all(usd(rate[k]).as_tuple().exponent >= -18 for k in ('fee_fraction', 'fixed_request_usd')), 'price_precision')
        require(isinstance(rate['tiers'], list) and 1 <= len(rate['tiers']) <= 8, 'price_tiers')
        thresholds = []
        for tier in rate['tiers']:
            exact(tier, 'above_input_tokens input cache_read cache_write output')
            thresholds.append(integer(tier['above_input_tokens'], 0, rate['input_contract_bound']))
            for name in ('input', 'cache_read', 'cache_write', 'output'):
                require(usd(tier[name]).as_tuple().exponent >= -18, 'price_precision')
        require(thresholds[0] == 0 and thresholds == sorted(set(thresholds)), 'price_tier_coverage')
    return prices


@precise
def bound(rate, output_cap, input_count=None):
    """All tokens at maximum rates across every context/cache tier, plus all fees.

    The input limit is an owner-reviewed service contract, never a local estimate.
    Output cap includes reasoning. No cached token or reasoning double counting.
    """
    inp = rate['input_contract_bound'] if input_count is None else input_count
    integer(inp, 0, rate['input_contract_bound'])
    integer(output_cap, 0, rate['output_contract_bound'])
    ir = max(usd(t[k]) for t in rate['tiers'] for k in ('input', 'cache_read', 'cache_write'))
    out = max(usd(t['output']) for t in rate['tiers'])
    return (Decimal(inp)*ir+Decimal(output_cap)*out)/Decimal(1000000)*(1+usd(rate['fee_fraction']))+usd(rate['fixed_request_usd'])


@precise
def _account(response, rate, output_cap):
    """Return attributable reporting and a separately labeled conservative charge.

    Invalid fields are not silently repaired. Missing cache details can use the
    explicitly reviewed all-input worst-rate bound; missing totals retain the hold.
    """
    result = {'provider_reported_usd': None, 'rate_estimate_usd': None, 'invoice_debit_usd': None,
              'conservative_usd': None, 'disposition': 'unknown', 'violation': False}
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        return result
    if usage.get('cost') is not None:
        try:
            result['provider_reported_usd'] = amount_text(reported_amount(usage['cost']))
        except Rejected:
            return dict(result, violation=True, disposition='invalid_reported_cost')
    # Preserve a valid returned charge even if later usage validation fails.
    reported = usd(result['provider_reported_usd']) if result['provider_reported_usd'] is not None else Decimal(0)
    ceiling = bound(rate, output_cap)
    if reported > ceiling:
        return dict(result, conservative_usd=amount_text(reported), violation=True, disposition='charge_exceeds_reservation')
    if usage.get('invalid_fields'):
        return dict(result, violation=True, disposition='invalid_categories')
    inp, out, total = [usage.get(k) for k in ('input_tokens', 'output_tokens', 'total_tokens')]
    if any(n is not None and (type(n) is not int or n < 0) for n in (inp, out, total)):
        return dict(result, violation=True, disposition='invalid_totals')
    for n, cap in ((inp, rate['input_contract_bound']), (out, output_cap)):
        if n is not None and n > cap:
            return dict(result, violation=True, disposition='usage_exceeds_contract')
    # Detect an independently observed charge excess even without total tokens.
    details = usage.get('cost_details')
    upstream = Decimal(0)
    if details is not None:
        if not isinstance(details, dict):
            return dict(result, violation=True, disposition='invalid_cost_details')
        try:
            costs = {k: reported_amount(details[k]) for k in ('upstream_inference_cost',
                     'upstream_inference_input_cost', 'upstream_inference_output_cost') if details.get(k) is not None}
        except Rejected:
            return dict(result, violation=True, disposition='invalid_cost_details')
        upstream = max(costs.get('upstream_inference_cost', Decimal(0)),
                       costs.get('upstream_inference_input_cost', Decimal(0))+costs.get('upstream_inference_output_cost', Decimal(0)))
        observed_bound = upstream*(1+usd(rate['fee_fraction']))+usd(rate['fixed_request_usd'])
        if observed_bound > ceiling:
            return dict(result, conservative_usd=amount_text(observed_bound), violation=True, disposition='charge_exceeds_reservation')
    if None not in (inp, out, total) and total != inp+out:
        return dict(result, violation=True, disposition='inconsistent_totals')
    cached = usage.get('input_tokens_details')
    output = usage.get('output_tokens_details')
    if (cached is not None and not isinstance(cached, dict)) or (output is not None and not isinstance(output, dict)):
        return dict(result, violation=True, disposition='invalid_details')
    cached, output = cached or {}, output or {}
    read = cached.get('cached_tokens')
    # Some router Responses use cache_read_tokens; reject inconsistent dual counts.
    alias = cached.get('cache_read_tokens')
    if alias is not None:
        if read is not None and read != alias:
            return dict(result, violation=True, disposition='inconsistent_cache_alias')
        read = alias
    write, reasoning = cached.get('cache_write_tokens'), output.get('reasoning_tokens')
    for value, cap in ((read, inp if inp is not None else rate['input_contract_bound']), (write, inp if inp is not None else rate['input_contract_bound']), (reasoning, out if out is not None else output_cap)):
        if value is not None and (type(value) is not int or not 0 <= value <= cap):
            return dict(result, violation=True, disposition='invalid_category')
    if read is not None and write is not None and read+write > (inp if inp is not None else rate['input_contract_bound']):
        return dict(result, violation=True, disposition='overlapping_cache_subsets')
    if None in (inp, out, total):
        return dict(result, disposition='missing_or_invalid_totals')
    conservative = max(bound(rate, out, inp), reported, upstream*(1+usd(rate['fee_fraction']))+usd(rate['fixed_request_usd']))
    tier = rate['tiers'][0]
    for candidate in rate['tiers'][1:]:
        if inp > candidate['above_input_tokens']:
            tier = candidate
    if read is not None and write is not None:
        estimate = (Decimal(inp-read-write)*usd(tier['input'])+Decimal(read)*usd(tier['cache_read'])+
                    Decimal(write)*usd(tier['cache_write'])+Decimal(out)*usd(tier['output']))/1000000
        result['rate_estimate_usd'] = amount_text(estimate*(1+usd(rate['fee_fraction']))+usd(rate['fixed_request_usd']))
    # A different/unknown model, tier or routed upstream invalidates the rate
    # contract. Preserve usage and estimates but do not release the original hold.
    identity_known = (bool(response.get('id')) and not usage.get('unreviewed_categories') and response.get('model') == rate['model'] and response.get('service_tier') in rate['service_tiers'] and
                      ('openrouter.ai' not in rate['endpoint'] or response.get('provider') == 'OpenAI'))
    return dict(result, conservative_usd=amount_text(conservative) if identity_known or conservative > ceiling else None,
                violation=conservative > ceiling,
                disposition=('unreviewed_categories' if usage.get('unreviewed_categories') else 'identity_unknown_retained_reservation' if not identity_known else
                             'conservative_usage_bound' if read is not None and write is not None else 'conservative_bound_missing_cache_split'),
                input_tokens=inp, output_tokens=out, total_tokens=total, cached_tokens=read,
                cache_write_tokens=write, reasoning_tokens=reasoning, context_above=tier['above_input_tokens'])


def account(response, rate, output_cap, *, unfiltered=True):
    result = _account(response, rate, output_cap)
    # Coverage is reviewed BEFORE dispatch. Unknown settlement keeps the full
    # reservation, and does not by itself prohibit an independent diagnostic.
    result['budget_safe'] = not result['violation'] and (not unfiltered or rate.get('unfiltered_route_bound') is True)
    result['reserved_exposure_usd'] = amount_text(bound(rate, output_cap))
    return result


@precise
def verify_carry_forward(a):
    """Read only the expressly bound terminal diagnostic ledger, never reopen it.

    A successor includes the predecessor's cumulative commitments and slots.
    Exact byte binding prevents a later result from releasing an earlier hold.
    """
    carry = a['carry_forward']
    if carry is None:
        return
    import stat
    from reliops.gateway.contract import decode
    p = noncredential_input(carry['ledger_path'])
    private_directory(p.parent)
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        s = os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and
                stat.S_IMODE(s.st_mode) == 0o600 and s.st_nlink == 1 and s.st_size <= 16*1024*1024,
                'predecessor_file_invalid')
        raw = os.read(fd, s.st_size+1)
    finally:
        os.close(fd)
    require(digest(raw) == carry['ledger_sha256'] and raw.endswith(b'\n'), 'predecessor_bytes_changed')
    previous = '0'*64; events = []
    for n, line in enumerate(raw.splitlines(), 1):
        event = decode(line); checksum = event.pop('sha256')
        require(digest(event) == checksum and event['previous'] == previous and event['sequence'] == n,
                'predecessor_chain_invalid')
        previous = checksum; events.append(dict(event, sha256=checksum))
    require(events[0]['event'] == 'diagnostic_policy' and events[-1]['event'] == 'stop', 'predecessor_not_terminal')
    audit = DiagnosticLedger.__new__(DiagnosticLedger)
    audit.events = events
    audit._check()
    prior = events[0]['authorization'].get('carry_forward') or {}
    if prior:
        for event in events:
            if event['event'] in ('diagnostic_policy', 'control_amendment', 'paired_amendment'):
                require(all(event['authorization'][k] == a[k] for k in ('mode', 'owner', 'owner_uid')),
                        'predecessor_authority_mismatch')
        require(audit.safe_to_continue(), 'unsafe_predecessor_no_successor')
    elif a['mode'] == 'execute':
        require(carry['ledger_sha256'] == '9061416bfdd7eee89a1214c471eef188cee79ef7559ccecd25833a7cdb2dd08f',
                'unreviewed_original_predecessor')
    intents = {e['step']: e for e in events if e['event'] == 'intent'}
    closed = {e['step'] for e in events if e['event'] == 'closed' and e['worker_exited'] is True}
    require(set(intents) == closed, 'predecessor_inflight')
    amounts = {e['step']: e['accounting']['conservative_usd'] for e in events if e['event'] == 'settlement'}
    committed = usd(prior.get('committed_usd', '0'))+sum((usd(amounts.get(k) or e['reserved_usd']) for k,e in intents.items()), Decimal(0))
    require(committed == usd(carry['committed_usd']) and len(intents)+prior.get('slots', 0) == carry['slots'],
            'predecessor_accounting_mismatch')
    require(carry['batch'] == prior.get('batch', 0)+1, 'successor_batch_limit')
    if prior:
        require(carry['session_expires_at'] == prior['session_expires_at'], 'successor_expiry_extended')


class DiagnosticLedger(Ledger):
    """One new diagnostic history, never accepts a historical P6 ledger.

    Ledger supplies flock, bounded chain validation, append fsync and parent fsync.
    This subclass supplies independent policy and a fail-closed state machine.
    """
    def __init__(self, path, authorization, *, create=False):
        path = Path(path)
        private_directory(path.parent)
        self.authorization = copy.deepcopy(authorization)
        if create:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        else:
            require(path.is_file() and not path.is_symlink(), 'diagnostic_history_required')
        super().__init__(path, limit=16*1024*1024)
        try:
            if create:
                require(not self.events, 'history_exists')
                self.append('diagnostic_policy', authorization=copy.deepcopy(authorization), authorization_sha256=digest(authorization),
                            started_wall=time.time(), started_boot=time.clock_gettime(time.CLOCK_BOOTTIME),
                            boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
            require(bool(self.events) and self.events[0]['event'] == 'diagnostic_policy', 'wrong_ledger_kind')
            first = self.events[0]['authorization']
            require(first['diagnostic_id'] == authorization['diagnostic_id'] and first['plan_sha256'] == authorization['plan_sha256']
                    and first['evidence_directory'] == authorization['evidence_directory'], 'ledger_binding_mismatch')
            self._check()
        except BaseException:
            self.close()
            raise

    def _check(self):
        reserved, sent, results, settled, closed = {}, set(), set(), set(), set()
        allowed = {'diagnostic_policy', 'control_amendment', 'paired_amendment', 'intent', 'send_started', 'response_received',
                   'settlement', 'closed', 'stop', 'step_skipped'}
        for e in self.events:
            require(e['event'] in allowed, 'unknown_ledger_event')
            event, i = e['event'], e.get('step')
            fields = {
                'diagnostic_policy': 'authorization authorization_sha256 started_wall started_boot boot_id',
                'control_amendment': 'authorization authorization_sha256 started_wall started_boot boot_id',
                'paired_amendment': 'authorization authorization_sha256 started_wall started_boot boot_id',
                'intent': 'step body body_sha256 reserved_usd price_sha256 context',
                'send_started': 'step', 'response_received': 'step result result_sha256',
                'settlement': 'step accounting', 'closed': 'step state worker_exited',
                'step_skipped': 'step reason', 'stop': 'reason',
            }
            expected = set(fields[event].split()) | {'event', 'sequence', 'previous', 'sha256'}
            if event == 'stop' and e.get('reason') == 'control_finished': expected.add('outcome')
            require(set(e) == expected, 'ledger_event_schema')
            if event in ('diagnostic_policy', 'control_amendment', 'paired_amendment'):
                require(digest(e['authorization']) == e['authorization_sha256'], 'ledger_authorization_mismatch')
            if event == 'diagnostic_policy':
                require(e['sequence'] == 1, 'duplicate_ledger_policy')
            if event == 'intent':
                require(i not in reserved and len(reserved) == len(closed), 'ledger_inflight_or_duplicate')
                usd(e['reserved_usd']); sha(e['body_sha256'])
                require(digest(e['body']) == e['body_sha256'], 'ledger_body_mismatch')
                reserved[i] = e
            elif event == 'send_started':
                require(i in reserved and i not in sent, 'ledger_send_order'); sent.add(i)
            elif event == 'response_received':
                require(i in sent and i not in results, 'ledger_response_order'); results.add(i)
                require(digest(e['result']) == e['result_sha256'], 'ledger_result_mismatch')
            elif event == 'settlement':
                require(i in results and i not in settled, 'ledger_settlement_order'); settled.add(i)
                if e['accounting']['conservative_usd'] is not None:
                    usd(e['accounting']['conservative_usd'])
            elif event == 'closed':
                require(i in reserved and i not in closed and e['worker_exited'] is True and e['state'] in
                        ('completed', 'failed', 'uncertain', 'blocked-before-send'), 'ledger_close_order'); closed.add(i)
        self.intents = reserved
        self.pending = set(reserved)-closed

    @precise
    def committed(self):
        settlements = {e['step']: e['accounting'] for e in self.events if e['event'] == 'settlement'}
        return usd((self.authorization.get('carry_forward') or {}).get('committed_usd', '0'))+sum((usd(settlements[i]['conservative_usd']) if i in settlements and
                    settlements[i]['conservative_usd'] is not None else usd(e['reserved_usd'])
                    for i, e in self.intents.items()), Decimal(0))

    def prior_slots(self):
        return (self.authorization.get('carry_forward') or {}).get('slots', 0)

    def safe_to_continue(self):
        sent = {e['step'] for e in self.events if e['event'] == 'send_started'}
        settled = {e['step'] for e in self.events if e['event'] == 'settlement'}
        if not sent or sent != settled:
            return False
        from .compatibility_transport import SECURITY_CODES
        for e in self.events:
            if e['event'] == 'settlement' and not e['accounting'].get('budget_safe', False):
                return False
            if e['event'] == 'response_received':
                r = e['result']; d = r.get('diagnostic') or {}
                # A truncated or unrecognized failure cannot establish that the
                # sensitive-data check completed. Only reviewed failures advance.
                if d and d.get('message') not in {'schema_mismatch', 'forbidden_metadata_identity',
                        'native_api_error', 'http_error', 'sdk_error', 'transport_error', 'timeout'}:
                    return False
                if (d.get('message') in SECURITY_CODES or
                        (r.get('artifact_validation') or {}).get('reason') == 'store_enabled' or
                        r.get('observed_http_status') in (401, 403) or d.get('sdk_status') in (401, 403) or
                        d.get('error_code') in ('invalid_api_key', 'authentication', 'permission_denied') or
                        d.get('local_code') in ('provider_wire_contract', 'provider_configuration', 'provider_secret_reflection')):
                    return False
        return True

    def remaining_seconds(self):
        first = next((e for e in reversed(self.events) if e['event'] in ('control_amendment', 'paired_amendment')), self.events[0])
        require(first['boot_id'] == Path('/proc/sys/kernel/random/boot_id').read_text().strip(), 'reboot_requires_review')
        elapsed = max(time.time()-first['started_wall'], time.clock_gettime(time.CLOCK_BOOTTIME)-first['started_boot'], 0)
        return min(self.authorization['limits']['total_seconds']-elapsed, stamp(self.authorization['expires_at'])-time.time())

    @precise
    def reserve_diagnostic(self, step, body, amount, *, context=None):
        a = self.authorization
        require(not any(e['event'] == 'stop' for e in self.events[self._last_policy_index()+1:]), 'stopped_batch_requires_amendment')
        require(not self.pending, 'interrupted_dispatch_no_repeat')
        require(step in a['permitted_steps'] and step not in self.intents, 'step_not_authorized_or_consumed')
        require(not any(e['event'] == 'settlement' and e['accounting']['violation'] for e in self.events), 'prior_accounting_violation')
        require(len(self.intents) < a['limits']['dispatches'] and self.committed()+amount <= usd(a['usd_limit']), 'budget_exhausted')
        require(self.prior_slots()+len(self.intents) < 15, 'aggregate_slot_limit')
        require(self.remaining_seconds() > 0, 'diagnostic_deadline')
        require(len(encode(body)) <= a['limits']['input_bytes'] and body['max_output_tokens'] <= a['limits']['output_tokens'], 'request_limit')
        result = self.append('intent', step=step, body=body, body_sha256=digest(body), reserved_usd=amount_text(amount),
                            price_sha256=a['price_sha256'], context=context)
        self._check()
        return result

    def settle_diagnostic(self, step, result, rate):
        value_hash = digest(result)
        old = [e for e in self.events if e['event'] == 'response_received' and e['step'] == step]
        if old:
            require(old[0]['result_sha256'] == value_hash, 'duplicate_result_conflict')
        else:
            self.append('response_received', step=step, result=result, result_sha256=value_hash)
        prior = [e for e in self.events if e['event'] == 'settlement' and e['step'] == step]
        if prior:
            return prior[0]['accounting']
        value = account(result.get('accounting_response', {}), rate, self.intents[step]['body']['max_output_tokens'], unfiltered=step.endswith('.minimal'))
        self.append('settlement', step=step, accounting=value)
        self._check()
        return value

    def close_step(self, step, state, *, worker_exited):
        require(worker_exited is True and state in ('completed', 'failed', 'uncertain', 'blocked-before-send'), 'worker_disposition_required')
        self.append('closed', step=step, state=state, worker_exited=True)
        self._check()

    def _last_policy_index(self):
        return max(i for i, e in enumerate(self.events) if e['event'] in
                   ('diagnostic_policy', 'control_amendment', 'paired_amendment'))

    def amendment_gate(self, a, amendment):
        initial = self.events[0]['authorization']
        prior = self.events[self._last_policy_index()]['authorization']
        require(not self.pending and self.events[-1]['event'] == 'stop', 'amendment_requires_terminal_batch')
        require(sum(e['event'] in ('diagnostic_policy', 'control_amendment', 'paired_amendment')
                    for e in self.events) < 3, 'task_batch_limit')
        require(self.previous == amendment['ledger_head'] and digest(prior) == amendment['prior_authorization_sha256'],
                'amendment_binding')
        require(a['owner'] == initial['owner'] and a['mode'] == initial['mode'] and
                a['owner_uid'] == initial['owner_uid'] and a['price_sha256'] == initial['price_sha256'] and
                a['runtime_sha256'] == initial['runtime_sha256'], 'amendment_authority')
        require(a.get('carry_forward') == initial.get('carry_forward') and
                a.get('independent_lanes') == initial.get('independent_lanes'), 'amendment_authority')
        require(usd(a['usd_limit']) <= usd(initial['usd_limit']) and
                stamp(a['expires_at']) <= stamp(initial['expires_at']), 'task_ceiling_cannot_increase')
        require(a['limits']['dispatches'] <= 7 and usd(a['usd_limit']) >= self.committed(), 'task_budget_limit')
        require(not any(e['event'] == 'settlement' and e['accounting']['violation'] for e in self.events),
                'prior_accounting_violation')
        require(self.safe_to_continue(), 'unsafe_failure_no_followup')
        for event in self.events:
            if event['event'] != 'response_received':
                continue
            result = event['result']; detail = result.get('diagnostic') or {}
            require(result.get('observed_http_status') not in (401, 403) and detail.get('sdk_status') not in (401, 403) and
                    detail.get('error_code') not in ('invalid_api_key', 'authentication', 'permission_denied') and detail.get('message') not in
                    ('secret_or_private_reflection', 'diagnostic_secret_rejected', 'selected_key_reflection', 'prohibited_private_text') and
                    (result.get('artifact_validation') or {}).get('reason') != 'store_enabled' and detail.get('local_code') not in
                    ('provider_wire_contract', 'provider_configuration', 'provider_secret_reflection'), 'unsafe_failure_no_followup')

    def amend_paired(self, a):
        followup = a['followup']
        self.amendment_gate(a, followup)
        require(not any(e['event'] == 'paired_amendment' for e in self.events), 'paired_followup_consumed')
        require(self.events[-1]['reason'] in ('request_failed', 'control_finished'), 'paired_requires_failure')
        host = followup['host']
        require(not any(e['event'] == 'closed' and e['step'].startswith(host+'.') and e['state'] != 'completed'
                        for e in self.events), 'failed_provider_history_terminal')
        require(all(step not in self.intents for step in a['permitted_steps']), 'paired_step_consumed')
        if host+'.minimal' not in a['permitted_steps']:
            require(any(e['event'] == 'closed' and e['step'] == host+'.minimal' and e['state'] == 'completed'
                        for e in self.events), 'paired_access_not_established')
        require(any(e['event'] == 'closed' and not e['step'].startswith(host+'.') and
                    e['state'] in ('failed', 'uncertain') for e in self.events), 'paired_other_failure_required')
        self.append('paired_amendment', authorization=copy.deepcopy(a), authorization_sha256=digest(a),
                    started_wall=time.time(), started_boot=time.clock_gettime(time.CLOCK_BOOTTIME),
                    boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
        self.authorization = copy.deepcopy(a)

    def amend_control(self, a):
        control = a['control']
        self.amendment_gate(a, control)
        require(control is not None and not self.pending, 'control_interrupted_or_missing')
        require(self.previous == control['ledger_head'] and not any(e['event'] == 'control_amendment' for e in self.events), 'control_head_or_reuse')
        initial = self.events[0]['authorization']
        require(digest(initial) == control['prior_authorization_sha256'] and a['owner'] == initial['owner'], 'control_authority_mismatch')
        # All earlier usage/holds remain under the original finite USD ceiling.
        require(a['limits']['dispatches'] >= len(self.intents)+1 and usd(a['usd_limit']) >= self.committed(), 'control_cumulative_limits')
        require(self.events[-1]['event'] == 'stop' and self.events[-1]['reason'] == 'request_failed', 'control_requires_stopped_failure')
        step = control['failed_step']
        require(step in self.intents and control['body_sha256'] == self.intents[step]['body_sha256'], 'control_body_mismatch')
        require(any(e['event'] == 'closed' and e['step'] == step and e['state'] in ('failed', 'uncertain') for e in self.events), 'control_failure_required')
        self.append('control_amendment', authorization=copy.deepcopy(a), authorization_sha256=digest(a),
                    started_wall=time.time(), started_boot=time.clock_gettime(time.CLOCK_BOOTTIME),
                    boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
        self.authorization = copy.deepcopy(a)
