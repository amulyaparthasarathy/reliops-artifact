# ReliOps workshop

In two recorded episodes, changing a Service port restored posting. In one, the agent first verified that the selected backend listened on the proposed port. In the other, it requested the repair without that check. Follow the observations back to the agent's inputs, then compare the independent grades.

Lessons 1 to 4 inspect released records from the historical study. The offline lab runs scripted examples and rebuilds published results. The live path runs one fixed incident configuration. Regrading the historical episodes requires sealed inputs, and repeating the original 24-episode study requires memory texts and campaign inputs that are not included in this release. [Public sources and limits](../SOURCE_REFERENCES.md) · [Glossary](../GLOSSARY.md)

## Choose a path

| What you want to do | Starting environment | What you will have at the end |
| --- | --- | --- |
| Understand the experiment | Bash, Git, Python 3.7 or newer and GitHub access for the clone. No package install or account credentials. | A six-condition comparison for one fault, a response-by-response evidence check and diagnostic outcomes for two separate cohorts. Start below. |
| Run offline examples and rebuild results | Ubuntu 24.04 x86_64 or ARM64, CPython 3.12, working user and network namespaces. | Three scripted traces from the installed actor, relay and gateway in an in-memory environment, plus regenerated tables and figures. The [offline lab](../../REPRODUCIBILITY.md) uses the frozen `v1.0.0` release at `39be37d`. |
| Develop and test locally | Native Ubuntu 24.04 x86_64 or ARM64. Follow the contributor guide's pinned source and setup. | Installed Python components, local operator plan and role integration with simulated services. [Contributor lab](../../CONTRIBUTING.md) |
| Deploy and run one fresh incident | Separately authorized Azure resources and model access. The recorded live configuration uses an ARM64 operator and two AMD64 AKS workers at `7580dc8`. | A deployed SocialNetwork application, a scripted baseline, and an evaluated agent run with separate grades, reset evidence and removal checks. [Install](../AZURE_SETUP.md) → [tour the environment](05-explore-the-environment.md) → [run the incident](../LIVE_RUN.md) → [remove the installation](../AZURE_SETUP.md#8-remove-the-installation-and-verify-absence). |

**The live runner uses the port-number fault and condition B, with evidence instructions on, zero memory bytes and expanded tool guidance.** All six conditions are available for historical inspection. Running a configurable six-condition experiment on a fresh cluster would require additional engineering and experiment inputs. The offline example teaches receipt timing and grading using three scripts. The native integration tests simulate external services. A complete local Kubernetes deployment of SocialNetwork and live acceptance from an x86_64 operator remain unvalidated. [What each workflow validates](../VALIDATION.md#what-each-workflow-validates)

## Start the historical lessons

Read these pages on GitHub main. Each lesson begins with its goal, mode, prerequisites, execution revision and terminal location. Follow the command, inspect the expected result, and check your understanding before continuing.

In a Bash terminal, start in a directory where you can create a new clone. The command prints the full path and revision you will inspect. Keep that revision with any notes or exported terminal output from your walkthrough.

```bash
git clone --branch main https://github.com/amulyaparthasarathy/reliops-artifact.git reliops-workshop &&
  cd reliops-workshop &&
  WORKSHOP=$(pwd -P) &&
  printf '%s\n' "$WORKSHOP" && git rev-parse HEAD
```

Keep this terminal at the clone root for lessons 1 to 4. They read the published study exports carried forward from `v1.0.0`. The workshop helper lives on main. To resume in a new terminal, open the printed directory and set `WORKSHOP=$(pwd -P)` there. If you already have the tagged `reliops-study` clone from the offline lab, keep it for the installed lab and use a second terminal for this main checkout.

1. [Understand the experiment](01-understand-the-experiment.md). Locate the first repair and identify what the agent knew at that point.
2. [Compare assigned memories](02-memory.md). Follow one target across six cells and check whether the requests carried the assigned memory.
3. [Read the evidence records](03-evidence.md). Inspect a complete record, a citation issue and an independent outcome.
4. [Compare tool guidance](04-tool-guidance.md). Read a diagnostic description and count what happened when each cohort called it.
5. [Explore the deployed environment](05-explore-the-environment.md). Take the operator route after AKS installation, or read the tour alongside the diagram.

Each row in the historical exercises belongs to an existing episode with its own history and reset boundary. You can finish the historical path without a cluster, a provider, the source memory texts or sealed traces. [Public sources and provenance](../SOURCE_REFERENCES.md)
