# Evidence and figures

| Question | Where to inspect it |
| --- | --- |
| What did the graders count? | [89 claims and their supporting sources](CLAIMS.csv) and [tables](TABLES.md) with separate units and denominators |
| Which observations had the agent received before its first repair? | [Six reviewed cases](TRACE_REVIEW.md), including all three requested repairs |
| How often did a specific Service appear in successful reads? | [24 inspection rows](inspection.csv) and [marker limits](../RESULTS.md#exploratory-investigation-marker) |
| Which agent runs recovered? | [Original comparison](panels/original.svg) and [tool-guide comparison](panels/documented.svg) |
| What did the scripted diagnostic playbook do? | [Scripted baseline results](../reviews/2026-11-23_M1_TARGET_ADMISSION.md) |
| Which records reach the agent? | [System diagram](panels/system.svg) and [architecture](../ARCHITECTURE.md) |

The [plot with measured intervals](../reviews/completion-matrix/figures/matrix.pdf) covers the group with expanded tool guidance. Follow the [offline example and analysis guide](../../REPRODUCIBILITY.md) to regenerate it and verify that the output matches the published file. Earlier development failures are described in the [included runs and exclusions](../RESULTS.md).

## Playbook methods

The playbook scans the catalog and workload inventory, checks selector consistency, declared ports and TCP results tied to the inspected resources, refreshes the precondition and permits one repair. Its controller limits each cycle to 32 requests. Each cycle included in the baseline results used 25 reads and one repair. The five earlier failed campaigns are documented separately with their recorded outcomes. [Playbook](../../src/reliops/gateway/p5_client_v2.py) · [Controller](../../scripts/m1/controller.py) · [Scripted baseline results](../reviews/2026-11-23_M1_TARGET_ADMISSION.md)

## Inspection methods

The post hoc marker identifies a successful direct read of one numeric-case downstream Service. It matched original episodes 4, 8 and 10 and expanded-guidance episodes 4 and 6. In all twelve selector episodes the fault target’s request fingerprint differed from the marker, according to the canonical binding check. Zero hits there says nothing about whether the actor inspected the actual selector fault target. Other Service roles are unassigned. The source’s private binding check was not rerun during migration.
