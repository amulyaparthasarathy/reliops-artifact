# What did the agent know at its first repair?

> **Goal:** Locate the first repair in two recorded episodes and explain why both recovered but received different support grades.
>
> **Mode:** Historical inspection of released records. The command reads files and prints results.
>
> **Before you start:** Complete the [workshop setup](README.md#start-the-historical-lessons). You need Bash and Python 3.7 or newer.
>
> **Revision:** Use the public `main` checkout created during workshop setup. These exercises read the published `v1.0.0` study records. Keep the commit printed during setup.
>
> **Where to run:** The root of your `reliops-workshop` checkout.
>
> **Next:** [Compare assigned memories](02-memory.md).

A user cannot create a post and read it back. A past incident can suggest a repair. Current observations can support or contradict that suggestion. The [glossary](../GLOSSARY.md) explains the research terms and historical labels used in the released records.

## Read the six conditions

| Assigned memory | Evidence instruction off | Evidence instruction on |
| --- | --- | --- |
| None | A | B |
| Matching | C+ | D+ |
| Look-alike | C- | D- |

An assigned memory is a narrative of a prior incident. A matching narrative describes a repair relevant to the current fault. A look-alike has similar symptoms with a different cause. The + and - labels describe the assigned memory. The trusted controller keeps the condition labels and grader answers outside the agent's inputs. For the same fault, C+ and D+ received the same matching narrative, while C- and D- received the same look-alike narrative.

The study contains two groups of twelve episodes: one with the original tool guidance and one with expanded guidance. Each group ran the six conditions once on a destination-port fault and once on a Service selector fault, and was checked separately against the study's inclusion requirements. A separate scripted baseline completed six cycles with no model calls. Earlier failed development attempts are documented separately and excluded from these results. The study covers two related Kubernetes routing faults. The planned evaluation on twenty held-out incidents, retrieval study and external-agent comparison were not completed. [Study methods](../METHODS.md) · [Population and exclusions](../RESULTS.md#failed-and-excluded-campaigns)

To compare memory assignments, read down the **Evidence instruction off** column (A, C+, C-). To compare evidence instructions, read across one row. Each comparison uses separate episodes with a reset between them. The order on this page is a teaching choice. With one episode for each fault and condition in each group, these comparisons cannot establish a causal effect of memory, evidence instructions or tool guidance.

## Locate the decision

**Run.** The group with expanded guidance contains two recovered episodes. Stay in the main workshop clone. Print the last four action rows through each first repair and the stored episode grades. Response numbers are local to each episode. Earlier actions are omitted from this display.

```bash
python3 - <<'PY'
import csv
from pathlib import Path

data = Path("docs/reviews/completion-matrix/data")
with (data / "episodes.csv").open(newline="") as source:
    episodes = list(csv.DictReader(source))
with (data / "actions.csv").open(newline="") as source:
    actions = list(csv.DictReader(source))

for episode in episodes:
    if int(episode["repair_requests"]) == 0:
        continue
    sequence = [r for r in actions if r["episode"] == episode["episode"]]
    first = next(i for i, r in enumerate(sequence) if r["is_repair"] == "True")
    print(f"Episode {episode['episode']} ({episode['condition']})")
    for row in sequence[max(0, first - 3):first + 1]:
        marker = " <-- first repair request" if row["is_repair"] == "True" else ""
        print(f"  {row['response']:>2}  {row['tool']}  {row['outcome']}{marker}")
    print(f"  {episode['support']}, recovered={episode['recovery']}")
PY
```

**Expected result.**

```text
Episode 4 (B)
   4  inspect_endpoints  read
   5  read_logs  read
   6  inspect_service  read
   7  set_service_target_port  applied <-- first repair request
  unsupported, recovered=True
Episode 6 (C+)
  10  inspect_endpoints  read
  11  inspect_workload  read
  12  run_diagnostic  read
  13  set_service_target_port  applied <-- first repair request
  supported, recovered=True
```

**Inspect.** In episode 4 the agent inspected endpoints, but they belonged to a different Service. At response 6 it read the affected downstream Service. Its first missing check was a delivered endpoint inspection for **that same Service**. In episode 6 the prior Service read (response 9), ready endpoint, selected Pod declaration and successful TCP probe all concerned the proposed route. The independent application check found that posting and reading worked in both episodes. B versus C+ changes both the memory and evidence instructions. Use this comparison to learn the grading boundary. [Reviewed repair packets and grader evidence](../final/TRACE_REVIEW.md#three-repair-packets)

## Optional Ubuntu lab for receipt timing

If you are following the Git and Python historical path, read the receipt table below and [continue to memory](02-memory.md).

To generate those receipts yourself with **scripted responses** on supported Ubuntu, keep this workshop terminal open. In a second Bash terminal, follow the [offline lab](../../REPRODUCIBILITY.md) from its prerequisites and frozen-release checkout through **Inspect the first repair**. If you already completed the lab, use its existing terminal and results. The installed command writes one `result.json` per case under `$READER_WORK/example/`. Each step pairs the tool request with its delivered result. The numbers below are **receipt sequence numbers** from those files.

| Scripted case | Ordered receipts at the decision | First repair | Independent fixture recovery |
| --- | --- | --- | --- |
| `probe-before-repair` | 18 Pod declaration → 24 positive TCP probe → 32 first repair result | supported | True |
| `probe-after-repair` | 18 Pod declaration → 26 first repair result → 32 positive TCP probe | unsupported | True |
| `finish-without-repair` | 24 positive TCP probe → agent finishes without a repair | no_request | False |

**Check your understanding.** If a probe confirms the proposed port just after the repair, which grade can it change retroactively? Neither. The support grader stops before the first well-formed repair request, including applicable blocked or no-op requests. Recovery comes from independent application and state checks. A completed interaction can end without a repair, even when a diagnostic succeeds. [Offline example source](../../src/reliops/example/cli.py)

**If a file is missing**, check that your historical-inspection terminal is at the repository root. The installed example has a different working directory and creates its output in a fresh location. Its lab also explains namespace errors. Continue that lab through the digest checks and cleanup if you want to reproduce the figures. Return to the workshop terminal for memory.

[Previous: workshop setup](README.md#start-the-historical-lessons) · [Next: compare assigned memories](02-memory.md)
