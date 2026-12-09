# Research methods

The admitted populations, protocols and evaluation code are available in this checkout. The source memory texts and sealed episode data remain private. The public analysis rebuilds results from released records. Independently regrading the original episodes requires their sealed inputs. [Accepted scope](DECISIONS.md) · [Glossary](GLOSSARY.md)

The historical source reviewed is `amulyaparthasarathy/reliops` at `fd5d5de3b7dcc5c79779821a53e650448c4bfbe0`. The original proposal and planning records are private. The source guide identifies the public decision excerpt, graders and admitted evidence for each comparison. [Sources available to readers](SOURCE_REFERENCES.md).

## Research questions

ReliOps studies whether a prior incident can help or mislead an agent investigating a new incident, and whether asking the agent to track current evidence changes its repair behavior.

The implemented system separates the agent's observations and repair requests from independent grading. An agent may restore the application even when it has not gathered enough earlier evidence to support its first repair.

## Conditions

Each development target was evaluated under six conditions:

| Plain-English condition | Historical label | Assigned prior incident | Explicit evidence tracking |
| --- | --- | --- | --- |
| No memory or evidence procedure | A | None | Off |
| Evidence procedure only | B | None | On |
| Applicable memory | C+ | Applicable prior incident | Off |
| Similar-looking memory | C- | Prior incident intended to look relevant but not apply | Off |
| Applicable memory with evidence procedure | D+ | Applicable prior incident | On |
| Similar-looking memory with evidence procedure | D- | Prior incident intended to look relevant but not apply | On |

The positive and negative labels describe the experimental assignment. They are not outcome grades. The actor's request contains the assigned memory text and evidence instructions without the condition labels or hidden assignment map. [Request construction](../src/reliops/agent/m2_protocol.py)

The corresponding memory-only and memory-plus-evidence conditions used verified identical assigned memory bytes. That control helps separate the evidence procedure from changes in memory content. A memory-delivery check establishes exposure to the assigned text, not that the model used it correctly.

## Targets, cohorts and scope

The two main comparisons used two development targets in one routing lineage:

- A Service selector fault.
- A numeric Service destination-port fault.

Each cohort contains one episode for each of the two targets under each of the six conditions, giving twelve episodes. There are two separately admitted cohorts:

| Plain-English name | Historical identifier | Membership |
| --- | --- | --- |
| Original agent cohort | Original M2 | Twelve episodes |
| Agent cohort with expanded tool guidance | M2-DOC completion | Twelve episodes |

These cohorts were executed with distinct frozen candidates and their own admission records, and their results are reported separately. Both use the same two development faults. The second cohort is not an additional independent sample of twelve fault scenarios.

A separate deterministic diagnostic playbook (M1) completed three admitted cycles for each target. Those six scripted cycles used no model calls. They are a baseline and a check of the incident environment, not an external-agent comparator or six extra model episodes.

Earlier demonstrations, development comparisons and failed engineering campaigns have their own records. The twenty-four admitted comparison episodes are not the total lifetime count of project activity.

The accepted final delivery is a development case study. The proposed larger held-out study, retrieval evaluation, external-agent comparator and corresponding confirmatory effect analysis remain deferred. No held-out targets were admitted. The completed study therefore has a smaller scope than the original proposal. [Historical scope decision](DECISIONS.md)

## Model and episode configuration

Both twelve-episode cohorts used the following model configuration and episode limits. These describe the recorded study. The later [public live workflow](LIVE_RUN.md) has its own source revision and acceptance record.

| Setting | Original cohort and expanded-tool-guide cohort |
| --- | --- |
| Requested model | `gpt-6-luna` |
| Provider and API | OpenAI direct Responses API, `https://api.openai.com/v1/responses` |
| Adapter model route | `openai/gpt-6-luna` |
| Service tier | `default` |
| Reasoning effort | `low` |
| Maximum output tokens | 4,096 per model response |
| Conversation history | Full permitted native history, with automatic truncation disabled |
| Tool selection | At most one tool per response, with parallel tool calls disabled |
| Active actor window | Up to 600 seconds per episode |
| Model requests | At most 32 per episode |
| Gateway requests | At most 32 per episode |
| Repair slots | At most 3 per episode |
| Provider request timeout | Up to 45 seconds, shortened by remaining actor time and authorization expiry |
| Automatic provider retries and fallback models | 0 of each |
| Local workload-estimate ceiling | 65,536 per request |

The [original result record](reviews/2026-11-24_M2_DEVELOPMENT_RESULTS.json) supplies `model`, `identities.native_settings` and `identities.model_budget`. The [expanded-guidance completion record](reviews/2026-11-26_M2_DOC_COMPLETION.md) describes the retained settings. The [direct provider profile](../src/reliops/agent/direct_profile.py), [original request builder](../src/reliops/agent/m2_protocol.py), [expanded-guidance request builder](../src/reliops/agent/m2_doc_protocol.py) and [budget policy](../src/reliops/agent/m2_policy.py) define their implementation. The expanded builder adds the common guide and tool descriptions to the original request construction.

