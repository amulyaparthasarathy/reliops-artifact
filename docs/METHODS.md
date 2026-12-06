# Research methods

The admitted populations, protocols and evaluation code are available in this checkout. The source memory texts and sealed episode data remain private. [Accepted scope](DECISIONS.md)

The historical source reviewed is `amulyaparthasarathy/reliops` at `fd5d5de3b7dcc5c79779821a53e650448c4bfbe0`. The [source references](SOURCE_REFERENCES.md) identify the original proposal, decisions and evidence records. Codex must reconcile this summary with the migrated release and make the necessary sources publicly inspectable.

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

The positive and negative labels describe the experimental assignment. They are not outcome grades. The evaluated actor must not receive those labels or the hidden assignment map.

The corresponding memory-only and memory-plus-evidence conditions used verified identical assigned memory bytes. That control helps separate the evidence procedure from changes in memory content. A memory-delivery check establishes exposure to the assigned text, not that the model used it correctly.

## Targets, cohorts and scope

The two main comparisons used two development targets in one routing lineage:

- A Service selector fault.
- A numeric Service destination-port fault.

Each cohort contains one episode for each of the two targets under each of the six conditions, giving twelve episodes. There are two separately admitted cohorts:

| Plain-English name | Historical identifier | Membership |
| --- | --- | --- |
| Original development comparison | Original M2 | Twelve episodes |
| Development comparison with expanded common tool guidance | M2-DOC completion | Twelve episodes |

Keep these cohorts separate. They were executed with distinct frozen candidates and their own admission records. The second cohort is not an additional independent sample of twelve fault scenarios.

A separate deterministic diagnostic playbook completed three admitted cycles for each target. Those six scripted cycles used no model calls. They are a baseline and a check of the incident environment, not an external-agent comparator or six extra model episodes.

Earlier demonstrations, development comparisons and failed engineering campaigns have their own records. The twenty-four admitted comparison episodes are not the total lifetime count of project activity.

The owner accepted a development case study as the final delivery scope. The proposed larger held-out study, retrieval evaluation, external-agent comparator and corresponding confirmatory effect analysis remain deferred. No held-out targets were admitted. Preserve that reduction in scope explicitly.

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

The released grader and its versioned definitions must remain the authority for exact predicates. Do not replace those predicates with a prose approximation or score a new rule against the old outcomes.

Recovery and support are separate. Preserve both dimensions in every result table.

## Evidence delivery and exploratory analysis

The evidence procedure asks for structured evidence records. Record completeness, citation validity, delivered observations, repair support and application recovery are different measurements.

Use response denominators for response-level measures and episode denominators for episode outcomes. Missing and malformed evidence records remain in the relevant totals. Zero recorded citation issues on an unassessed missing record does not establish valid citation use.

The public analysis also includes a post hoc marker for successful direct inspection of a nominated downstream Service. It is an exploratory observation. In selector cases, that marker does not establish whether the faulty Service was inspected. It must not be described as successful fault localization.

## Inclusion and failure handling

A complete research admission requires the recorded incident, grading, reset and campaign checks. Some earlier campaigns retained local episode outcomes but did not meet the full admission conditions.

Keep those outcomes and their failure dispositions visible. Do not combine local outcomes from failed candidates into a complete admitted cohort, omit adverse valid episodes, or infer a favorable result from an engineering retry.

The public [results summary](RESULTS.md) distinguishes the main cohorts, scripted baseline and failed campaigns.

## Fixed rules during publication

Migration should preserve conditions, assignment relationships, prompts/settings, tool semantics, grading predicates, reset checks, outcome membership and denominators. Public-facing names may become clearer while historical identifiers remain in provenance.

A change required for a portable new installation should receive a new configuration identity and its own validation. It must not silently change the historical research protocol or alter reported outcomes.

See the [evidence policy](EVIDENCE_POLICY.md) and [migration plan](MIGRATION.md).
