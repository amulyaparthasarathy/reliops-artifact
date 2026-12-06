# Evidence and provenance policy

The candidate preserves the analysis paths and separately authenticates the four public evidence projections. [Export decisions](MIGRATION.md) distinguish the exact decision excerpt, hash-bound scientific inputs, sanitized operational material and private evidence.

The [migration plan](MIGRATION.md) controls the publication work. The [methods](METHODS.md) and [results summary](RESULTS.md) describe the scientific record that must remain intact.

## Preserve meanings and identities

Keep the original development comparison, expanded-guidance comparison, deterministic diagnostic baseline and failed campaigns separate. Preserve all admitted cells, including adverse outcomes and no-request non-recoveries.

Do not silently change condition assignments, memory relationships, observation order, first-repair boundaries, grading rules, inclusion criteria, denominators or timing values used in a measurement.

The latest delivery checkout is not the source that executed every experiment. Keep executed-source identifiers, later evidence-publication identifiers and the new public release identity distinct. A private commit hash alone is not accessible source for an outside reader. Publish reviewed source snapshots or mappings where needed.

## Public data and private evidence

A public sanitized export can support recomputation of its declared tables and figures. It does not automatically allow independent regrading of the original incident.

A reader who needs historical regrading would also need the original grading inputs, complete relevant inventories and matching executed code. If a sufficient safe projection can be released, document its schema and transformation and validate it separately. Do not create synthetic replacement receipts and present them as original evidence.

Keep credentials, kubeconfigs, raw private account records and unreleased evidence outside the public tree. Account identifiers are not all secrets, but should still have a deliberate publication treatment.

Sanitization must preserve the relationships required by analysis. Use consistent aliases within the required scope. Keep an internal transformation record with any sensitive mapping details, and a safe public record describing what changed without revealing removed values.

## The current analysis has a wider dependency set than its name suggests

At the reviewed canonical revision, `scripts/final/reproduce.py`:

- Resolves the checkout root from the script's location.
- Reads fixed paths under `docs/reviews/`.
- Verifies 24 entries in `docs/final/inputs.sha256`.
- Separately checks the exact accepted-scope section of `docs/DECISIONS.md`.
- Imports the cell order from `reliops.agent.m2_protocol`.
- Runs `scripts/m2/plot_matrix.py` and `scripts/final/report_figures.py`.
- Includes source paths and source-file hashes in its generated claim ledger.

The matrix plotter checks an additional nested export manifest. The dependency lock includes another lockfile. Package imports, tests and linked methods also need review.

Deleting a folder because it appears to contain old internal notes can break the public analysis.

### Exact 24-file input inventory at the reviewed revision

These paths are transcribed from the [original input manifest](../reproducibility/historical-inputs.sha256). The [destination validation](VALIDATION.md) records its verification.

| Number | Required path in the existing input manifest |
| --- | --- |
| 1 | `scripts/m2/plot_matrix.py` |
| 2 | `docs/reviews/m2-analysis-20261124/episodes.csv` |
| 3 | `docs/reviews/m2-analysis-20261124/responses.csv` |
| 4 | `docs/reviews/m2-analysis-20261124/actions.csv` |
| 5 | `docs/reviews/completion-matrix/data/episodes.csv` |
| 6 | `docs/reviews/completion-matrix/data/responses.csv` |
| 7 | `docs/reviews/completion-matrix/data/actions.csv` |
| 8 | `docs/reviews/2026-11-26_M2_DOC_COMPLETION.md` |
| 9 | `docs/reviews/2026-11-26_M2_DOC_COMPLETION_RESULTS.json` |
| 10 | `docs/reviews/completion-matrix/comparison/by-condition.csv` |
| 11 | `docs/reviews/completion-matrix/comparison/comparison-provenance.json` |
| 12 | `docs/reviews/completion-visible-finals/visible-finals.json` |
| 13 | `docs/reviews/completion-matrix/data/export-hashes.json` |
| 14 | `docs/reviews/completion-matrix/data/phase-intervals.csv` |
| 15 | `docs/reviews/completion-matrix/data/summary.json` |
| 16 | `docs/reviews/completion-matrix/data/treatment.csv` |
| 17 | `docs/reviews/completion-matrix/data/visible-finals.csv` |
| 18 | `docs/reviews/completion-matrix/data/delivery.csv` |
| 19 | `docs/reviews/2026-11-23_M1_TARGET_ADMISSION.md` |
| 20 | `docs/reviews/2026-11-23_M1_TARGET_ADMISSION_RESULTS.json` |
| 21 | `docs/reviews/completion-visible-finals/episode-review.csv` |
| 22 | `src/reliops/evaluation/m2_analysis.py` |
| 23 | `src/reliops/evaluation/m2_comparison.py` |
| 24 | `docs/reviews/2026-11-24_M2_DEVELOPMENT_RESULTS.json` |

### Exact decision-section dependency

The generator finds the heading beginning `## DELIVERY-003:` in `docs/DECISIONS.md` and verifies the section through the blank line before the next level-two heading. Its exact text is part of the existing check.

For a first release that keeps the generator unchanged, preserve that exact section and its expected parser boundaries. A file containing a shortened paraphrase, or a heading without the expected subsequent delimiter, is not equivalent.

The rest of the operational decision diary need not be copied solely because this section is required. Determine the minimal valid file structure and validate the actual exported candidate.

## Two safe migration approaches

### Preserve the existing analysis inputs

Keep the required original bytes and paths. Add a clear public index and plain-English methods around them. Explain historical names without renaming working scientific inputs.

This is the lower-risk first-release approach.

### Version a public transformation

When a required file needs redaction or relocation:

1. Preserve the private original unchanged.
2. Record the source path, source identity and original checksum.
3. Apply the reviewed transformation.
4. Record the public path, checksum and reason.
5. Compare scientific values, membership, ordering, grades and denominators.
6. Version the public generator and manifests as needed.
7. Run the public-candidate checks and document their actual result.

A matching newly generated checksum does not prove that a changed dataset retains its meaning. Do not update expected checksums simply to make an unexplained discrepancy disappear.

## Output expectations

The reviewed reader path distinguishes eight ordinary data/vector checks from thirteen historical exact-byte expectations. Keep those roles explicit. Do not present platform-dependent PDF or PNG byte differences as scientific result differences without investigating their contents.

Synthetic example journals contain runtime identities and timestamps. Test their meaningful behavior and grade relationships rather than inventing a historical output hash for a new run.

## Runtime isolation remains necessary

Reviewers can inspect public graders and scenario source. The evaluated actor must still receive only the inputs allowed by the experiment.

Do not mount the whole public repository into the actor, expose hidden assignment maps, or make reference answers, grading code, raw traces or administrator credentials reachable through its tools. Public development cases must not later be described as secret held-out tasks.

## Evidence status in the released documentation

Use distinct wording for:

- A planned feature.
- Code present in the release.
- A test actually run on a named candidate.
- A historical live result.
- A newly validated fresh installation.
- An unavailable private-evidence check.

Current results and their private-input limits are recorded in the [evidence index](final/README.md) and [validation](VALIDATION.md).
