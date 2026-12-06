# Provenance

The canonical research source is `amulyaparthasarathy/reliops` at `fd5d5de3b7dcc5c79779821a53e650448c4bfbe0`. This repository begins with a file export of private staging main `0f2f95f82f07ffa04905a5485739c39862a8cd64`, tree `8548378e5c67624a0a8ee2f9fccaabad0a3aba09`, after [private staging PR #1](https://github.com/amulyaparthasarathy/reliops-public/pull/1). Its independent root contains only the publication files. Historical execution and admission identities belong to the original experiments.

| Canonical commit | Role |
| --- | --- |
| `d299e6558cf08c987ba53ff2671b9329b46fa3a1` | Executed six deterministic cycles |
| `2d7019f5d4c67feddee4a67c8f38123548dd739a` | Executed original twelve-episode comparison |
| `76acc1f3493643f8b6acbcb302d9c04e384007d8` | Executed expanded-guidance comparison |
| `41475f42d18c1ed4324a6742679cb3efb5787c4c` | Evidence publication identified in the claims |
| `fd5d5de3b7dcc5c79779821a53e650448c4bfbe0` | Delivery source for this export, including the installed example and reader |

The [executed-source index](reproducibility/executed-sources.csv) maps historical package modules, model and gateway configuration, study controllers and protocols to the exact file to inspect. Where the same file serves multiple commits the index reuses it. Changed versions are under `reproducibility/historical/`. Each row retains the original digest and records the inspectable digest when distributed. A private administrative diagnostic and the withheld provider catalog are indexed by historical identity only. The M1 playbook and historical support and recovery graders can be inspected without private GitHub access. This is a source comparison, independent of the [candidate and admission identities](docs/reviews/completion-matrix/comparison/comparison-provenance.json). Live historical qualifications also required private records.

The [file inventory](reproducibility/export-inventory.csv) records original and destination digests, projection methods and exclusions. The staging digest column identifies the immediate input to each publication transformation. See the [catalog disposition](docs/MIGRATION.md#provider-catalog) and [license scope](docs/LICENSING.md).

The [current reader manifest](docs/final/inputs.sha256) binds the 24 destination inputs. The [historical manifest](reproducibility/historical-inputs.sha256) binds the original 24 files. A ledger row's source commit and digest refer to historical evidence. The [projection record](docs/MIGRATION.md) explains how to locate and authenticate the available bytes. The original scaffold ZIP has a separate historical manifest.

## Subsequent engineering

The annotated `v1.0.0` release points to the independent public root `39be37d539518aefbcd0030358dedb59fe278550` (tree `1db3da232dae8701e931d8c55a5c4925a14f3dfc`). [Both public native reader jobs](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47615951144) passed on that commit. The export inventory remains a record of that export, not a manifest of later commits. Subsequent engineering changes have their own Git identities and do not identify code executed in the historical study.

For a new installation, obtain the selected commit from the publication repository and record `git rev-parse HEAD HEAD^{tree}` before creating a private export. The controller reads the clean checkout identity or recomputes the source tree in a `git archive` export, including executable modes and reversal of Git's two identity substitutions. This detects changed source bytes; an archive's own metadata is not a signature authenticating its origin. Do not accept an arbitrary third-party archive as a trusted commit. The staged role digests and application receipt belong to the new run only.
