# ReliOps

*Studying memory and evidence in AI incident response*

**ReliOps is a research system for studying how AI agents use memories of past incidents and evidence from the current system to diagnose and repair Kubernetes application failures.**

A past incident can suggest where to investigate, but similar symptoms can have different causes. ReliOps investigates **when prior-incident memory helps or misleads an agent**, and **whether explicit evidence tracking improves the support for its repair decisions**.

The system introduces controlled faults into a microservices application, gives an agent diagnostic tools and bounded repair actions, and evaluates two outcomes independently: **whether the application recovered** and **whether the required observations reached the agent before its first repair request**.

This repository contains the implementation, a guided workshop, and reproducible artifacts from a **24-episode development case study**. Start with the workshop to explore the experiments and results without a cloud account.

**[Start the guided workshop](docs/workshop/README.md)** · [Explore the architecture](docs/ARCHITECTURE.md) · [Rebuild the published results](REPRODUCIBILITY.md)

<a id="choose-your-lab"></a>

## Start here

Explore the recorded study, run scripted offline examples, rebuild the published analysis, or try one live incident on AKS. Choose the activity that matches your goal.

Read the guides on current **main**. Each guide explains the prerequisites, identifies the source version to use, and shows the expected results.

| Your goal | What you can do | Where to start |
| --- | --- | --- |
| **Understand the experiment** | Compare all six conditions and inspect evidence delivery and repair decisions in released records. Git and Python are sufficient. | **[Guided workshop](docs/workshop/README.md)**. Recommended first visit. Use current `main` and record `git rev-parse HEAD`. |
| **Run offline examples and rebuild results** | Run three scripted cases through the installed components in an in-memory environment, then regenerate the published analysis. | [Offline lab](REPRODUCIBILITY.md), using the preserved study release `v1.0.0`. |
| **Deploy and run one live incident** | Install SocialNetwork on AKS and run the destination-port fault with evidence instructions, no prior-incident memory and expanded tool guidance (condition B). | [AKS setup](docs/AZURE_SETUP.md) → [environment tour](docs/workshop/05-explore-the-environment.md) → [live run](docs/LIVE_RUN.md). Follow the setup guide's source version instructions and finish with [removal](docs/AZURE_SETUP.md#remove-the-installation). |
| **Explore or extend the implementation** | Install the Python components, test the graders and exercise role integration with simulated services. | [Contributor guide](CONTRIBUTING.md). Follow its source version and setup instructions. |

