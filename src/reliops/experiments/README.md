# Historical experiment controls

The original [stage ledger](m12_stage.py) binds historical eligibility, authority and prerequisite evidence before admitting work. Versioned policies in this package preserve each study campaign's conditions and budgets. Use the [executed-source index](../../../PROVENANCE.md) when interpreting them.

A new installation uses the separate [portable controller](../../../scripts/portable/run.py) and fresh run-specific approval. The [enrollment tests](../../../tests/portable/test_run.py) show that changing a run label cannot replace a consumed attempt.
