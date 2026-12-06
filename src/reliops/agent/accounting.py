"""Trusted persistent task accounting. Uncertain calls never release reservations."""
import fcntl
import os
import stat
from decimal import Decimal
from pathlib import Path
from reliops.gateway.contract import decode, digest, encode
from .protocol import TRACE_LIMIT

RESERVATION = Decimal("0.30")
CEILING = Decimal("1.00")


class Blocked(ValueError):
    pass


def workload_estimate(body, originating_caps=(), *, direct=False, compatibility=False, p7_condition=None, m2_treatment=None, m2_estimate_ceiling=32768, m2_profile='m2-six-condition-v1'):
    """Versioned local estimate, NEVER an actual billed-input guarantee.

    Estimate UTF-8 serialized bytes / 4 rounded up, plus 32 per history item
    and tool. Ciphertext is removed only from this counting copy, never from
    retained/provider history. Each originating reasoning turn adds its full
    generated-token cap, regardless of ciphertext size.
    """
    import copy
    from .protocol import request, CONTROL_FRAME
    if m2_treatment is not None:
        if not direct or p7_condition is not None or m2_estimate_ceiling not in (32768,65536):
            raise Blocked('m2_estimator_contract')
        from .m2_profiles import protocol
        protocol(m2_profile).validate_request(body,*m2_treatment,compatibility=compatibility)
    elif m2_estimate_ceiling != 32768 or m2_profile != 'm2-six-condition-v1':
        raise Blocked('estimate_exception_requires_m2')
    elif p7_condition is not None:
        if not direct:raise Blocked('p7_direct_route_required')
        from .p7_protocol import validate_request
        validate_request(body,p7_condition,compatibility=compatibility)
    elif direct:
        from .direct_profile import validate_request
        validate_request(body, compatibility=compatibility)
    elif not isinstance(body, dict) or body != request(body.get("input")):
        raise Blocked("request_not_frozen")
    if len(encode(body)) > CONTROL_FRAME-1024:
        raise Blocked("model_input_frame_limit")
    counted = copy.deepcopy(body)
    reasoning = 0
    for item in counted["input"]:
        if item.get("type") == "reasoning":
            item.pop("encrypted_content", None)
            reasoning += 1
    if (len(originating_caps) != reasoning or
            any(type(n) is not int or not 0 <= n <= 4096 for n in originating_caps)):
        raise Blocked("reasoning_origin_missing")
    estimate = (len(encode(counted))+3)//4 + 32*(len(counted["input"])+len(counted["tools"])) + sum(originating_caps)
    if estimate > (m2_estimate_ceiling if m2_treatment is not None else 32768):
        raise Blocked("workload_estimate_exceeded")
    return estimate


def charge_bound(input_tokens=1050000, output_tokens=4096, surcharge=Decimal("0.05")):
    # Full provider context at worst long-context default cache-write rate.
    # Include the documented potential 5% BYOK charge without assuming a grant.
    if (type(input_tokens) is not int or not 0 <= input_tokens <= 1050000 or
            type(output_tokens) is not int or not 0 <= output_tokens <= 4096 or
            not isinstance(surcharge, Decimal) or not surcharge.is_finite() or not 0 <= surcharge <= Decimal("0.05")):
        raise Blocked("invalid_charge_bound")
    return (Decimal(input_tokens)*Decimal("0.25") + Decimal(output_tokens)*Decimal("0.75"))/1000000 * (1+surcharge)


