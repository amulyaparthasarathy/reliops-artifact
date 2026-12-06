# Read the offline results

Start with [Reproduce the frozen offline study](../REPRODUCIBILITY.md) to clone the exact release, install the reader and create the output directory. Once the reader exits zero, open `example/probe-after-repair/result.json` under that directory.

| Field | How to read it |
| --- | --- |
| `steps` | Each entry names a tool and shows the result delivered to the actor. Use `sequence` to locate the TCP diagnostic relative to the first `set_service_target_port` request. |
| `first_request_support.classification` | In this case the grader returns `unsupported`. The actor had seen a port declaration by the time it requested repair. The successful connection test arrived later. |
| `recovery_fixture_grade.verified_recovery` | The independent functional checks return `true`. A working service can follow an unsupported repair. |
| `final` | The actor's own closing text. Both grades come from independent checks. |

Compare that file with `example/probe-before-repair/result.json` to see which delivered observation changes the support grade. The scripted cases teach the grading boundary. For the historical evidence, open `analysis/CLAIMS.csv` and inspect the unit and denominator of each claim. The two twelve-episode model cohorts and the six deterministic cycles retain separate populations. The later live engineering acceptance is outside this frozen analysis.

For interpretation, read the [reviewed historical cases](final/TRACE_REVIEW.md), [cohort results and exclusions](RESULTS.md), and [reader validation record](VALIDATION.md#observed-outcomes).