All six conditions can be explored in the **recorded study**. You can rebuild the published analysis from released summaries. Independently regrading the original episodes requires their private original evidence, and repeating the 24-episode study also requires private memory narratives and historical experiment inputs. The live lab creates a new episode, separate from the study. [Study materials and reproduction limits](docs/MIGRATION.md#public-transformations).

The offline and contributor paths support native Ubuntu 24.04 on x86_64 and ARM64. The recorded live configuration uses an ARM64 operator and AMD64 AKS workers. A complete local Kubernetes deployment and a live run from an x86_64 operator have not been validated. [Tested workflows and environments](docs/VALIDATION.md#what-each-workflow-validates).

## How ReliOps works

The experiment controller prepares a healthy SocialNetwork microservices application, activates a controlled Kubernetes routing fault, and lets an AI agent investigate through restricted tools. It records the observations delivered to the agent and any repair requests. Independent graders evaluate the decision and application behavior, then the controller verifies that the application has been reset and the episode's access has been revoked.

```mermaid
flowchart TD
    Inputs["Assigned memory and evidence instructions"] --> Agent["AI agent"]
    Agent <-->|"Requests and observations"| Tools["Bounded tools and delivery records"]
    Tools <-->|"Inspect and repair"| App["Kubernetes application"]
    Tools -->|"Delivered observations and repair requests"| Support["First-repair support"]
    App -->|"Independent functional checks"| Recovery["Application recovery"]
```

| Outcome | What the grader checks |
| --- | --- |
| **Application recovery** | Whether the required application behavior was restored while preserving protected state and constraints. |
| **First-repair support** | Whether the required relevant observations reached the agent before its first repair request. Later observations cannot retroactively support that request. |

The agent's final explanation and evidence-record format are separate from these grades. The [architecture](docs/ARCHITECTURE.md) describes the controller, agent, tool gateway and isolation boundaries. The [methods](docs/METHODS.md#two-independent-outcome-measurements) define both outcomes.

<a id="inspect-two-repairs"></a>

### Two repairs, different support

In two recorded episodes, changing a Service destination port restored posting. One agent first verified the Service configuration, a ready endpoint, the selected Pod's port and a successful TCP connection. The other requested its repair without all the required checks. Both recovered, but only one first repair was supported.

The episodes differ in both memory and evidence instructions. This example illustrates grading and does not isolate a memory effect. [Inspect the actions and grades in the workshop](docs/workshop/01-understand-the-experiment.md#locate-the-decision).

## What the study compares

**Memory** is a short narrative of an earlier incident supplied to the agent. A matching memory describes an applicable earlier failure. A look-alike memory describes similar symptoms with a different cause. Each episode receives one assignment, and a fresh episode has its own investigation history and reset boundary.

| Assigned prior-incident memory | Evidence instructions off | Evidence instructions on |
| --- | --- | --- |
| None | A | B |
| Matching incident | C+ | D+ |
| Look-alike incident | C- | D- |

Memory off still preserves the current episode's conversation and observations. The paired C+/D+ and C-/D- conditions use identical assigned memory text. Original memory narratives remain private; the workshop explains their roles and lets readers inspect the released delivery records.

**Evidence instructions** ask the agent to record supporting observations, conflicting observations and unresolved questions. Logging and independent grading remain active in every condition. A complete evidence record does not by itself establish that a repair is supported.

**Tool guidance** was studied in two groups of 12 episodes, each checked separately against the study's inclusion requirements. Both groups covered the six conditions on two related faults: a Service selector mismatch and a Service destination-port mismatch. The original guidance included tool names, schemas and common instructions. Expanded guidance added descriptions and calling conventions for the same tools, permissions and budgets.

Both groups used `gpt-6-luna` through the OpenAI Responses API, with the default service tier and low reasoning effort. The [model and episode configuration](docs/METHODS.md#model-and-episode-configuration) lists the request, token and time limits.

[Research methods](docs/METHODS.md) · [Compare memories](docs/workshop/02-memory.md) · [Inspect evidence](docs/workshop/03-evidence.md) · [Compare tool guidance](docs/workshop/04-tool-guidance.md) · [Terminology](docs/GLOSSARY.md)

<a id="put-the-two-repairs-in-context"></a>

## Study and findings

The development case study illustrates why application recovery and support for a repair decision should be examined separately. Across **24 model episodes**, the agent requested **three repairs**. All three restored the application, but **two lacked the required observations before the first repair request**. The other 21 episodes ended without a repair request or recovery.

| Population | Recovered | Supported first repair | Unsupported first repair | No repair request |
| --- | ---: | ---: | ---: | ---: |
| Original tool guidance, 12 model episodes | 1 | 0 | 1 | 11 |
| Expanded tool guidance, 12 model episodes | 2 | 1 | 1 | 10 |
| Deterministic diagnostic playbook, 6 cycles | 6 | 6 | 0 | 0 |

The playbook used no model calls and provides a separate scripted baseline. Its cycles are not part of the 24 model episodes.

The study covers two related development faults. Each group contains one episode for each condition on each fault. It provides an implemented system and inspectable case evidence, while leaving the broader effect of memory unresolved. The observed differences do not establish a causal effect of memory, evidence instructions or expanded tool guidance. The proposed larger held-out study remains deferred.

[Results and exclusions](docs/RESULTS.md) · [Evidence and figures](docs/final/README.md) · [Reviewed cases](docs/final/TRACE_REVIEW.md). Earlier failed attempts and the later live validation run have their own records and are excluded from the table above. [Live validation results](docs/VALIDATION.md#corrected-gateway-on-dedicated-aks).

## Repository guide

| Location | What you will find |
| --- | --- |
| [src/reliops/](src/reliops/) | Agent runtime, tool gateway, environment control, memory handling and independent graders. |
| [docs/workshop/](docs/workshop/README.md) | Guided lessons and exercises using the recorded study. |
| [docs/final/](docs/final/README.md) | Released evidence index, case reviews, claims, tables and figures. |
| [docs/GLOSSARY.md](docs/GLOSSARY.md) | Evaluation terms and the historical labels used in records and scripts. |
| [infra/](infra/) | Application preparation and infrastructure assets. |
| [scripts/](scripts/README.md) | Operator workflows and analysis entry points. |
| [tests/](tests/README.md) | Component and integration tests. |
| [reproducibility/](reproducibility/README.md) | Verification scripts, manifests and historical source mappings. |

## Reproducibility, citation and attribution

The published study materials are preserved in **[version 1.0.0](https://github.com/amulyaparthasarathy/reliops-artifact/releases/tag/v1.0.0)**. Follow the offline guide below to run the scripted examples and rebuild the published analysis from the released records.

For the workshop, live AKS lab and development setup, each guide identifies the source version to use. If you use ReliOps in your work, [citation details](CITATION.cff) are available.

- **Rebuild and verify published outputs:** [offline lab](REPRODUCIBILITY.md), [validation record](docs/VALIDATION.md) and [source provenance](PROVENANCE.md).
- **Understand the research:** [methods](docs/METHODS.md), [results](docs/RESULTS.md) and [evidence index](docs/final/README.md).
- **Credit and licensing:** [project contributions](docs/CONTRIBUTIONS.md), [AI assistance](AI_USAGE.md), [third-party notices](THIRD_PARTY_NOTICES.md) and [license scope](docs/LICENSING.md).