def priced_usage(response):
    """Conservative gross settlement, not an invented exact bill.

    All input charged as long-context cache writes, all output (including
    reasoning) at the maximum rate, plus potential BYOK fee. Returned debit
    cannot lower this gross bound. Missing data retains the whole reservation.
    """
    usage = response.get("usage")
    if not isinstance(usage, dict) or not response.get("id"):
        return None
    values = [usage.get("input_tokens"), usage.get("output_tokens")]
    if any(type(n) is not int or n < 0 for n in values) or usage.get("cost") is None:
        return None
    debit = Decimal(str(usage["cost"]))
    if not debit.is_finite() or debit < 0:
        raise Blocked("invalid_reported_charge")
    if values[0] > 1050000 or values[1] > 4096:
        raise Blocked("provider_usage_bound_violated")
    details = usage.get("cost_details") or {}
    upstream = Decimal("0")
    for name in ("upstream_inference_cost", "upstream_inference_input_cost", "upstream_inference_output_cost"):
        if details.get(name) is not None:
            amount = Decimal(str(details[name]))
            if not amount.is_finite() or amount < 0:
                raise Blocked("invalid_upstream_charge")
    if details.get("upstream_inference_cost") is not None:
        upstream = Decimal(str(details["upstream_inference_cost"]))
    elif all(details.get(k) is not None for k in ("upstream_inference_input_cost", "upstream_inference_output_cost")):
        upstream = sum((Decimal(str(details[k])) for k in ("upstream_inference_input_cost", "upstream_inference_output_cost")),Decimal("0"))
    gross = max(charge_bound(*values), debit, upstream*Decimal("1.05"))
    if gross > charge_bound():
        raise Blocked("provider_charge_bound_violated")
    return gross


