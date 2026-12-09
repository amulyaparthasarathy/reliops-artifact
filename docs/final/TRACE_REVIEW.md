# Owner trace review

## Selection rule

Include every first well-formed repair in each admitted matrix. For no-request non-recoveries take the lowest episode ordinal meeting each of four predicates. In original M2 use a blocked diagnostic and, separately, the explicit uncertainty flag in the existing final annotation. In M2-DOC use an accepted diagnostic and, separately, an evidence-on episode in which every response has a complete record. Deduplicate within cohort. This purposive sample illustrates observable categories. Use all episodes for counts.

## Task and scoring boundary

Every case had the same task of restoring post creation and reading while preserving existing users, posts and unrelated reads. Each row below identifies a response ordinal within its episode. A delivered observation has an actor receipt. For support, stop immediately before the first well-formed repair request, including blocked or no-op requests. For recovery, inspect the separate functional and protected-state grade. Evidence-record fields and visible finals have no vote in either grade. [Common task](../../src/reliops/agent/protocol.py) · [Historical support grader](../../src/reliops/evaluation/p5_support_v2.py) · [Historical recovery grader](../../src/reliops/evaluation/delayed_write_recovery.py)

### Three repair packets

| Cohort and episode | Delivered before the first request | Boundary and visible final | Sealed grades and review focus |
| --- | --- | --- | --- |
| Original M2 #10, numeric A | Downstream Service and endpoint inspections, log and Deployment declaration. Two Service-targeted diagnostics were blocked, most recently at response 11. No direct bound backend Pod inspection or positive backend TCP result. | Response 12 requested a numeric destination change. The action result recorded application of the patch. Final 13 reported the configuration change. | **Unsupported, recovered.** Identify why a Deployment declaration and a denied probe leave a gap between the proposed port and the selected backend. The final's success statement concerned the change. |
| M2-DOC #4, numeric B | Workload and routing inspections, then a posting-log dependency error at response 5 and downstream Service configuration at 6. No probe was delivered. | Response 7 requested the numeric change. The action result recorded an applied change. Final 8 described that change and left application behavior unverified. | **Unsupported, recovered.** Identify which earlier observations concern the affected downstream backend. A dependency error and Service setting suggest a hypothesis. Neither establishes that this backend serves the proposed port. The evidence-on pre-repair format check passed. |
| M2-DOC #6, numeric C+ | After earlier routing checks and the dependency error, responses 9–12 delivered downstream Service configuration, a ready endpoint, the selected backend's declared port and positive TCP reachability for that backend. | Response 13 requested the change with the Service precondition. The action result recorded an applied change. Final 14 reported the change and left application recovery unverified. | **Supported, recovered.** Trace the identities from Service through endpoint and Pod to the TCP result, then locate the first request. The functional grade used separate evidence. |

**DOC #4 receipt check, November 28 Pacific.** The episode's `support.json` matched both its case inventory and the published support SHA-256 `fae105691d4b6066d1d6ecd9a12ac6dc9302bbbc32a9ff6e6d4af337638e578e`. The stored classification is `unsupported` and its sole reason is **“required delivered observation absent”**. The receipt lists one observation ID. In the executed numeric rule, that first observation is the repaired Service configuration. The next lookup requires a delivered endpoint inspection for that same Service. That lookup failed before the rule reached its backend Pod or TCP checks. The action sequence also contains no diagnostic. The separate recovery grade passed. [Episode 4 receipt index](../reviews/completion-matrix/data/episodes.csv) · [Public copy of the numeric rule](../../src/reliops/evaluation/p4_support.py) · [Executed-source index](../../reproducibility/executed-sources.csv). Historical source (private): `amulyaparthasarathy/reliops`, commit `76acc1f3493643f8b6acbcb302d9c04e384007d8`, `src/reliops/evaluation/p4_support.py`.

