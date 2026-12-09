# Sources available to readers

| Purpose | Source in this checkout |
| --- | --- |
| Study scope and design | [Accepted decision excerpt](DECISIONS.md), [methods](METHODS.md), [architecture](ARCHITECTURE.md) |
| Deterministic admission and failed attempts | [M1 record](reviews/2026-11-23_M1_TARGET_ADMISSION.md) |
| Separate admissions, source and retirement identities | [Original result](reviews/2026-11-24_M2_DEVELOPMENT_RESULTS.json), [completion record](reviews/2026-11-26_M2_DOC_COMPLETION_RESULTS.json), [comparison provenance](reviews/completion-matrix/comparison/comparison-provenance.json) |
| What counts as evidence for a repair | [Case review](final/TRACE_REVIEW.md), [support grader](../src/reliops/evaluation/p5_support_v2.py), [recovery grader](../src/reliops/evaluation/delayed_write_recovery.py) |
| Historical executable differences | [Executed-source file index](../reproducibility/executed-sources.csv) |
| Generate and inspect figures | [Generator](../scripts/final/reproduce.py), [panels](../scripts/final/report_figures.py), [matrix plotter](../scripts/m2/plot_matrix.py), [reader tests](../tests/final/test_reader.py) |
| Application provenance | [Chart source lock](../infra/socialnetwork/source.lock.json), [image lock](../infra/socialnetwork/images.lock.json) |

The `amulyaparthasarathy/reliops` repository (private) retains the full private archive, original planning documents and proposal. Some dated evidence contains references into that archive. All files used by the offline reader are local. Historical repository names, paths, commits and run IDs are retained as labeled provenance references, rather than required navigation. Public inspection and result regeneration require no private repository access. Regrading the historical episodes requires sealed inputs; repeating the original experiment also requires the private memory texts and historical campaign inputs.
