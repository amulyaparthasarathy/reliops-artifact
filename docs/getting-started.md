# Getting started with ReliOps

ReliOps asks two questions about a service incident. Did the application recover? Had the agent received enough evidence to justify its first repair when it requested the change? These grades can disagree even when the repair succeeds.

Choose a route below. Each starts at the public repository, `https://github.com/amulyaparthasarathy/reliops-artifact`. Keep this guide open on GitHub while you check out the revision for your route. Older checkouts include the documentation available at the time.

| I want to… | Start from | Host and external access |
| --- | --- | --- |
| Inspect the frozen study | `v1.0.0` → `39be37d539518aefbcd0030358dedb59fe278550` | Ubuntu 24.04, x86_64 or aarch64, CPython 3.12, Git, Bash, venv and working user/network namespaces. Public downloads during preparation. No account, cluster or paid inference. |
| Operate a dedicated acceptance environment | `7580dc8761e3ef41676266227df665b09c610b60` | Linux aarch64 operator, CPython 3.12, namespaces and bubblewrap, Azure CLI, kubectl and kubelogin. Public downloads, authorized Azure resources and direct OpenAI Responses access. The AKS workers are AMD64. |
| Develop and test a change | A branch from current public `origin/main` | Ubuntu 24.04 with CPython 3.12, Git, Bash and namespaces. Both reader architectures work for reader development. The portable integration harness needs aarch64, bubblewrap and public downloads. No cloud account or inference charges. |

## Reproduce the study

1. Follow [Reproduce the frozen study](../REPRODUCIBILITY.md) to check host isolation, clone and verify the tag, then install the locked dependencies into a new environment outside the checkout.
2. From the checkout run the reader. Inspect the three example result files. A positive probe delivered *after* a repair can accompany recovery but cannot support that first request.
3. Check the 89 claims, 24 inspection rows, tables, figures and eight reader hashes in your output directory. The guide also shows the stronger clean-export check. These results reproduce released summaries and a scripted fixture. Regrading sealed historical traces requires additional private evidence.

## Run one fresh acceptance

1. Follow [Install the dedicated AKS environment](AZURE_SETUP.md) from a fresh engineering checkout. Prepare **both** Python environments and the private account configuration before provisioning. Check your region, quota, network, account authority and cleanup window. The exercised profile uses two regular AMD64 workers in East US.
2. After installation, follow [Run one fresh engineering acceptance](LIVE_RUN.md) in the same checkout. Initialize and stage the run, pass the deterministic baseline and reset, then review fresh approval for one readiness request and at most one evaluated incident.
3. Inspect both grades and reset evidence, close out the run, then remove the installation. Finish with both dedicated groups absent, no pending mutations and the final private export retained. A closed incomplete attempt remains part of the installation record. This single-incident path measures a new engineering outcome and leaves the study populations fixed.

The December 6, 2026 acceptance ran at the engineering revision above. The baseline recovered with supported first repair. The model recovered with unsupported first repair under evidence-on, no-memory guidance. PR #3 subsequently published that observation on main at `1a60d6c`. Use the executed commit when attributing the result. [Validation and earlier attempt dispositions](VALIDATION.md#corrected-gateway-on-dedicated-aks)

## Develop and extend ReliOps

1. Follow [Contributing](../CONTRIBUTING.md) to branch from public main, install the runtime and run the gateway and grader tests on synthetic fixtures.
2. Select tests for the component you change. For staging, provider or installation work, run the isolated portable harness on ARM64. It keeps the real controller, actor and graders and simulates external transports.
3. Open a PR with the source revision, host, commands, results and remaining limits. A disconnected pass validates local behavior. A new scenario, provider or platform needs its own prospective validation.

For the system boundaries behind all three routes, see [Architecture](ARCHITECTURE.md).
