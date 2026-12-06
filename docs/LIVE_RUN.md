# Plan for a new live experiment

The archived controllers depend on original private plans, stage identities and completed accounting records. Fresh live initialization remains a separate design and validation task.

A fresh live experiment generates new observations. It does not replay the exact behavior of the historical model calls, authenticate private historical evidence, or replace the published results.

For the offline example and published-data analysis, use the [reproduction guide](REPRODUCTION_GUIDE.md). For infrastructure, use [Azure setup](AZURE_SETUP.md).

## Preserve the research question and scoring

The study separates two results:

| Result | Question |
| --- | --- |
| Recovery | Did the application and required protected state satisfy the recovery checks? |
| First-repair support | Did the observations delivered before the first repair satisfy the predefined evidence requirements? |

A repair can restore the application while lacking the required prior evidence. Later observations cannot retroactively support that first repair.

The six research conditions vary prior-incident memory and the requirement to track evidence. A new reproduction should select the intended historical configuration explicitly and preserve its prompts, tools, model settings, limits, memory bytes and assignment rules. Any change belongs in a new versioned configuration.

The original development cohort and the later cohort with expanded common tool documentation must remain separate. A new run is a third dataset with its own identity. Do not append it to either historical denominator.

## Runtime roles

| Role | Inputs and permissions | Inputs that must remain outside the role |
| --- | --- | --- |
| Trusted operator/controller | Installation manifest, scenario, fixture tools, lifecycle and accounting records | No need to expose these to the actor |
| Restricted gateway | Scoped Kubernetes access, allowed tool definitions, episode binding and audit output | Administrative setup/reset authority |
| Provider worker | Selected provider configuration and its private API credential | Cluster administrator credentials and graders |
| Evaluated actor | Public task, allowed tools, current observations, and condition-specific inputs | Full repository, hidden scenario/assignment, repair answer, graders, admin credentials and private historical records |
| Independent graders | Declared evidence, event ordering, application checks and scoring configuration | No authority to alter the evaluated trajectory |

These boundaries must be enforced by the staged runtime and actual access checks. Publishing the repository for reviewers does not make every file a valid actor input.

## Why a new-run initialization path is required

The historical operational guides contain original absolute paths, persistent task ledgers, consumed authorizations, candidate bindings and private predecessor evidence. The latest historical completion path also checks earlier plans, failures and retirement records.

A new operator must not fabricate those records or disable checks to start a run.

The public implementation should instead create a distinct initial record for a new experiment. It should bind the new operator's selected installation, source release, scientific configuration, allowed actions, budget and output locations. Its accounting starts with this new task, while the historical records remain immutable and separately identified.

The format and implementation of this new initialization path are still to be designed and validated. The installation example is a design document.

## End-to-end sequence

### 1. Select and freeze the run configuration

Choose the intended development scenario and research condition before observing results. Record the code release, application pins, model/provider selection, prompt and tool versions, memory assignment, time/request limits and scoring rules.

State whether the goal is deterministic environment validation, one live agent demonstration, or a full declared comparison. Do not change that label after seeing the outcome.

### 2. Create new private outputs and accounting

Use a new experiment identifier and fresh private output locations. Create the new installation and run bindings through the future validated initializer.

Keep source, configuration and input hashes. Record requests, costs or commitments, unresolved effects, failures and final disposition. A restarted process must not reset consumed allowance or forget an in-flight operation.

### 3. Qualify the actual runtime

Build and stage the exact implementation that will run. Check dependencies, role contents, runtime isolation, generated commands and failure paths.

Offline checks should use synthetic credentials and injected transports where appropriate. They cannot certify current provider compatibility, cluster permissions or a live reset.

### 4. Verify current installation and provider readiness

Verify ownership, access, platform readiness and the declared cost/session limits before starting the incident. If provider readiness requires paid calls, record them separately from evaluated incident calls.

A key or cloud connection must be confined to its intended trusted role. Do not put credentials into prompts, public configuration or committed journals.

### 5. Establish a healthy fixture

Install or verify the declared application configuration. Initialize the required synthetic records and save the baseline off-cluster.

Verify healthy behavior and protected state. Assign fresh scoped access and episode identities. Old tokens or previous episode bindings must not grant access to the new episode.

### 6. Activate one declared fault

The trusted controller activates the selected fault and records the resulting state. The actor receives only the declared task and condition-specific inputs.

The actor must not see the injected-fault definition or correct repair. Hidden treatment metadata must not leak through filenames, namespace names, prompts, logs or tool outputs.

### 7. Run the actor through restricted tools

The actor investigates using the allowed observations and bounded repairs. The gateway validates requests and records both accepted and denied attempts.

Track what was actually delivered to the actor and when. An observation present only in a controller log does not count as evidence seen before a repair.

Preserve an adverse valid outcome. Poor performance is not a reason to repeat the attempt or replace its data.

### 8. Grade independently

Compute recovery and first-repair support from the declared inputs. Retain exact reasons, including a missing required observation or no repair request.

Distinguish an agent failure from an invalid experiment caused by missing evidence, broken isolation, failed reset or incomplete lifecycle accounting. Preserve both kinds of record with their actual status.

### 9. Verify reset and closeout

Save evidence before resetting disposable state. Verify the successor fixture, protected-state requirements and denial of old access.

Complete the declared lifecycle checks, revoke temporary access, stop the session and record terminal resource state. A late successful observation must not be substituted for a missing earlier required proof.

### 10. Publish a sanitized new result

Produce a separately versioned export with stable identifiers, a data dictionary, inclusion rules, limitations and reproduction commands.

Sanitization must preserve score-relevant values and ordering for any public rescoring claim. If a necessary private input cannot be released, state the narrower claim: readers can regenerate published summaries, but cannot independently authenticate or fully regrade those raw historical events.

## Minimum acceptance before advertising this route

| Requirement | Evidence needed |
| --- | --- |
| Portable initialization | New installation and run start without original private paths or predecessor receipts |
| Scientific configuration | Frozen versioned inputs and unchanged scoring semantics |
| Runtime separation | Actual staged-content checks and access-denial tests |
| Environment validity | Healthy fixture and deterministic fault/repair/reset checks |
| Live agent path | A separately authorized and recorded new provider-backed episode |
| Failure handling | Preserved failures, bounded operations and clear terminal states |
| Reader documentation | Commands exercised from the public checkout on a named supported platform |

Until these checks run, the public repository should label this route as planned or implemented but unverified, as appropriate.

## Sources

The source [agent execution guide](https://github.com/amulyaparthasarathy/reliops/blob/fd5d5de3b7dcc5c79779821a53e650448c4bfbe0/scripts/p6/README.md) explains the historical path and private rescoring boundary. The [restricted gateway guide](https://github.com/amulyaparthasarathy/reliops/blob/fd5d5de3b7dcc5c79779821a53e650448c4bfbe0/docs/P3_GATEWAY.md) documents role isolation and bounded tools. The [November 26 completion record](https://github.com/amulyaparthasarathy/reliops/blob/fd5d5de3b7dcc5c79779821a53e650448c4bfbe0/docs/reviews/2026-11-26_M2_DOC_COMPLETION.md) records the later cohort and its historical predecessor dependencies. The [migration plan](MIGRATION.md) must supply self-contained public material for the paths the release advertises.
