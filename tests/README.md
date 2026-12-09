# Local test map

Start with the [contributor setup](../CONTRIBUTING.md) for the Python environment and first test. The suites use Python's standard `unittest` discovery.

| What you are checking | Tests and boundary |
| --- | --- |
| Installed reader and analysis | [Installed reader](final/test_reader.py) runs the package from outside the checkout and checks network rejection, invalid joins, the ledger and tables, case boundaries and delivery denominators. [Input rejection](final/test_input_contract.py) exercises disposable copies. The [reader harness](../reproducibility/verify-export.sh) adds both manifest checks and binary comparisons. |
| Gateway evidence and graders | [Scoring](p4/test_scoring.py) exercises delivery order, mutations and separate grades. [Delayed-write recovery](m12/test_recovery.py) checks functional grading with historical synthetic fixtures. |
| Historical treatment and analysis | [Memory delivery](p7/test_memory_delivery.py) checks paired bytes and empty-memory conditions. [Comparison](analysis/test_m2_comparison.py) checks the development cohorts. |
| Installation lifecycle | [Installer](portable/test_installation.py) simulates CLI responses to exercise account/ownership checks, pending operations, cleanup and reconciliation. [Image pins](portable/test_application_pins.py) checks the admitted container inventory. |
| Run and role boundaries | [Enrollment and reservations](portable/test_run.py) and [coupled integration](portable/test_integration.py) cover one-run binding, proposal, real staged processes, accounting and independent grading. [Fixture proof](portable/test_fixture_proof.py) exercises scientific closeout checks. |

For the portable suite use the [native x86_64 and ARM64 harness](../scripts/portable/verify-export.sh) with the two wheelhouses and the pinned chart/Helm receipt prepared in [Contributing](../CONTRIBUTING.md). Running discovery over the whole portable directory in an ordinary networked shell misses its required isolated environment. Its external transports are synthetic. The [separate opt-in control-plane test](portable/test_application_envtest.py) requires a specific local ARM64 API-server archive and has no worker nodes.
