# FD-3 reproduction · November 27, 2026 Pacific

For the current reader command and its eight data/vector hashes, use the [reader guide](../../REPRODUCIBILITY.md#install-the-reader) and [November 28 verification](REPRODUCIBILITY.md). The [evidence index](README.md) identifies each figure, table and trace packet. The [13-file manifest](FD3_OUTPUTS.sha256) records exact bytes for the November 27 source and environment below. It contains the same eight portable data, text, JSON and SVG outputs plus four PDFs and one PNG. The five additional binary files depend on the recorded rendering stack. The [current lab](../../REPRODUCIBILITY.md#check-the-output-bytes) separates the portable check from this historical byte-for-byte check. This record concerns offline work with sanitized public exports. The [historical reader record](REPRODUCIBILITY.md) distinguishes the earlier PR #56 installation from later verification.

## Which source answers which question?

| Identity | Role |
| --- | --- |
| `41475f42d18c1ed4324a6742679cb3efb5787c4c` (PR #54) | Experimental evidence publication. Historical source bindings on quantitative ledger rows point here. |
| `d299e6558cf08c987ba53ff2671b9329b46fa3a1` | M1 executed playbook. The [results](../reviews/2026-11-23_M1_TARGET_ADMISSION_RESULTS.json) bind six cycle receipts, candidate, admission and zero model calls. |
| `2d7019f5d4c67feddee4a67c8f38123548dd739a` and `76acc1f3493643f8b6acbcb302d9c04e384007d8` | Original M2 and M2-DOC executed sources, respectively. [Separate candidates and admission digests](../reviews/completion-matrix/comparison/comparison-provenance.json). |
| `f5b3f6dcdd3189756ba6a0c03dc16750cb7a5102` and `ed9ad469b5c4f6ff313d69ec6310b3fca728701b` | Clean-installed reader source and later PR #56 publication. Private historical 75-row CSV: `amulyaparthasarathy/reliops`, `docs/final/CLAIMS.csv` at `ed9ad469b5c4f6ff313d69ec6310b3fca728701b`, SHA-256 `58c35cfce119e83fc1294cbbcf749ba123a2e77fb9fb4aea983c8abe1c5115e0`. |
| `a880eb9258add4c83ca6707ebcff0d0b601ec440` (PR #57) | Accepted D1 scope. The generator checks the exact UTF-8 DELIVERY-003 section (heading through the blank line before the next level-two heading), SHA-256 `a9c3df1660367e544e5082573ea407ab6ad380a8ce12a7db5726dafa11569da5`. [Public decision excerpt](../DECISIONS.md) · Private publication record: `amulyaparthasarathy/reliops`, `docs/DECISIONS.md`, section `DELIVERY-003`, at `a880eb9258add4c83ca6707ebcff0d0b601ec440` |
| `0fb1e07140c63e6bc57bee5a4f377cea8451ce11` | FD-3 generator, tests and presentation data. The packaging commits add no research episodes or scientific freeze. |

Across the three executed Git trees, `src/reliops/evaluation/p5_support_v2.py` resolves to Git blob `4cc687d63af2b6c7803f53472df627799031f87f`, and `src/reliops/evaluation/delayed_write_recovery.py` to `4f95ecef056e2f1b730d579708ecd27438b89b1e`. This checks the two named grader files. Each cohort retains its candidate and actual admission. The input manifest pins the M1 result, original admission rows, both sanitized export paths, original and DOC exporter definitions, annotations and comparison. [Public inputs and SHA-256](inputs.sha256)

## Historical exact-byte reproduction, November 27

From the repository root, use the Python environment installed by the [documented reader route](../../REPRODUCIBILITY.md#install-the-reader). Use the same Bash session as the lab. Set `py` to the installed reader interpreter. The output path must be new.

```bash
py="$READER_PY"
work=$(mktemp -d)
manifest="$PWD/docs/final/FD3_OUTPUTS.sha256"
sha256sum -c docs/final/inputs.sha256
unshare -Urn "$py" -IB scripts/final/reproduce.py "$work/analysis"
(cd "$work/analysis" && sha256sum -c "$manifest")
unshare -Urn "$py" -IB -m unittest discover -s tests/final -v
```

The [89-row ledger](CLAIMS.csv) has SHA-256 `33e35166ff1c4a702f0055c0df3537c0fed9be9db0369a908569f202ac32f6c9`. Keyed comparison against the PR #56 CSV found all 75 prior IDs. Every field matched except the interpretation limit on SCOPE-admitted, SCOPE-proposed and SCOPE-heldout. Their original evidence bindings and inventory values are intact. The 14 additions comprise five M1 counts, eight direct-inspection/breadth counts and one assigned-request delivery fraction. Human-review fields remain pending.

## Verification and limits as of November 27

- **Input and row coverage.** Checked 12 ordered cells and six condition aggregates per model cohort, request/response/action joins, original admission member hashes, DOC delivery and visible-final receipts, and all six M1 cycle identities. Checked the three repair action outcomes and all six selected packet stop ordinals. Graders and private inventories were not replayed in FD-3.
- **Reader environment.** Reused the previously installed PR #56 reader venv on Ubuntu 24.04.3 LTS, Linux aarch64, CPython 3.12.3, Matplotlib 3.11.2. Nine focused tests passed. They include the installed-package synthetic entry point outside the checkout, missing/broken inputs, changed joins, the inspection rule, assigned-request denominator, M1 and packet checks. This verification reuses an installation. The earlier clean-install evidence belongs to its tested source.
- **Platform coverage.** The supplied persistent Dev Container reports `aarch64` (kernel) and `arm64` (dpkg). No accessible native Linux AMD64 reader host or designated reviewer environment was supplied. The earlier cluster worker architecture does not establish reader portability. The namespace-isolated ARM64 route remains the verified route.
- **Figures and tables.** Final report figures are 5.5 inches wide. Rendered the three PDFs with Poppler at 720 pixels wide and inspected the labels, panel edges, arrows and separate outcome dimensions. Checked a 5.5-inch table proof for units and column legibility. Each outcome cell spells out recovery and first-request support. The index supplies a diagram description, and the tabular sources expose each cell. The original published graphics remain available alongside the compact panels.
- **Outputs.** Two runs into fresh directories reproduced the [13 output hashes](FD3_OUTPUTS.sha256). The four legacy plotting outputs match the dated PR #56 record. The font cache is local runtime state. The [six review packets](TRACE_REVIEW.md) and owner outline (private historical source: `amulyaparthasarathy/reliops`, commit `fd5d5de3b7dcc5c79779821a53e650448c4bfbe0`, `docs/final/REPORT_OUTLINE.md`) are editorial artifacts versioned in Git.
- **Human evidence.** The prior static review covered the five baseline analysis files and three expected synthetic cases supplied by the owner. It established output agreement only. The owner execution source, environment, commands, explanation and findings on the six packets remain to be recorded from actual evidence. External reviewer acceptance remains unverified.
