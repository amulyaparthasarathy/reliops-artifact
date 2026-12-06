# Evidence and figures

| Question | Where to inspect it |
| --- | --- |
| What did the graders count? | [89 claim rows](CLAIMS.csv) and [tables](TABLES.md) with separate units and denominators |
| What did the actor know at its first repair? | [Six reviewed cases](TRACE_REVIEW.md), including all three requested repairs |
| How often did a specific Service appear in successful reads? | [24 inspection rows](inspection.csv) and [marker limits](../RESULTS.md#exploratory-investigation-marker) |
| Which model cells recovered? | [Original matrix](panels/original.svg) and [expanded-guidance matrix](panels/documented.svg) |
| What did the deterministic playbook do? | [Six-cycle admission](../reviews/2026-11-23_M1_TARGET_ADMISSION.md) |
| Which records reach the evaluated actor? | [System diagram](panels/system.svg) and [architecture](../ARCHITECTURE.md) |

The [plot with measured intervals](../reviews/completion-matrix/figures/matrix.pdf) covers the expanded-guidance cohort. Open [the reader commands](../../REPRODUCIBILITY.md) to regenerate it and check the output identities. Earlier engineering failures are described in the [population and exclusion record](../RESULTS.md).

## Playbook methods

The playbook scans the catalog and workload inventory, checks selector consistency, declared ports and identity-bound TCP results, refreshes the precondition and permits one repair. The M1 controller limits each cycle to 32 requests. Each admitted cycle used 25 reads and one repair. All five earlier failed M1 campaigns retain their own dispositions. [Playbook](../../src/reliops/gateway/p5_client_v2.py) · [Controller](../../scripts/m1/controller.py) · [Six-cycle admission](../reviews/2026-11-23_M1_TARGET_ADMISSION.md)

## Inspection methods

The post hoc marker identifies a successful direct read of one numeric-case downstream Service. It matched original episodes 4, 8 and 10 and expanded-guidance episodes 4 and 6. In all twelve selector episodes the fault target’s request fingerprint differed from the marker, according to the canonical binding check. Zero hits there says nothing about whether the actor inspected the actual selector fault target. Other Service roles are unassigned. The source’s private binding check was not rerun during migration.
