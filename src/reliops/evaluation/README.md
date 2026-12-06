# Independent graders

For the scripted reader, follow [first-request support](p4_support.py) and [fixture recovery](p4_recovery.py) through the [local scoring tests](../../../tests/p4/test_scoring.py). Support uses confirmed deliveries before the first request. Recovery uses trusted application measurements and protected-state checks.

The portable [incident controller](../../../scripts/portable/run.py) calls the [support grader](p5_support_v2.py) on gateway events and [delayed-write recovery](delayed_write_recovery.py) on the private report, phase events and gateway journal. For the evaluated lane it also checks the [native treatment trace](m2_trace.py). Inspect the resulting `grades.json` as shown in the [acceptance tutorial](../../../docs/LIVE_RUN.md).