class Ledger:
    """One writer, durable hash chain, fail closed on partial append or restart."""
    def __init__(self, path, limit=TRACE_LIMIT):
        self.path = Path(path)
        self.limit = limit
        self.failed = False
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            info = os.fstat(self.fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                    stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > limit):
                raise Blocked("ledger_file_invalid")
            self.size = info.st_size
            self.events = []
            self.previous = "0"*64
            for line in os.read(self.fd, self.size).splitlines(keepends=True):
                if not line.endswith(b"\n"):
                    raise Blocked("ledger_incomplete_tail")
                item = decode(line)
                checksum = item.pop("sha256")
                if (digest(item) != checksum or item["previous"] != self.previous or
                        item["sequence"] != len(self.events)+1):
                    raise Blocked("ledger_chain_invalid")
                self.events.append(dict(item, sha256=checksum))
                self.previous = checksum
            self.smoke_limit()  # reject an unknown/malformed policy migration
            if any(e['event']=='direct_policy_amendment' for e in self.events):
                from .direct_accounting import validate_policy
                validate_policy(self.events)
            parent = os.open(self.path.parent, os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        except BaseException:
            os.close(self.fd)
            raise

    def append(self, event, **data):
        if self.failed:
            raise Blocked("ledger_failed")
        if {"sequence", "previous", "sha256"}.intersection(data):
            raise Blocked("ledger_reserved_field")
        item = {"event": event, "sequence": len(self.events)+1, "previous": self.previous, **data}
        item["sha256"] = digest(item)
        raw = encode(item)+b"\n"
        if self.size+len(raw) > self.limit:
            raise Blocked("trace_storage_limit")
        try:
            remaining = raw
            while remaining:
                written = os.write(self.fd, remaining)
                if not written:
                    raise OSError("ledger_write_failed")
                remaining = remaining[written:]
            os.fsync(self.fd)
        except BaseException:
            self.failed = True
            raise
        self.events.append(item)
        self.size += len(raw)
        self.previous = item["sha256"]
        return item

    def reserve(self, invocation, attempt, input_hash, bound, price_hash, *, smoke=False):
        if any(e['event']=='direct_policy_amendment' for e in self.events):
            raise Blocked('historical_dispatch_policy_retired')
        reservations = [e for e in self.events if e["event"] == "reservation"]
        if any(e["invocation"] == invocation for e in reservations):
            raise Blocked("invocation_reused")
        if not isinstance(bound, Decimal) or not bound.is_finite() or not 0 <= bound <= RESERVATION:
            raise Blocked("charge_exceeds_reservation")
        if any(e["event"] == "accounting_violation" for e in self.events):
            raise Blocked("prior_accounting_violation")
        finished = {e["invocation"] for e in self.events if e["event"] in ("provider_result", "provider_uncertain")}
        if any(e["invocation"] not in finished for e in reservations):
            raise Blocked("inflight_or_interrupted_dispatch")
        if len(reservations) >= 65 or self.committed()+RESERVATION > CEILING:
            raise Blocked("task_call_or_cost_limit")
        if smoke:
            if sum(e["smoke"] for e in reservations) >= self.smoke_limit():
                raise Blocked("smoke_consumed")
        elif (type(attempt) is not int or attempt not in (1, 2) or
                sum(not e["smoke"] and e["attempt"] == attempt for e in reservations) >= 32):
            raise Blocked("attempt_call_limit")
        return self.append("reservation", invocation=invocation, attempt=attempt,
                           input_sha256=input_hash, conservative_charge=str(bound),
                           reserved_usd=str(RESERVATION), price_sha256=price_hash, smoke=smoke)

    def smoke_limit(self):
        amendments = [e for e in self.events if e['event'] == 'smoke_policy_amendment']
        if not amendments:
            return 1
        expected = {'version': 'p6-smoke-policy-v2', 'authority': 'owner-p6-second-smoke-2026-11-03',
                    'previous_limit': 1, 'new_limit': 2, 'total_dispatch_limit': 65,
                    'reservation_usd': '0.30', 'ceiling_usd': '1.00'}
        if len(amendments) != 1 or any(amendments[0].get(k) != v for k, v in expected.items()):
            raise Blocked('invalid_smoke_policy_amendment')
        return 2

    def amend_smoke_limit(self, authority):
        if authority != 'owner-p6-second-smoke-2026-11-03' or self.smoke_limit() != 1:
            raise Blocked('smoke_amendment_not_authorized_or_repeated')
        return self.append('smoke_policy_amendment', version='p6-smoke-policy-v2', authority=authority,
                           previous_limit=1, new_limit=2, total_dispatch_limit=65,
                           reservation_usd='0.30', ceiling_usd='1.00')

    def metadata_reserve(self, operation, generation_id=None):
        if any(e['event']=='direct_policy_amendment' for e in self.events):
            raise Blocked('historical_metadata_policy_retired')
        reads = [e for e in self.events if e["event"] == "metadata_request"]
        if operation == "key" and generation_id is None:
            if sum(e["operation"] == "key" for e in reads) >= 2:
                raise Blocked("key_metadata_limit")
        elif operation == "generation":
            known = {e["result"]["response"].get("id") for e in self.events
                     if e["event"] == "provider_result" and "response" in e["result"]}
            known |= {e['diagnostic'].get('accounting_response', {}).get('id') for e in self.events
                      if e['event'] == 'provider_failure'}
            if (generation_id not in known or not generation_id or
                    any(e.get("generation_id") == generation_id for e in reads) or
                    sum(e["operation"] == "generation" for e in reads) >= 65):
                raise Blocked("generation_metadata_limit")
        else:
            raise Blocked("metadata_operation_forbidden")
        return self.append("metadata_request", operation=operation, generation_id=generation_id)

    def reserve_catalog(self, authority):
        if any(e['event']=='direct_policy_amendment' for e in self.events):
            raise Blocked('historical_metadata_policy_retired')
        if authority != 'owner-p6-catalog-diagnostic-2026-11-03':
            raise Blocked('catalog_authority_required')
        if any(e['event'] == 'metadata_request' and e.get('operation') == 'models_user' for e in self.events):
            raise Blocked('catalog_slot_consumed')
        return self.append('metadata_request', operation='models_user', generation_id=None,
                           authority=authority, method='GET', url='https://openrouter.ai/api/v1/models/user',
                           query=None, body=None, total_seconds=15, connect_seconds=5,
                           maximum_decoded_bytes=16777216, retries=0, redirects=False)

    def committed(self):
        settled = {e["invocation"]: Decimal(e["gross_usd"]) for e in self.events if e["event"] == "settlement"}
        return sum((settled.get(e["invocation"], Decimal(e["reserved_usd"]))
                    for e in self.events if e["event"] == "reservation"), Decimal("0"))

    def settle(self, invocation, response):
        reservations = [e for e in self.events if e["event"] == "reservation" and e["invocation"] == invocation]
        if len(reservations) != 1 or any(e["event"] == "settlement" and e["invocation"] == invocation for e in self.events):
            raise Blocked("invalid_settlement")
        try:
            amount = priced_usage(response)
        except (Blocked, ArithmeticError, ValueError):
            self.append("accounting_violation", invocation=invocation)
            raise Blocked("provider_accounting_bound_violated")
        if amount is None:
            return False
        self.append("settlement", invocation=invocation, generation_id=response["id"],
                    gross_usd=str(amount), reported_debit=str(response["usage"]["cost"]),
                    accounting="conservative_gross_upper_bound")
        return True

    def close(self):
        os.close(self.fd)
