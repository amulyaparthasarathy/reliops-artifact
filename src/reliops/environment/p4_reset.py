"""Fresh-episode proof, independent of a successful namespace DELETE request."""
from .p4_binding import owned_namespace

VERSION = "p4-reset-v1"


def authorize_deletion(namespace, owner, session, uid, inventory, expected):
    """Every extant object must be a known owned identity; unknowns quarantine."""
    name = owned_namespace(namespace, owner, session, uid)
    for row in inventory:
        meta, kind = row["metadata"], row["kind"]
        if meta.get("namespace") != name:
            raise ValueError("cleanup inventory namespace differs")
        key = kind + "/" + meta["name"]
        if expected.get(key) != meta.get("uid"):
            raise ValueError("unknown/replaced object; quarantine cleanup")
    return name


def verify_reset(proof):
    required = ("namespace_absent", "old_pods_absent", "grants_absent", "old_token_denied",
                "old_capability_denied", "old_observation_denied", "processes_gone",
                "credential_roots_removed", "history_roots_inaccessible", "no_pvc_or_host_state",
                "shared_state_unchanged", "next_collections_empty", "next_seed_healthy",
                "next_preflight_healthy", "prior_tokens_absent", "new_identities_disjoint")
    missing = [k for k in required if proof.get(k) is not True]
    elapsed = proof.get("reset_elapsed_seconds")
    if type(elapsed) not in (int, float) or not 0 <= elapsed <= 480:
        missing.append("reset_elapsed_seconds")
    return {"version": VERSION, "passed": not missing, "quarantine": bool(missing), "missing": missing}


class Admission:
    """No admission after ambiguity; corrections require a proved reset."""
    def __init__(self, candidate):
        self.candidate, self.consecutive, self.corrections, self.quarantined = candidate, 0, 0, False

    def record(self, candidate, lifecycle_pass, reset_pass):
        if self.quarantined:
            raise ValueError("reset quarantine")
        if candidate != self.candidate:
            raise ValueError("candidate changed without correction transition")
        if not reset_pass:
            self.quarantined = True
            self.consecutive = 0
            return
        self.consecutive = self.consecutive + 1 if lifecycle_pass else 0

    def correction(self, candidate, reset_proved):
        if self.quarantined or not reset_proved or candidate == self.candidate:
            raise ValueError("correction/rerun unavailable")
        self.candidate, self.consecutive = candidate, 0
        self.corrections += 1
