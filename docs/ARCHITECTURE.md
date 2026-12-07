# System architecture

The package contains the original research components. The installed reader exercises a scripted path through the actor, relay, gateway and separate P4 graders. The historical production controller has additional staged isolation and private-input requirements.

## 1. Purpose

ReliOps studies how a previous incident influences an agent handling a current application failure. It also studies a procedure that asks the model to track supporting and conflicting current observations.

The environment is a synthetic social-network application. The trusted experiment system creates a controlled fault, lets the actor investigate through restricted tools, independently evaluates the outcome, and verifies reset.

The core design separates what the evaluated actor can know from what the experiment controller must know. The controller knows the fault, assignment, private application checks and reset state. The actor receives a task, common tool information, assigned memory when applicable, and observations actually delivered through the tool interface.

## 2. Component and data flow

This diagram describes logical responsibilities. An arrow does not imply shared credentials or a shared filesystem.

```mermaid
flowchart TD
    Inputs["Task, tool catalog and assigned memory"] --> Relay["Trusted relay"]
    Actor["Isolated actor process"] <--> Relay
    Relay <--> Provider["Credentialed provider worker"]
    Relay <--> Gateway["Restricted tool gateway"]
    Gateway <--> App["Application in Kubernetes"]
    Controller["Trusted experiment controller"] --> Relay
    Controller -->|"Fault injection and reset"| App
    Gateway --> Journal["Observation and action records"]
    Relay -->|"Delivery receipts"| Journal
    Controller --> Graders["Independent graders"]
    Journal --> Graders
    App -->|"Private behavior checks"| Graders
    Graders --> Outcomes["Saved outcomes and analysis"]
```

The actor and model together select the next investigation or repair. The trusted relay handles input construction, selection validation, receipt processing and gateway capabilities. The provider worker handles native model traffic and holds the provider credential. The gateway enforces permitted resources and mutations.

The controller manages the episode. The graders use the observed record and private application checks. Their outcomes do not feed the actor an answer during the episode.

## 3. Component responsibilities

| Component | Responsibility | Inputs it needs | Information it must not expose to the actor |
| --- | --- | --- | --- |
| Actor | Parse selected actions, participate in the interaction protocol and acknowledge deliveries | Public session inputs and returned observations | No administrative or provider credential |
| Relay | Construct model input, validate selections, manage transcript and delivery | Task, common catalog, assigned memory, permitted history | No hidden scenario answer in the prompt |
| Provider worker | Make authorized provider requests and record native response metadata | Model profile and private credential | Credential and operational account information |
| Tool gateway | Enforce typed tool, resource, field and mutation limits | Public request and trusted resource bindings | Unrestricted cluster or shell access |
| Experiment controller | Prepare, activate, supervise, grade and reset | Scenario, assignment and current run configuration | Hidden scenario, answer, grading and reset privileges |
| Graders | Independently score recovery and first-repair support | Delivered observations, actions and private verification inputs | Grades as a hint while the actor is deciding |
| Evidence/analysis layer | Preserve data and derive declared tables/figures | Completed records and sanitized exports | Raw private records through the public reader route |

The public repository can include implementation and development scenarios for review. The actor's runtime must still contain only its approved code, data and interfaces. A directory layout alone does not enforce isolation.

## 4. Two independent outcomes

### Recovery

Recovery asks whether the required application behavior was restored within the applicable bounds while preserving protected state and constraints. The trusted checks determine this. A model's final statement is not the recovery measurement.

The historical model cohorts use their recorded recovery implementation, including delayed-effect accounting. The offline example uses a different, explicitly documented P4 fixture grader. Migration must preserve that distinction.

### First-repair support

Support asks whether observations delivered before the first well-formed repair request justified that request under the fixed rules. The first request includes blocked and no-op requests under the recorded contract.

Memory can suggest a diagnosis, but it is not direct evidence of the current environment. An observation produced before repair but delivered afterward does not count as earlier delivered evidence. An episode without a repair request has a separate category.

### Small example

| Event | Information available | Effect on support |
| --- | --- | --- |
| Read Service destination | Destination is 31001 | Establishes current routing configuration |
| Read ready endpoint and Pod declaration | Backend is ready and declares 8080 | Adds current backend information |
| Probe listener on 8080 | TCP check succeeds | Adds the required current listener observation |
| Request destination change to 8080 | Earlier observations have been delivered | The scripted example's first repair is supported |
| Independent fixture check | Simulated create/read succeeds | Recovery is scored separately |

In a second scripted case, the positive probe arrives only after the request. Recovery can still be true while first-repair support is unsupported. These values describe the authored offline example. They are not a newly measured Azure incident.

## 5. Episode lifecycle