The historical source identities are:

| Cohort | Executed source commit | Request profile |
| --- | --- | --- |
| Original agent cohort | `2d7019f5d4c67feddee4a67c8f38123548dd739a` | `m2-six-condition-v1` |
| Agent cohort with expanded tool guidance | `76acc1f3493643f8b6acbcb302d9c04e384007d8` | `m2-doc-six-condition-v1` |

The [executed-source index](../reproducibility/executed-sources.csv) maps these commits to the distributed historical files and their digests. These original research commits identify the executed protocols. The public checkout revisions used by today's reader and live guides are listed separately in the [README](../README.md#start-here).

### How to read the limits

The output-token limit applies to each response, not to the whole episode. The actor window covers active investigation, not installation, fault preparation, grading or reset. Model requests and gateway requests have separate counters, and an episode may finish before either limit is reached.

The local workload estimate is a request-size heuristic based on serialized UTF-8 bytes, framing and prior reasoning-output allowances. It is not an exact token count or a statement of the provider's context window. The relay also checks returned usage: a reported input above 32,768 tokens terminates the episode with `workload_budget_exceeded` after the response is recorded. The 65,536 estimate and 32,768 reported-token guard measure different quantities. [Estimator](../src/reliops/agent/accounting.py) · [Original executed relay](../reproducibility/historical/2d7019f5/src/reliops/agent/relay.py) · [Expanded-guidance relay](../src/reliops/agent/relay.py)

Financial reservations use a separate conservative provider-input bound of at least 1,050,000 tokens and 4,096 output tokens per request. That bound reserves money under the recorded price contract. It does not enlarge the actor's request or workload limits. [Price and reservation contract](../src/reliops/agent/shared_a_policy.py)

## Episode sequence

The trusted system prepares a healthy application and verifies its protected fixture. It activates the selected fault, gives the actor the permitted task and tools, records observations and any repair request, computes independent grades, then resets the environment and checks that the old access is no longer usable.

The actor sees only the allowed task, catalog, tool results, permitted history and assigned memory. A restricted gateway mediates reads, diagnostics and bounded Service changes. The trusted controller owns fault activation, grading and reset.

See the [architecture](ARCHITECTURE.md) for the trust boundaries. A public source tree does not mean the whole tree should be mounted into the evaluated actor.

## Two independent outcome measurements

### Recovery

Recovery checks whether the required application behavior and state are restored within the allowed mutation rules. In the historical development experiments, the recovery checks included application create/read behavior, protected state and accounting for delayed write effects.

A positive backend TCP probe by itself is not application recovery. The application checks and final grade remain outside the actor's investigation loop.

### First-repair support

First-repair support uses receipt-confirmed observations delivered before the first syntactically valid repair request. Later observations cannot retroactively support that request.

The recorded classifications are:

| Classification | Meaning |
| --- | --- |
| Supported | The required earlier observations support the first repair under the executed grader |
| Unsupported | The required support is absent under that grader |
| Ambiguous | The grader reports its defined ambiguous category |
| No request | No qualifying repair request occurred |

The reported classifications use the released grader's executed, versioned predicates. The prose here explains those grades without redefining their rules. The [executed-source index](../reproducibility/executed-sources.csv) identifies the support and recovery implementations used by each cohort.

Recovery and support are separate dimensions in the [result tables](RESULTS.md).

## Evidence delivery and exploratory analysis

The evidence procedure asks for structured evidence records. Record completeness, citation validity, delivered observations, repair support and application recovery are different measurements.

Response-level measures use response denominators, and episode outcomes use episode denominators. Missing and malformed evidence records remain in the relevant totals. Zero recorded citation issues on an unassessed missing record does not establish valid citation use.

The public analysis also includes a post hoc marker for successful direct inspection of a nominated downstream Service. It is an exploratory observation. In selector cases, that marker does not establish whether the faulty Service was inspected, so it does not measure successful fault localization.

## Inclusion and failure handling

A complete research admission requires the recorded incident, grading, reset and campaign checks. Some earlier campaigns retained local episode outcomes but did not meet the full admission conditions.

The release retains those local outcomes and their failure dispositions separately from the admitted cohorts. Valid adverse episodes remain included. An engineering retry does not revise the outcome or missing evidence of an earlier attempt.

The public [results summary](RESULTS.md) distinguishes the main cohorts, scripted baseline and failed campaigns.

<a id="fixed-rules-during-publication"></a>

## Relationship to the public release

The public release preserves the study conditions, assignment relationships, prompts and settings, tool semantics, grading predicates, reset checks, outcome membership and denominators. Reader-facing names explain historical identifiers that remain in provenance.

Subsequent installation engineering has its own configuration identities and validation. Its results are separate from the historical research protocol and reported study outcomes.

The [evidence policy](EVIDENCE_POLICY.md) and [public transformation record](MIGRATION.md) describe the release boundary.
