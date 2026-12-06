# ReliOps

ReliOps studies whether prior incident memory helps a model repair a service and whether observations delivered before the first repair support that repair. A separate grader checks whether the application actually recovered.

**Course reference:** [v1.0.0: offline research artifact](https://github.com/amulyaparthasarathy/reliops-artifact/releases/tag/v1.0.0) fixes the reader and study evidence at `39be37d539518aefbcd0030358dedb59fe278550`. Use that tag to cite the study. The dedicated installer and fresh-run commands are on the later engineering revision, not in `v1.0.0`; they do not add episodes to the study.

## Start here

[Choose a route in Getting started](docs/getting-started.md). Each walkthrough starts at a public clone and ends with a check you can perform yourself.

| Route | What you need | What you finish with |
| --- | --- | --- |
| [Reproduce the study](REPRODUCIBILITY.md) | Frozen `v1.0.0`, Ubuntu 24.04 x86_64 or aarch64, Python 3.12 and namespaces. Download public wheels once. | Three scripted example grades, 89 claims, 24 inspection rows and verified figures. No live account or sealed-trace regrading. |
| [Install on AKS](docs/AZURE_SETUP.md) and [run one acceptance](docs/LIVE_RUN.md) | Engineering checkout `7580dc8`, Linux aarch64 operator, Python 3.12, role isolation, Azure tools and approved Azure and direct OpenAI access. | One baseline, at most one evaluated incident, independent grades, recorded closeout and confirmed resource removal. Separate from the study. |
| [Develop and extend](CONTRIBUTING.md) | Branch from current public main. Use Ubuntu 24.04, Python 3.12, public dependencies and namespaces. Full portable integration runs on ARM64. | Focused test results and an isolated integration check using simulated external services. No cloud or paid inference. |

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
- [December 6 live engineering record](docs/VALIDATION.md#corrected-gateway-on-dedicated-aks) including grades, access retirement, reset and removal.
- [Contributions](docs/CONTRIBUTIONS.md), [AI assistance](AI_USAGE.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

Original software and synthetic fixtures use Apache-2.0. Eligible original documentation, figures and dataset curation use CC BY 4.0. Component exceptions and attribution accompany the [license scope](docs/LICENSING.md). [Publication validation](docs/VALIDATION.md)