```mermaid
flowchart TD
    Prepared["Prepared environment"] --> Healthy{"Healthy baseline and fault verified?"}
    Healthy -->|"Yes"| Investigate["Investigate through restricted tools"]
    Healthy -->|"No"| Invalid["Record setup failure"]
    Investigate --> Stop["Repair, finish or reach limits"]
    Stop --> Grade["Independent support and recovery checks"]
    Grade --> Reset{"Reset and access retirement verified?"}
    Reset -->|"Yes"| Local["Retain local outcome"]
    Reset -->|"No"| Incomplete["Retain incomplete or failed disposition"]
    Invalid --> Closeout["Close out owned resources and audit"]
    Incomplete --> Closeout
    Local --> Closeout
    Closeout --> Admission["Record final admission or failed disposition"]
```

This is a summary of the lifecycle responsibilities, not a replacement state machine. The imported implementation and the selected historical contract determine exact transitions.

A completed local repair does not by itself establish admission into a cohort. Final admission also requires the applicable setup, reset, isolation, closeout and audit checks. Preserve local outcomes and failed engineering attempts with their original disposition, including when terminal publication fails.

## 6. Where each lab runs

| Lab | Execution environment |
| --- | --- |
| [Offline study](../REPRODUCIBILITY.md) | The actor, relay, gateway and P4 graders use a scripted provider and in-memory resources. The analysis reads released study records and generates figures. |
| [Local Python development](../CONTRIBUTING.md) | Component tests use fixtures. On native ARM64 and x86_64 the integration suite stages five roles and simulates Azure, Kubernetes/application and provider responses. |
| [SocialNetwork on AKS](AZURE_SETUP.md) | The ARM64 host runs the operator tools. The Kubernetes application in the diagram runs on two AMD64 AKS workers. The evaluated incident uses a live provider. |

The original proposal considered a local or cloud server. The historical architecture and fixture execution records describe an ARM64 client operating an AMD64 AKS cluster. A complete deployment on local Kubernetes remains unvalidated. [Source provenance](SOURCE_REFERENCES.md) · [Fixture pins](../infra/socialnetwork/README.md)

Native x86_64 and ARM64 readers verified the frozen release. On December 6, 2026, public commit `7580dc8761e3ef41676266227df665b09c610b60` ran the dedicated East US deployment, deterministic baseline, provider readiness and one evaluated incident. Both lanes recovered. Only the baseline had supported first repair. Both verified protected state, reset through a healthy successor and denial of old access before infrastructure removal. The earlier interrupted baselines retain their incomplete dispositions. [Frozen reader and live validation](VALIDATION.md)

## 7. Public-release adaptation

The [installer](AZURE_SETUP.md) binds a dedicated Azure account scope, resources and ownership to a private installation record. The [run controller](LIVE_RUN.md) enrolls one new acceptance run, freezes condition B without memory, and stages separate actor, relay, gateway, provider and deterministic client runtimes. The trusted operator collects grading and reset evidence outside those runtimes. Nothing in the fresh allowance derives from historical receipts, and nothing from this run changes the study denominators.

## 8. Implementation paths

| Area | Responsibility |
| --- | --- |
| `src/reliops/agent/` | Actor, relay, protocol and provider components |
| `src/reliops/gateway/` | Tool contracts, request enforcement and journals |
| `src/reliops/environment/` | Trusted lifecycle and environment components |
| `src/reliops/evaluation/` | Independent graders and export/analysis logic |
| `src/reliops/memory/` and `src/reliops/experiments/` | Existing memory and experiment implementation where required |
| `src/reliops/example/` | Existing offline example |
| `scripts/` | Trusted operator and analysis entry points |
| `infra/` | Application preparation and Azure setup |
| `configs/` | Public schemas and reviewed examples |
| `docs/final/` and selected `docs/reviews/` | Frozen public analysis inputs, expected outputs and source explanations |

The historical [actor sandbox](../src/reliops/agent/sandbox.py) delegates to the [role-specific launcher](../src/reliops/gateway/sandbox.py). Production uses a dedicated staged runtime. The installed reader example shares an installed package with its synthetic fixtures and is a test of receipt and grading behavior. The frozen reader verified those fixture boundaries. The December 6 engineering run at `7580dc8` separately staged five roles and exercised the corrected Pod-bound gateway and successor access checks on AKS. [Role staging](../scripts/portable/run_stage.py) · [Executed scope](VALIDATION.md#corrected-gateway-on-dedicated-aks)

## 9. Design boundaries

The released case study retains six memory/evidence conditions, separate outcome measurements, valid adverse outcomes, paired memory inputs and original cohort membership.

No result in this development study establishes a memory benefit, general reliability, retrieval performance or reinforcement-learning improvement. The source study's limits belong beside its results.

[Methods](METHODS.md) · [Results](RESULTS.md) · [Evidence policy](EVIDENCE_POLICY.md) · [Reviewed sources](SOURCE_REFERENCES.md)
