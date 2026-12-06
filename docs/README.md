# ReliOps documentation

Start with [Getting started](getting-started.md) to select a checkout, check host requirements and follow your first run.

| Route | Guide and completion check |
| --- | --- |
| Reproduce the frozen study | [Offline reader](../REPRODUCIBILITY.md) — clone `v1.0.0`, run on Ubuntu 24.04 x86_64 or ARM64 with Python 3.12 and namespaces, and verify the three example grades and regenerated hashes. Only preparation needs public downloads. |
| Install and run the engineering acceptance | [Dedicated AKS setup](AZURE_SETUP.md) → [Live acceptance and closeout](LIVE_RUN.md) — use `7580dc8` on a Linux ARM64 operator with Python 3.12, public dependencies, an authorized Azure account and paid Responses access. Inspect grades, reset and confirmed removal. |
| Continue development | [Developer setup](../CONTRIBUTING.md) — branch from public main on Ubuntu 24.04, install the Python 3.12 runtime and pass a local scoring test. Run portable integration on ARM64 with public fixture downloads and simulated services. |

Use [Architecture](ARCHITECTURE.md) for trust boundaries, [Methods](METHODS.md) and [Results](RESULTS.md) for study interpretation, and [Validation](VALIDATION.md) for evidence by revision.
