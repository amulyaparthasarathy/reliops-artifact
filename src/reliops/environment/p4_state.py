"""Persisted, serial development lifecycle transitions; no resume of writes."""
class StateMachine:
    ORDER = ("new", "install", "seed", "healthy_preflight", "fault_activation",
             "agent_diagnostic", "final_grade", "reset")

    def __init__(self, ledger, reset_only=False):
        self.ledger, self.reset_only, self.state = ledger, reset_only, "new"
        if any(e["event"] == "transition" for e in ledger.events):
            raise ValueError("existing lifecycle cannot be resumed automatically")

    def advance(self, state, deadline):
        index = self.ORDER.index(self.state)
        expected = self.ORDER[index+1] if index+1 < len(self.ORDER) else None
        allowed = state == expected or (state == "reset" and self.state != "reset")
        if self.reset_only and self.state == "healthy_preflight" and state == "agent_diagnostic":
            allowed = True
        if not allowed:
            raise ValueError("invalid lifecycle transition")
        self.ledger.append("transition", state=state, deadline_monotonic=deadline)
        self.state = state
