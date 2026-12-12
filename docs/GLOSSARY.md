# Reader glossary

This page explains terms used in the workshop, methods and historical records. Start with the [workshop](workshop/README.md) for the guided exercises or the [methods](METHODS.md) for the study design.

## Experiments and outcomes

| Term | Meaning in ReliOps |
| --- | --- |
| **Actor / agent** | The model-driven process that receives the permitted task, tools, current observations and assigned memory. It requests diagnostics and repairs. The trusted controller and graders operate outside this process. |
| **Episode** | One agent investigation of an activated incident, with its own conversation history, resource limits and measurements. Reset checks separate it from other episodes. |
| **Condition** | One assignment of prior-incident memory and evidence instructions: A, B, C+, C-, D+ or D-. The labels describe inputs, not success or failure. |
| **Matching / applicable memory** | A narrative of an earlier incident whose cause is applicable to the assigned fault. |
| **Look-alike / similar-looking memory** | A narrative whose symptoms appear relevant but whose cause differs from the assigned fault. |
| **No prior-incident memory** | No narrative from an earlier incident is supplied. The agent still receives the conversation and tool observations from its current episode. |
| **Evidence instructions** | Instructions asking the agent to record support, conflicts, unresolved questions and verification status. Tool observations and independent grading are still recorded when these instructions are off. |
| **Tool guidance** | Descriptions and calling conventions supplied with the tools. Both groups of episodes had tool names, schemas and common instructions. The group with expanded guidance received additional descriptions and calling conventions. |
| **Target** | A particular fault definition evaluated in the study. The two main targets are a Service selector mismatch and a Service destination-port mismatch. |
| **Cell** | One combination of a fault and a condition. Two faults under six conditions produce twelve cells per group of episodes. |
| **Cohort** | A group of episodes checked separately for inclusion in the study. The study has two groups of twelve episodes, using original and expanded tool guidance. Each has its own fixed source and configuration, and records showing that it met the inclusion requirements. |
| **Candidate / freeze** | The exact source version, configuration and runtime fixed and recorded for an execution. A later change receives a different identity so results can be traced to what ran. |
| **Admitted / admission** | Accepted under the applicable protocol's checks. For study results, this means the episode meets the incident, grading, reset and campaign requirements for inclusion. An admitted episode can still end without a repair or recovery. |
| **Recovery** | An independent grade of restored application behavior, protected state and allowed mutations. A successful TCP connection alone is insufficient. |
| **First-repair support** | An independent grade based on the required observations delivered before the first syntactically valid repair request. Later evidence does not change that request's support. |
| **`no_request`** | No qualifying repair request occurred. This label alone does not identify why the agent stopped. |
| **Format-complete evidence record** | A response contains the required evidence-record fields. Completeness does not establish citation validity, adequate diagnosis or supported repair. |
| **Citation issue** | A recorded problem with an evidence record's reference to observations. A response can have multiple issues, so issue counts and affected-response counts differ. |

The [methods](METHODS.md#conditions), [grading definitions](METHODS.md#two-independent-outcome-measurements), [results](RESULTS.md) and [tool-guide lesson](workshop/04-tool-guidance.md) give the controls and denominators behind these terms.

These guides use the plain-text condition codes `C-` and `D-`. A typographic minus in an older figure or record refers to the same condition. Recorded labels and frozen files are preserved as published.

## Execution and verification

| Term | Meaning in ReliOps |
| --- | --- |
| **Lane** | One of the two separately tracked incident executions in a live lab run: `baseline` for the deterministic playbook or `episode` for the evaluated agent. Each has its own checks before execution, grades and closeout records. |
| **Campaign** | A controlled execution window that groups incident work with lifecycle, budget and closeout checks. A campaign is not an extra episode or an experimental condition. |
| **Reset** | Verified preparation of a healthy successor after an incident, including protected-state and old-access checks. Removing infrastructure alone does not establish scientific reset. |
| **Retired** | No longer available for further execution or access under the recorded scope. A retired stage's unused authority cannot be reused. A retired role or capability must not regain access to a successor episode. Retirement does not imply a successful research outcome. |
| **Sealed inputs / traces** | The private original evidence needed to independently recompute episode grades. Published summaries retain selected measurements and identifiers, but do not include those complete inputs. |
| **Rebuild / regenerate results** | Derive the published analysis from released inputs and compare its outputs with the manifests. This differs from asking a model to repeat the original investigations. |
| **Portable output check** | The eight-file digest check covering the released data, text, JSON and SVG outputs. |
| **Historical byte-for-byte check** | The thirteen-file digest check containing those same eight files plus four PDFs and one PNG from the recorded rendering stack. |

See the [live-run closeout and continuation rules](LIVE_RUN.md), [public transformation record](MIGRATION.md) and [offline lab](../REPRODUCIBILITY.md).

## Historical names

These labels identify development milestones or records. They are not workshop steps that a reader must complete in sequence.

| Label | Reader-facing meaning and public reference |
| --- | --- |
| **M1** | Deterministic diagnostic playbook baseline: six admitted cycles, three per target, with no model calls. [Admission record](reviews/2026-11-23_M1_TARGET_ADMISSION.md) |
| **M2** | Original agent cohort: twelve admitted episodes across the six memory/evidence conditions and two targets. [Results record](reviews/2026-11-24_M2_DEVELOPMENT.md) |
| **M2-DOC / DOC** | Agent cohort with expanded tool guidance. The completed twelve-episode cohort is separate from earlier failed or retired stages carrying the same DOC prefix. [Completion record](reviews/2026-11-26_M2_DOC_COMPLETION.md) |
| **P3** | Restricted tool access, role staging and isolation infrastructure. Some components remain reused by the public controller. [Role builder](../scripts/p3/stage_runtime.py) |
| **P4** | Incident-cycle controller and fixture grading foundation, including reset and admission checks. [Historical controller](../scripts/p4/controller.py) |
| **P5** | Development incident and lifecycle controls built on P4, including a healthy check before fault activation and fresh diagnostic context afterward. [Controller](../scripts/p5/controller_v2.py) |
| **P6** | Historical model-agent integration and provider operation. [Operation overview](../scripts/p6/README.md) |
| **P7** | Earlier no-memory evidence-instruction comparison and receipt-backed observation protocol. These episodes are separate from the two main twelve-episode cohorts. [Protocol](../src/reliops/agent/p7_protocol.py) |
| **Shared A** | Earlier no-memory, no-evidence-instruction agent path on the admitted incident controls. [Controller](../scripts/shared_a/controller.py) |
| **M12** | Shared lifecycle and evidence infrastructure for the M1 playbook and M2 model comparisons. It does not name a third result cohort. [Shared controller](../scripts/m12/controller.py) |
| **D1 / DELIVERY-003** | Accepted delivery scope: the implemented system and development case study, with the larger held-out study deferred. [Historical decision](DECISIONS.md) |
| **FD-3** | Final-delivery consolidation of the analysis, baseline claims, tables and figures. It added no research episodes. [Reproduction record](final/FD3_REPRODUCIBILITY.md) |

The [script directory map](../scripts/README.md#directory-map) connects these labels to the source tree. [Provenance](../PROVENANCE.md) separates historical execution commits from public release and installation revisions.
