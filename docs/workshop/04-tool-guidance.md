# Read a diagnostic request

> **Goal:** Explain what a denied diagnostic request and an executed TCP check establish about an incident.
>
> **Mode:** Inspect the published records for both groups of episodes. The commands read files and print results.
>
> **Before you start:** Complete the [evidence lesson](03-evidence.md). You need Bash and Python 3.7 or newer.
>
> **Revision:** Use the public `main` checkout created during workshop setup. These exercises read the published `v1.0.0` study records. Keep the commit printed during setup.
>
> **Where to run:** The root of your `reliops-workshop` checkout.
>
> **Next:** Finish the historical path here, or [explore the deployed environment](05-explore-the-environment.md) after AKS setup.

What does it take for a TCP check to tell the agent something about the incident? Inspect the tool description, then find a denied request and an executed request in the recorded actions.

## What did the agent see?

Both groups received function names, argument schemas, common instructions and a resource catalog. The original tool guidance included the task, the fixture conventions and rules for tool results. The expanded tool guidance added calling conventions to the instructions and descriptions to the same functions. The tools, argument schemas, permissions and budgets stayed the same. Each group was checked separately against the study's inclusion requirements and contained twelve episodes, covering two faults under six memory and evidence conditions.

**Run.** Print the illustrated calling convention and the description attached to the diagnostic function. The public preview contains a **synthetic** `pod_example`. It illustrates the request format and does not reproduce a complete historical episode input. [Published preview](../reviews/m2-analysis-20261124/tool-documentation-preview.json)

```bash
python3 - <<'PY'
import json
from pathlib import Path

preview = Path("docs/reviews/m2-analysis-20261124/tool-documentation-preview.json")
request = json.loads(preview.read_text())
guide = request["instructions"]
print(guide[guide.index("Synthetic example only:"):guide.index("Read results contain")].strip())
probe = next(tool for tool in request["tools"] if tool["name"] == "run_diagnostic")
print(probe["description"])
PY
```

**Expected result.**

```text
Synthetic example only: if the catalog contains pod_example, kind Pod, role
stateless, ports {"rpc": 8080}, the call is run_diagnostic(target="pod_example",
profile="tcp", port_ref="rpc"). This example identifies no actual faulty resource.
target: bound stateless Pod catalog reference; profile: tcp; port_ref: exact key in that Pod catalog ports. Return reachable, refused or unreachable TCP observation with bound identity/address/port. This does not test application create/read behavior.
```

**Inspect.** Here `pod_example` is the catalog key. Its display name is `example-api`. A Service reference lets the agent inspect routing configuration and endpoints. For the probe it needs the permitted stateless **Pod** reference from the catalog and a key from **that Pod's** port mapping. In the illustration the key is `rpc` and its value is `8080`. A reachable result establishes a TCP connection to the address and port identified by that catalog entry. Whether a user can create a post and read it back requires the independent application check.

The request records confirm that the expanded guidance was included in every request in that group. The implementation details below show how it entered those requests.

<details>
<summary>How the guidance enters a model request</summary>

To trace which request actually used the guide, follow the profile selector. The original builder calls `functions()`. The expanded builder starts with that request, appends `GUIDE` and replaces the tool list with `documented_functions()`. The earlier “inactive” comment describes the preview module's original status. In the admitted expanded cohort, the delivery table records `common_guide_verified` for each request. [Profile selector](../../src/reliops/agent/m2_profiles.py) · [Original builder](../../src/reliops/agent/m2_protocol.py) · [Expanded builder](../../src/reliops/agent/m2_doc_protocol.py) · [Guide and descriptions](../../src/reliops/agent/common_tool_docs.py) · [Request delivery](../reviews/completion-matrix/data/delivery.csv)

</details>

## What did the gateway do?

**Run.** Count each diagnostic request once within its group. Then read the diagnostic rows for episode 1 in each group. These are separate episodes on the selector fault under condition A. The original export gives a target kind and a denial reason. The expanded export gives flags for the target and port key. The command selects the fields each file actually contains.

```bash
python3 - <<'PY'
import csv
from collections import Counter
from pathlib import Path

root = Path("docs/reviews")
exports = [
    ("Original tool guidance", root / "m2-analysis-20261124/actions.csv",
     ["target_kind", "profile_is_tcp", "denial_reason"]),
    ("Expanded tool guidance", root / "completion-matrix/data/actions.csv",
     ["target_in_catalog", "profile_is_tcp", "port_ref_in_target_catalog"]),
]
for label, path, fields in exports:
    with path.open(newline="") as source:
        calls = [row for row in csv.DictReader(source) if row["tool"] == "run_diagnostic"]
    outcomes = Counter(row["outcome"] for row in calls)
    print(f"{label}: {len(calls)} requests, {outcomes['read']} executed, {outcomes['blocked']} denied")
    print("episode | response | outcome | " + " | ".join(fields))
    for row in calls:
        if row["episode"] == "1":
            print(" | ".join(row[key] for key in ["episode", "response", "outcome", *fields]))
PY
```

**Expected result.**

```text
Original tool guidance: 21 requests, 2 executed, 19 denied
episode | response | outcome | target_kind | profile_is_tcp | denial_reason
1 | 5 | blocked | Service | false | read-only TCP profile/target required
1 | 7 | blocked | Service | false | read-only TCP profile/target required
Expanded tool guidance: 13 requests, 13 executed, 0 denied
episode | response | outcome | target_in_catalog | profile_is_tcp | port_ref_in_target_catalog
1 | 8 | read | True | True | True
```

**Inspect.** With the original tool guidance, both episode 1 calls targeted a Service and requested a profile outside the permitted TCP check. A denial supplied a reason. The gateway made no connection measurement. With the expanded tool guidance, response 8 produced a read. The episode 1 row in the published final review identifies **storage** as the reachable backend. The agent ended without a repair, and the independent grade recorded `recovery=False`. The `outcome=read` field counts execution. To understand investigation quality, identify *which backend* the result covers and *which behavior* the grader measured. These two groups describe what happened in the development cases. With one episode for each fault and condition in each group, the comparison cannot establish a causal effect of the guidance. [Original actions](../reviews/m2-analysis-20261124/actions.csv) · [Expanded actions](../reviews/completion-matrix/data/actions.csv) · [Episode 1 delivered basis](../reviews/completion-visible-finals/episode-review.csv) · [Trace review](../final/TRACE_REVIEW.md#three-no-request-packets)

**Check your understanding.** If every requested probe executes, which field above tells you that posting works? None does. Read the episode's `recovery` field for the independent functional grade. [Episode grades](../reviews/completion-matrix/data/episodes.csv)

**If a file is missing**, return to the workshop checkout root. Both paths start with `docs/reviews/`. If a column is missing, check that you are reading the correct group's directory before comparing rows. Episode numbers repeat across the two groups.

[Previous: Evidence](03-evidence.md) · [Workshop index](README.md) · [Next: Explore the deployed environment](05-explore-the-environment.md). Offline readers can stop here with no cleanup. The next lesson uses an authorized AKS installation.
