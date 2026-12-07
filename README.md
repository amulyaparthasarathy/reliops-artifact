# ReliOps

People cannot create a post and read it back. An agent changes the destination port on a Kubernetes Service and people can post again. **What evidence did the agent have when it chose that port?**

A past incident might tell the agent where to look. If the same symptom once came from a Service selecting the wrong Pods, reusing that fix could send today's traffic to the wrong backend. ReliOps gives the agent tools to inspect the current system. One grader checks which observations reached the agent before its first repair request. Another checks that people can create and read posts again and that existing data survived.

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

In **episode 6**, the agent had a matching prior incident and no instruction to record evidence. Before requesting the repair, it verified the Service configuration, a ready endpoint, the selected Pod’s declared port and a successful TCP connection to that Pod. With one episode per condition on this target, the comparison cannot establish a memory effect. [Inspect the observations at each repair request](docs/final/TRACE_REVIEW.md#three-repair-packets).

## Choose your lab

| Goal | Start here | What you'll see |
| --- | --- | --- |
| Run the scripted example and reproduce the study | [Offline lab](REPRODUCIBILITY.md) · Keep your `reliops-study` clone. Use Ubuntu 24.04, x86_64 or ARM64, Python 3.12 and working namespaces. | Compare two scripted traces where the connection check changes position. Regenerate 89 claims, 24 inspection rows and the figures from published inputs. |
| Operate a dedicated AKS installation | [AKS lab](docs/AZURE_SETUP.md) · Use engineering revision `7580dc8`, an ARM64 operator, two AMD64 workers and authorized Azure and OpenAI spending. | Check a deterministic baseline and reset, inspect one evaluated incident's grades, then verify removal of both resource groups. |
| Develop locally | [Contributor lab](CONTRIBUTING.md) · Branch from current public main on Ubuntu 24.04 with Python 3.12. | Run the scoring assertion for a repair that worked without supporting evidence. Use the ARM64 integration suite for changes that cross runtime boundaries. |

## Put the two repairs in context

| Population | Recovered | Supported first repair | Unsupported first repair | No repair request |
| --- | ---: | ---: | ---: | ---: |
| Original guidance, 12 model episodes | 1 | 0 | 1 | 11 |
| Expanded guidance, 12 model episodes | 2 | 1 | 1 | 10 |
| Deterministic diagnostic playbook, 6 cycles | 6 | 6 | 0 | 0 |

Each model comparison used two development targets in the same routing family and six conditions, with one episode per cell. These observations leave the effect of memory open. Earlier failed campaigns have separate records. The December 6 engineering acceptance also stands alone. Its baseline recovered with a supported first repair. Its evaluated incident recovered with an unsupported first repair. [Study methods](docs/METHODS.md) · [Results and exclusions](docs/RESULTS.md) · [Engineering record](docs/VALIDATION.md#corrected-gateway-on-dedicated-aks).

Cite the frozen study at `39be37d`. The release includes the claim ledger, figures, source identities and component notices. [Release v1.0.0](https://github.com/amulyaparthasarathy/reliops-artifact/releases/tag/v1.0.0) · [Evidence and figures](docs/final/README.md) · [System architecture](docs/ARCHITECTURE.md) · [Provenance](PROVENANCE.md) · [Contributions](docs/CONTRIBUTIONS.md) · [AI assistance](AI_USAGE.md) · [License scope](docs/LICENSING.md).
