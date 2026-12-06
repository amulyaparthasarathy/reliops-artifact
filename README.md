# ReliOps

ReliOps studies whether prior incident memory helps a model repair a service and whether observations delivered before the first repair support that repair. A separate grader checks whether the application actually recovered.

**Course reference:** [v1.0.0: offline research artifact](https://github.com/amulyaparthasarathy/reliops-artifact/releases/tag/v1.0.0) fixes the reader and study evidence at `39be37d539518aefbcd0030358dedb59fe278550`. Use that tag to cite the study. The dedicated installer and fresh-run commands are on the later engineering revision, not in `v1.0.0`; they do not add episodes to the study.

## Run the example and regenerate the report figures

From the checkout root on **Ubuntu 24.04 on x86_64 or ARM64 with Python 3.12, venv, pip and unprivileged user/network namespaces**, run the following. Only the wheel download needs external access.

```bash
reader=$(mktemp -d)
python3.12 -m venv "$reader/venv"
py="$reader/venv/bin/python"
"$py" -m pip download --only-binary=:all: -d "$reader/wheels" -r requirements-reader.lock
"$py" -m pip install --no-index --find-links="$reader/wheels" -r requirements-reader.lock
"$py" -m pip install --no-index --no-deps --no-build-isolation .
"$py" -m pip check
bash scripts/verify-reader.sh "$reader/venv" "$reader/output"
```

Open `$reader/output/example/probe-after-repair/result.json` to see a repair that restores the fixture even though the confirming TCP observation arrived too late to support the request. The installed example runs the real actor child, relay, gateway engine, receipt journal and P4 graders. Scripted responses, in-memory resources, application checks and usage are synthetic.

The same command rebuilds the 89 claims, 24 inspection rows, tables and figures under `$reader/output/analysis` from sanitized historical data. It checks eight data/vector hashes and runs the focused tests. [Reproduction details](REPRODUCIBILITY.md) · [Destination validation](docs/VALIDATION.md)

## What happened in the development study

| Population | Recovered | Supported first repair | Unsupported first repair | No request |
| --- | ---: | ---: | ---: | ---: |
| Original model cohort, 12 episodes | 1 | 0 | 1 | 11 |
| Expanded common tool guidance, 12 episodes | 2 | 1 | 1 | 10 |
| Separate deterministic playbook, 6 cycles | 6 | 6 | 0 | 0 |

Each model cohort covered the same two development targets and six memory/evidence conditions, with one observation per cell. The targets share one routing lineage. The sequential cohorts do not identify a causal effect of the guidance or a general memory benefit. Earlier failed campaigns retain their own dispositions. The owner accepted a development case study and deferred the held-out, retrieval and external-comparator studies. [Cases and grades](docs/final/TRACE_REVIEW.md) · [Methods](docs/METHODS.md) · [Failed campaigns and interpretation](docs/RESULTS.md)

## Inspect the system

- [Actor and relay](src/reliops/agent/README.md), [gateway](src/reliops/gateway/README.md), [graders](src/reliops/evaluation/README.md) and [memory assignment](src/reliops/memory/README.md).
- [Evidence and figures](docs/final/README.md), [export inventory](reproducibility/export-inventory.csv) and [historical source identities](PROVENANCE.md).
- [Install the locked application on dedicated AKS](docs/AZURE_SETUP.md) and [initialize one fresh acceptance run](docs/LIVE_RUN.md). Start offline with `python3.12 scripts/portable/installation.py plan --config configs/examples/azure-installation.example.json`. The [live engineering record](docs/VALIDATION.md#live-engineering-validation) distinguishes the observed application rollout from baseline, provider and reset results. Historical regrading requires sealed private inputs.
- [Contributions](docs/CONTRIBUTIONS.md), [AI assistance](AI_USAGE.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

Original software and synthetic fixtures use Apache-2.0. Eligible original documentation, figures and dataset curation use CC BY 4.0. Component exceptions and attribution accompany the [license scope](docs/LICENSING.md). [Publication validation](docs/VALIDATION.md)
