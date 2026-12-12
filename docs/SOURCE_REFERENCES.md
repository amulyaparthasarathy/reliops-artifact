# Sources available to readers

| Purpose | Source in this checkout |
| --- | --- |
| Study scope and design | [Recorded scope decision](DECISIONS.md), [methods](METHODS.md), [architecture](ARCHITECTURE.md) |
| Scripted baseline and earlier attempts | [Baseline results and exclusions](reviews/2026-11-23_M1_TARGET_ADMISSION.md) |
| Included runs and their source versions | [Original comparison results](reviews/2026-11-24_M2_DEVELOPMENT_RESULTS.json), [tool-guide comparison results](reviews/2026-11-26_M2_DOC_COMPLETION_RESULTS.json), [source and run identifiers](reviews/completion-matrix/comparison/comparison-provenance.json) |
| What counts as evidence for a repair | [Case review](final/TRACE_REVIEW.md), [support grader](../src/reliops/evaluation/p5_support_v2.py), [recovery grader](../src/reliops/evaluation/delayed_write_recovery.py) |
| Code versions used in the original experiments | [Source file index](../reproducibility/executed-sources.csv) |
| Generate and inspect figures | [Generator](../scripts/final/reproduce.py), [panels](../scripts/final/report_figures.py), [matrix plotter](../scripts/m2/plot_matrix.py), [reader tests](../tests/final/test_reader.py) |
| Application provenance | [Chart source lock](../infra/socialnetwork/source.lock.json), [image lock](../infra/socialnetwork/images.lock.json) |

You can inspect the public records and rebuild the published analysis using the files in this checkout, without access to a private repository. The original planning documents, proposal and complete experiment archive remain in the private `amulyaparthasarathy/reliops` repository. Some dated records refer to that archive. Their repository names, paths, commits and run IDs document where the evidence came from.

Independently regrading the original episodes requires the private original evidence. Repeating the study also requires private memory narratives and historical experiment inputs.
