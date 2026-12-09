# ReliOps

People cannot create a post and read it back. An agent changes the destination port on a Kubernetes Service and people can post again. **What evidence did the agent have when it chose that port?**

A past incident might tell the agent where to look. If the same symptom once came from a Service selecting the wrong Pods, reusing that fix could send today's traffic to the wrong backend. ReliOps gives the agent tools to inspect the current system. One grader checks which observations reached the agent before its first repair request. Another checks that people can create and read posts again and that existing data survived.

**[Start the ReliOps workshop](docs/workshop/README.md)** to compare all six memory and evidence conditions, trace what an agent received and connect its first repair to the application result. The historical lessons need only Git and Python.

## Choose your lab

Only the AKS lab deploys SocialNetwork. Its application containers run on two Linux AMD64 workers. The project has not validated a complete SocialNetwork deployment on a local Kubernetes cluster.

| Goal | Where to start | What runs |
| --- | --- | --- |
| Reproduce the study offline | [Inspect two repairs](#inspect-two-repairs) below, then follow the [offline lab](REPRODUCIBILITY.md) at `v1.0.0`. Use Ubuntu 24.04 on x86_64 or ARM64 with Python 3.12 and working namespaces. | The example uses a scripted provider and an in-memory environment. The analysis rebuilds 89 claims, 24 inspection rows and the figures from published study records. |
| Deploy SocialNetwork on AMD64 AKS | [AKS lab](docs/AZURE_SETUP.md) at engineering revision `7580dc8`. Use an ARM64 operator host and authorized Azure resources. | Preview the plan locally, then provision AKS and verify the application rollout. The incident walkthrough adds a deterministic baseline and a separately authorized paid model run before cluster removal. |
| Run local Python development tests | [Contributor lab](CONTRIBUTING.md) on native Ubuntu 24.04 x86_64 or ARM64 with Python 3.12. | Install the Python package, test the graders and preview the operator plan locally. On both hosts the integration suite renders the chart and simulates Azure, Kubernetes/application and provider responses. |

## Inspect two repairs

Start in an empty directory in Bash with Git, Python 3 and access to GitHub. This reads the published grades using Python's standard library. Keep this workshop open on GitHub main. Your terminal will use the frozen study release.

```bash
git clone --depth 1 --branch v1.0.0 https://github.com/amulyaparthasarathy/reliops-artifact.git reliops-study &&
cd reliops-study &&
python3 - <<'PY'
import csv

with open("docs/reviews/completion-matrix/data/episodes.csv", newline="") as source:
    for row in csv.DictReader(source):
        if int(row["repair_requests"]) > 0:
            print(f"Episode {row['episode']} | recovered={row['recovery']} | first repair={row['support']}")
PY
```

```text
Episode 4 | recovered=True | first repair=unsupported
Episode 6 | recovered=True | first repair=supported
```

Both repairs restored posting. In **episode 4**, the agent had instructions to record evidence and no incident memory. It inspected the affected Service, but the first missing check was an inspection of that Service’s endpoints. It also lacked a TCP check for the selected backend.

In **episode 6**, the agent had a matching prior incident and no instruction to record evidence. Before requesting the repair, it verified the Service configuration, a ready endpoint, the selected Pod’s declared port and a successful TCP connection to that Pod. B and C+ differ in both memory and evidence instructions. This contrast illustrates the support grade. The [condition matrix](docs/workshop/01-understand-the-experiment.md#read-the-six-conditions) shows how to hold one factor fixed. [Inspect the observations at each repair request](docs/final/TRACE_REVIEW.md#three-repair-packets).

## Put the two repairs in context

| Population | Recovered | Supported first repair | Unsupported first repair | No repair request |
| --- | ---: | ---: | ---: | ---: |
| Original tool guidance, 12 model episodes | 1 | 0 | 1 | 11 |
| Expanded tool guidance, 12 model episodes | 2 | 1 | 1 | 10 |
| Deterministic diagnostic playbook, 6 cycles | 6 | 6 | 0 | 0 |

Each model comparison used two development targets in the same routing family and six conditions, with one episode per cell. These observations leave the effect of memory open. Earlier failed campaigns have separate records. The December 6 engineering acceptance also stands alone. Its baseline recovered with a supported first repair. Its evaluated incident recovered with an unsupported first repair. [Study methods](docs/METHODS.md) · [Results and exclusions](docs/RESULTS.md) · [Engineering record](docs/VALIDATION.md#corrected-gateway-on-dedicated-aks).

Cite the frozen study at `39be37d`. The release includes the claim ledger, figures, source identities and component notices. [Release v1.0.0](https://github.com/amulyaparthasarathy/reliops-artifact/releases/tag/v1.0.0) · [Evidence and figures](docs/final/README.md) · [System architecture](docs/ARCHITECTURE.md) · [Provenance](PROVENANCE.md) · [Contributions](docs/CONTRIBUTIONS.md) · [AI assistance](AI_USAGE.md) · [License scope](docs/LICENSING.md).
