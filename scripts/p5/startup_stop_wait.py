"""Read-only startup-transition wait inside an existing closeout deadline."""
from readiness_policy import need


def wait_starting(initial, read, check, remaining, sleep, *, reserve, pending_states=('Starting',)):
    value = initial
    for _ in range(40):
        power, state = check(value)
        if state not in pending_states:
            return value
        need(power == 'Running', 'unexpected startup power during closeout')
        need(remaining() > reserve + 15, 'startup wait would consume shutdown proof reserve')
        sleep(15)
        # Host suspension may exhaust wall time even after the earlier check.
        need(remaining() > reserve, 'startup wait deadline expired; no additional read')
        value = read()
    raise ValueError('finite closeout startup observation ceiling')
