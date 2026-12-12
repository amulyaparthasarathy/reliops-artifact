# Read an evidence record and check what reached the agent

> **Goal:** Explain how seven complete evidence records can accompany no repair, and how another episode can recover with an unsupported repair.
>
> **Mode:** Inspect the published records for the group with expanded tool guidance. The commands read files and print results.
>
> **Before you start:** Complete the [memory comparison](02-memory.md). You need Bash and Python 3.7 or newer.
>
> **Revision:** Use the public `main` checkout created during workshop setup. These exercises read the published `v1.0.0` study records. Keep the commit printed during setup.
>
> **Where to run:** The root of your `reliops-workshop` checkout.
>
> **Next:** [Compare tool guidance](04-tool-guidance.md).

## Inspect the instruction

Compare **A/B**, **C+/D+** or **C-/D-** to hold the assigned memory fixed. Evidence on asks the agent to include one visible `<evidence>{JSON}</evidence>` record in **every** response, including tool calls and the final report. Evidence off leaves observations, logging and independent grading active. The evidence procedure allows an otherwise permitted repair even when the record is missing or malformed. [Instruction, schema and citation checks](../../src/reliops/agent/p7_protocol.py)

| Field in the requested JSON | What the agent is asked to report |
| --- | --- |
| `candidate_causes` | Array of short strings naming possible explanations. |
| `supporting_observation_ids`, `conflicting_observation_ids` | Separate arrays of canonical IDs from observations already delivered in this episode. Use empty arrays when none apply. |
| `open_questions` | Array of short strings naming missing checks or open questions. |
| `verification_status` | One of `unverified`, `testing`, `verified`, `failed`, `unknown`. This is the agent's assessment. |
| `current_support`, `unresolved_contradictions` | In the same response as a repair call, give `present`, `absent` or `uncertain` for support, plus an array of short strings describing unresolved contradictions. |

## Inspect the complete-record case

**Run.** From the workshop checkout root, print the responses in the order the agent made its decisions.

```bash
python3 docs/workshop/inspect_records.py episode 2
```

**Expected result.** Read episode 2, destination-port fault, D-, responses 1 through 7. The first line reports full history **7/7**, memory **7/7** and C/D byte equality **True**, confirming identical assigned memory text across the paired conditions. The output joins [response assessments](../reviews/completion-matrix/data/responses.csv) to [request delivery](../reviews/completion-matrix/data/delivery.csv) and [action outcomes](../reviews/completion-matrix/data/actions.csv). Find these five rows in the output.

| Response | Prior results in this input | Evidence status | Citation issues | Action and outcome |
| --- | ---: | --- | ---: | --- |
| 3 | 2 | complete | 1 | `inspect_workload read` |
| 4 | 3 | complete | 0 | `run_diagnostic read` |
| 5 | 4 | complete | 2 | `inspect_service read` |
| 6 | 5 | complete | 2 | `inspect_endpoints read` |
| 7 | 6 | complete | 0 | `finish` |

**Inspect these five measurements separately.**

1. **Format.** All seven responses have `evidence_status=complete`. They supplied the requested fields in the accepted format.
2. **Citations.** Three responses account for five recorded issues. At response 3 an ID appeared as both supporting and conflicting. At 5 and 6 the checks also found a citation absent from earlier delivered observations. Read `citation_issue_classes` for the classes. Passing a citation check does not establish that the cited data justifies a diagnosis.
3. **Delivered observations.** `prior_gateway_results_in_input` counts earlier results carried into this request. Response 4 chose a TCP diagnostic. Its result appeared in the input to response 5. The probe reached the posting backend. Responses 5 and 6 inspected the storage Service and its endpoints. These observations concern particular backends. The independent functional check exercises application create/read. [Published trace review](../final/TRACE_REVIEW.md#three-no-request-packets)
4. **First-repair support.** The final line reports `repair requests 0 | first repair no_request`. The agent finished, so there was no first repair to score.
5. **Recovery.** The same line reports `recovery False | termination completed`. The agent's final response ended the interaction while the application still failed the independent check.

## Find the first repair boundary

**Run.** Keep the destination-port fault and inspect B, which received evidence instructions and no prior-incident memory.

```bash
python3 docs/workshop/inspect_records.py episode 4
```

**Expected result.** Read the final three responses and the grades below them.

```text
6 | 5 | missing | not assessed | inspect_service read
7 | 6 | complete | 0 | set_service_target_port applied
8 | 7 | complete | 0 | finish
repair requests 1 | first repair unsupported | recovery True | termination completed
```

**Inspect.** At response 6 the tool still ran. Although the stored `citation_issue_count` is zero there, `citation_validation_applicable=False` because the record is missing. At 7 the record was complete, including the repair fields (`pre_repair_check_complete=True` in the response CSV). The support grader stops **immediately before the first well-formed repair request**, including a blocked or no-op first request under the contract. Here it found the downstream Service configuration. Its next required lookup, the endpoints for **that same Service**, failed. An earlier endpoint inspection for a different Service and an applied patch cannot fill that gap. Later observations and eventual recovery cannot change the first-request grade. [Repair packet and receipt check](../final/TRACE_REVIEW.md#three-repair-packets) · [Historical support dispatcher](../../src/reliops/evaluation/p5_support_v2.py) · [Port-number predicates](../../src/reliops/evaluation/p4_support.py)

**Check your understanding.** If you change only the response-7 evidence text, which of the two independent grades would change? Neither. First-repair support reads the earlier delivered tool observations and the request. Recovery uses the separate functional and protected-state checks.

**If the columns differ**, check that you opened `docs/reviews/completion-matrix/data/` in the workshop checkout. Records for the group with original tool guidance use different columns. Both commands only print to the terminal.

[Previous: Follow an assigned memory](02-memory.md) · [Next: Inspect tool guidance](04-tool-guidance.md)