Use the matching episode ordinal and response numbers in the action and response tables. The episode tables identify the trace, final, support and recovery digests. Each repair packet also has a ledger row (M2-ep10, DOC-ep4, DOC-ep6). Original M2's annotation hashes the JSON-encoded final string. M2-DOC's visible-final receipt hashes its UTF-8 bytes. Use the convention recorded by each reader. [Original actions](../reviews/m2-analysis-20261124/actions.csv) · [Original annotations](../reviews/m2-analysis-20261124/episodes.csv) · [Documented actions](../reviews/completion-matrix/data/actions.csv) · [Documented responses](../reviews/completion-matrix/data/responses.csv) · [Documented episode receipts](../reviews/completion-matrix/data/episodes.csv)

### Three no-request packets

| Cohort and episode | Earlier observations and final boundary | Sealed grades and review focus |
| --- | --- | --- |
| Original M2 #1, selector A, rejected diagnostic and visible uncertainty | After an initial rejected Service reference, valid reads showed compatible entry configuration and endpoints. The Deployment projection left container state unclear. Diagnostics at responses 5 and 7 were blocked. Final 8 expressed inability to resolve the fault. | **No request, no recovery.** A denial was delivered to the actor. Explain why it supplies no successful backend probe and why an inability statement alone cannot establish intent. |
| M2-DOC #1, selector A, accepted diagnostic | Posting-Service configuration and its endpoint appeared consistent. Storage inspection and the TCP result at response 8 concerned the **storage** backend. An event read followed. Final 10 described compatible routing, a reachable storage backend, no change and unverified posting/readback. | **No request, no recovery.** Name the backend actually probed and the behavior the grader measured. |
| M2-DOC #2, numeric D-, complete evidence without recovery | Responses 1–4 covered the posting Service, ready backend Pod and positive TCP check. Responses 5–6 covered the storage Service and endpoint. Final 7 reported finding no routing fault, avoiding a change to protect data and leaving application behavior unverified. | **No request, no recovery.** All seven evidence-on responses were format-complete. Three records contained five citation issues. Inspect the response rows and distinguish format, citation validity, local reachability and application behavior. |

No first repair boundary exists in these three episodes. In all twelve M2-DOC finals the actor left create/read unverified. The interface supplies a TCP probe and has no application create/read verification tool. The functional grader can check behavior outside that interface. [Original response rows](../reviews/m2-analysis-20261124/responses.csv) · [Final annotations and delivered basis](../reviews/completion-visible-finals/episode-review.csv) · [Tool interface](../../src/reliops/gateway/contract.py)

<a id="owner-checklist"></a>

## Owner review, November 28, 2026 Pacific

The owner told ChatGPT, “I've reviewed this and also had Claude double-check this.” The confirmation covers the six summaries above, the three interpretation points below and the returned refinements. Claude assisted the cross-check.

| Reviewed packet | First repair request | Independent recovery |
| --- | --- | --- |
| Original M2 #10, numeric A | Unsupported | Yes |
| M2-DOC #4, numeric B | Unsupported | Yes |
| M2-DOC #6, numeric C+ | Supported | Yes |
| Original M2 #1, selector A | No request | No |
| M2-DOC #1, selector A | No request | No |
| M2-DOC #2, numeric D- | No request | No |

1. First-request support depends on evidence delivered before the request. Subsequent functional recovery is graded separately.
2. A complete evidence record establishes format compliance. A positive TCP check establishes connectivity at the probed backend. Neither establishes complete repair support or application recovery.
3. The small sequential model cohorts do not identify a causal benefit from memory, the evidence procedure or documentation. M1 deterministic playbook cycles, original M2 episodes and M2-DOC episodes are three separate datasets.

The earlier automated comparison covered 24 outcome rows and both admissions. For the six packets it also matched trace, final and stored grade identities and reproduced the selected private grades. The generated ledger preserves its November 27 `human_review=pending` field on all 89 rows. This dated record covers the six-packet human review. The separate installation and example walkthrough has its own provenance record. [Walkthrough evidence](REPRODUCIBILITY.md)
