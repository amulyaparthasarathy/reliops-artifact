# Follow an assigned memory into a request

> **Goal:** Identify which requests carried a prior incident narrative and distinguish that memory from current-episode observations.
>
> **Mode:** Inspect the published records for the group with expanded tool guidance. The command reads files and prints results.
>
> **Before you start:** Complete [lesson 1](01-understand-the-experiment.md). You need Bash and Python 3.7 or newer.
>
> **Revision:** Use the public `main` checkout created during workshop setup. These exercises read the published `v1.0.0` study records. Keep the commit printed during setup.
>
> **Where to run:** The root of your `reliops-workshop` checkout.
>
> **Next:** [Read the evidence records](03-evidence.md).

## Predict what the agent receives

Imagine two earlier incidents in which people could not post. In one, changing a Service's destination port restored traffic to a listening backend. In the other, the port was correct but the Service selector picked the wrong set of Pods. For today's destination-port fault, the first repair is relevant. The second is a truthful **look-alike** with a different cause. These are **illustrations**. The original memory narratives and complete episode traces are private.

For each fault, A and B receive no prior-incident narrative. C+ and D+ receive the same matching narrative, while C- and D- receive the same look-alike narrative. Every request also includes the current episode's conversation and observations. Turning prior-incident memory off therefore preserves the agent's earlier tool calls and observations from this episode. Each episode starts with its own history and reset boundary. The agent sees neither the condition labels nor the graders' answers. A remembered repair can suggest a check. Only current observations can establish the current backend and port, and the gateway controls permission to act. [Assignment reader](../../src/reliops/memory/verified.py) · [Request builder](../../src/reliops/agent/m2_protocol.py)

## Compare one target in all six conditions

**Run.** From the workshop checkout root, run this read-only command. It writes the comparison to your terminal in **condition order**. The episode numbers retain their historical identities.

```bash
python3 docs/workshop/inspect_records.py numeric
```

**Expected result.** Match the printed rows to this table.

| Condition | Episode | Memory | Complete | Issues | Repairs | First repair | Recovery | Termination |
| --- | ---: | ---: | --- | --- | ---: | --- | --- | --- |
| A | 10 | 0/6 | not requested | not assessed | 0 | no_request | False | completed |
| B | 4 | 0/8 | 7/8 | 0 | 1 | unsupported | True | completed |
| C+ | 6 | 14/14 | not requested | not assessed | 1 | supported | True | completed |
| C- | 8 | 5/5 | not requested | not assessed | 0 | no_request | False | completed |
| D+ | 12 | 5/5 | 4/5 | 0 | 0 | no_request | False | completed |
| D- | 2 | 7/7 | 7/7 | 5 | 0 | no_request | False | completed |

**Inspect.** Each row describes one episode.

- **Memory** shows how many model requests included the assigned narrative. For example, 14/14 in C+ means that the same narrative was included in all fourteen requests.
- **Complete** counts format-complete evidence records out of all evidence-on responses. **Issues** totals recorded citation problems on assessable responses. Missing records have no citation assessment.
- **Repairs** counts repair requests. **First repair** gives the independent support grade, or `no_request` if there was no well-formed repair request. **Recovery** reports the independent application and protected-state result. **Termination** tells how the agent's interaction ended. A completed interaction can leave users unable to post.

To compare memory assignments, read **A, C+, C-**. All three have evidence instructions off. C+ received matching memory in every request and made a supported repair. C- received look-alike memory in every request and made no repair. The delivery records establish what input was available, but cannot show how the model used it. Each row represents only one episode.

**Check your understanding.** How many different prior narratives did C- receive across five requests? It received the same narrative five times. Conversation history grew as the episode progressed.

<details>
<summary>Trace the columns back to the export</summary>

Use the expanded tool guidance export for every join on this page. The helper selects `target=numeric` in [episodes.csv](../reviews/completion-matrix/data/episodes.csv), which supplies `episode`, `condition`, `repair_requests`, `support`, `recovery` and `termination`. It counts `assigned_memory_present` in [delivery.csv](../reviews/completion-matrix/data/delivery.csv) and checks the total against `requests_with_verified_memory` in [treatment.csv](../reviews/completion-matrix/data/treatment.csv). That table also records `evidence_on`, `verified_full_history_requests` and `c_d_bytes_equal`.

Within each episode, `delivery.native_request` matches `responses.response` and their `input_sha256` values agree. [responses.csv](../reviews/completion-matrix/data/responses.csv) supplies `evidence_status`, `citation_validation_applicable` and `citation_issue_count`. The next lesson uses the same episode and response numbers to find the tool outcome in [actions.csv](../reviews/completion-matrix/data/actions.csv). Episode numbers start again in the group with original tool guidance, and response numbers start again in each episode. [Inspection helper](inspect_records.py)

</details>

**If Python cannot open the script**, return to the workshop checkout you cloned from main. The frozen tag contains the CSVs and predates the helper. No files or services need cleanup.

[Previous: Understand the experiment](01-understand-the-experiment.md) · [Next: Read an evidence record](03-evidence.md)
