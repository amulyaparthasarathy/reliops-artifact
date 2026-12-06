# Validation and its limits

For the publication commit, open its [native reader workflow](https://github.com/amulyaparthasarathy/reliops-artifact/actions/workflows/offline-reader.yml) and select the run with the matching checkout SHA. Each architecture publishes the measured results and source/run identities in `results.json`, alongside the five figures, attribution and license texts. [Local reproduction](../REPRODUCIBILITY.md)

The [frozen public reader run](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47615951144) tested `39be37d539518aefbcd0030358dedb59fe278550` on both native architectures. The [offline release](https://github.com/amulyaparthasarathy/reliops-artifact/releases/tag/v1.0.0) names that commit, not the subsequent engineering implementation.

## Subsequent installation and run checks

The [portable workflow](https://github.com/amulyaparthasarathy/reliops-artifact/actions/workflows/portable-integration.yml) is a separate check. Inspect its checkout SHA and individual test results before attributing a pass to any revision. It uses private temporary directories and synthetic external responses; it does not exercise Azure IAM, cloud quotas, worker scheduling or a real provider. No new live acceptance episode is part of the published study.

To repeat it on a Linux ARM64 operator host, use Python 3.12, `bwrap`, `unshare`, `ip`, `git`, `jq`, `openssl`, `curl` and the standard Linux build/archive tools. Run from the public repository root. The downloads and application preparation fetch public dependencies only; the test itself has only loopback. Use the repository and a trusted operator-controlled wheelhouse, not a bundle received from an unknown source.

```bash
umask 077
work=$(mktemp -d)
python3.12 -m venv "$work/download"
py="$work/download/bin/python"
"$py" -m pip download --only-binary=:all: -d "$work/runtime-wheels" -r requirements-p3.lock
"$py" -m pip download --only-binary=:all: --require-hashes -d "$work/provider-wheels" -r requirements-p6-provider.lock
"$py" -m pip install --no-index --find-links="$work/runtime-wheels" -r requirements-p3.lock
"$py" -IB scripts/portable/application.py "$work/fixture" > "$work/prepared.json"
bash scripts/portable/verify-export.sh "$(git rev-parse HEAD)" "$work/runtime-wheels" "$work/provider-wheels" "$work/prepared.json" "$work/result"
```

A separate local check used a real, disposable Kubernetes API server and etcd on ARM64 Ubuntu 24.04.3 (Python 3.12.3, Kubernetes v1.36.2). It admitted the namespace and 81 rendered objects, interrupted creation, resumed without replacing bound UIDs, rejected foreign/replaced/drifted resources, and timed out waiting for the 27 Deployments. There were **no nodes or workload controllers**, so the timeout was the expected result, not evidence of an application rollout. Exact tested SHA-256 identities: installer `04b68bc851db54fea8be71a27f23fbf60780662ba285912c5bcbb37ab6f332ca`, render `ba5ca1f2863ed4e89e8c4e79e5b9007aabfed38dbe094e68c0d28d2510812b66`. [Opt-in API-server check](../tests/portable/test_application_envtest.py)

## Private staging evidence

The following records describe the validated staging repository. On the final PR head `3241c2120a45edeaad2cee675ac450dd839e1d27` and the later staging merge `0f2f95f82f07ffa04905a5485739c39862a8cd64`, both native readers passed 50 focused and six rejection tests each. The two trees were identical. [Private PR-head validation](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612974633) · [Private staging-main validation](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47613754881)

## Local ARM64 environment and isolation

The local branch `migration/public-release-clean` descends directly from scaffold `29a7986133bb2862360bf513131626436e30f18b`. The canonical delivery source is `fd5d5de3b7dcc5c79779821a53e650448c4bfbe0`. The operator used an ARM64 Ubuntu 24.04.3 installation, Linux 5.15.167.4 WSL2 and CPython 3.12.3. The tested rendering stack used Matplotlib 3.11.2, FreeType 2.14.3 and zlib 1.3. The wheel inventory binds the 39 local dependency archives. [Dependencies](../reproducibility/reader-dependencies.csv)

A fresh Git archive was the only project checkout mounted in a bubblewrap filesystem with an empty home, cleared environment, local wheelhouse and a new virtual environment. The original checkout, operator home and state directory were inaccessible. A new user/network namespace had only loopback. Installation used the local wheels and the archived project. The example ran outside the checkout. Each example, analysis and focused test process also entered a network namespace. To repeat from the repository root with the README wheelhouse and a new directory, run:

```bash
revision=$(git rev-parse HEAD)
bash reproducibility/verify-export.sh "$revision" "$reader/wheels" "$reader/clean-export"
```

## Observed outcomes

| Check | Local result |
| --- | --- |
| Installed project | Built and installed the project wheel. Dependency check passed. |
| Probe before repair | Supported first repair, recovered |
| Probe after repair | Unsupported first repair, recovered |
| Finish without repair | No request, no recovery |
| Research outputs | 89 claims and 24 inspection rows. Both twelve-cell cohorts retained their own order, six conditions and independent grades. The six deterministic cycles and failed campaigns retained their separate dispositions. |
| Portable hashes | All eight original hashes matched. |
| Historical ARM64 rendering | All thirteen original hashes matched. Both matrix PNG and PDF compared byte-for-byte with the committed originals. |
| Focused tests | 9 installed reader tests, 30 P4 scoring tests, 7 recovery tests, 2 memory tests and 2 cohort comparison tests passed. |
| Actual generator failure behavior | Six disposable-copy checks rejected a missing projected input, a changed projected input, a removed manifest entry, a changed historical manifest, an altered accepted decision and a missing following heading. Each yielded exit 1 before creating output. |
| Figure inspection | Reviewed all four PDF renderings and the matrix PNG. Both grades, six condition labels, system boundary and measured-interval medians were readable. |

The [verification script](../scripts/verify-reader.sh) runs the installed example, generator, eight-file check and tests. The [export harness](../reproducibility/verify-export.sh) runs the six input-contract failure tests, checks the thirteen-file manifest and performs both binary comparisons. Historical output checksums and scientific results keep their original bytes. [Portable outputs](final/READER_OUTPUTS.sha256) · [Historical outputs](final/FD3_OUTPUTS.sha256)

## Evidence and package review

Compared all 24 historical inputs to the canonical revision and all 24 destination inputs to the release manifest. Twenty are byte-identical to the historical inputs. For the four derivatives, the six M1 cycle objects, twelve original outcome objects, admission identities, condition order, counts and exclusion table were checked against the historical files. The accepted decision and its closing boundary were checked separately. The original and destination nineteen-member analysis manifests, both completion manifests, seven plot-data hashes and eight embedded interface digests were checked independently. The inventory retains both digest sets. [Projection methods](MIGRATION.md)

The complete candidate was reviewed before committing. The outgoing commit and blob set was reviewed against the private destination's advertised main. The review covered private identifiers and crosswalk originals, credential patterns, excluded-file identities, operating profiles and administrative windows, historical source copies, file modes and file types. PDF review included decoded streams, extracted text, attachment counts, metadata and fonts. PNG metadata, decoded image contents, SVG text and references were inspected. The distribution contains no fetched chart archive, installation wheel, raw private record archive or font file. The upstream patch comparison used the pinned template blobs and a temporary copy. Both patched blobs matched the historical patch output; reversing the distributed insertions recovered both originals. [Third-party notices](../THIRD_PARTY_NOTICES.md)

## GitHub-hosted reproduction

On December 6, 2026, both native Linux reader jobs checked out PR head `99477f77328f7806eb2c4a6b70ec62a4e89be168` on attempt 1. Each used Ubuntu 24.04.5 LTS, CPython 3.12.3, Matplotlib 3.11.2, NumPy 2.5.5, Pillow 13.0.0, fontTools 4.68.0, FreeType 2.14.3 and zlib 1.3. The workflow verified the checkout and architecture before the build. The fresh, loopback-only export installed the wheelhouse and project with no private checkout or provider credentials. [Native x86_64 job](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612756569/job/145965918649) · [Native ARM64 job](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612756569/job/145965918835)

| Observed result | x86_64 | aarch64 |
| --- | --- | --- |
| Probe before repair / probe after repair / finish without repair | Supported and recovered / unsupported and recovered / no request and no recovery | Same three grades |
| Regenerated claims / inspection rows | 89 / 24 | 89 / 24 |
| Focused tests / integrity rejection tests | 50 / 6 passed | 50 / 6 passed |
| Portable hashes / historical hashes | 8 of 8 / 13 of 13 | 8 of 8 / 13 of 13 |
| Matrix PDF / PNG versus archived bytes | Both identical | Both identical |

Each artifact contained one results JSON, the three panel PDFs and the matrix PDF and PNG. Direct comparison of the downloaded figures found all five byte-identical across the two architectures and against the reviewed local ARM64 outputs. The x86_64 PDFs rendered with legible cohort grades, system boundaries, interval labels and medians. [Run and selected artifacts](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612756569)

### Corrections and checkout identities

| Commit or checkout | Evidence |
| --- | --- |
| Initial upload `1c3aff0a9308ff06e0b201a0b3f379e30a471891` | Package installation succeeded. Ubuntu denied the first user-namespace UID mapping on the [push reader](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612475633) and the [initial PR reader](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612479646). The latter used synthetic merge `fce74d4c69134a3c374cdfece89bfbc16aca3adc`. |
| `d11650f2aeae685c5c18f3231ce75e5bb201ed8a` | Added explicit PR-head checkout, the native runner pair, the x86_64 loader path, a namespace preflight and selected evidence upload. Both jobs stopped during profile loading. The runner parser treated the stdin argument as a filename. [Setup run](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612677381) |
| `99477f77328f7806eb2c4a6b70ec62a4e89be168` | Loading the profile from a named runner-temporary file allowed the namespace probe and isolated reader to pass on both architectures. The scaffold check also passed on the [push head](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612753643) and [synthetic PR merge](https://github.com/amulyaparthasarathy/reliops-public/actions/runs/47612756579) `e438c7733bd019767410ec25d838b925e070d47a`. |

Private historical regrading still requires sealed inputs. Fresh Azure portability and live provider execution remain unvalidated. The publication uses the [approved component scope](LICENSING.md). [Release checklist](RELEASE_CHECKLIST.md)
