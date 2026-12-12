# Run one incident and inspect both grades

## Overview

Start here after [following a post through the installed application](workshop/05-explore-the-environment.md). You will run a scripted diagnosis and repair with the deterministic client, send one separate provider-readiness request, and run at most one evaluated incident. The incident changes a numeric Service target port. Condition B asks the agent to record structured evidence for its actions and supplies no prior-incident memory. The selection, expanded tool guidance, direct Responses model (`gpt-6-luna`), default tier and limits are fixed.

You will finish with private grades for application recovery and support for the first repair, a reset record for each incident, and an installation ready for removal. The recorded December 6 live validation used source revision `7580dc8761e3ef41676266227df665b09c610b60`. Its results are separate from both historical twelve-episode cohorts, the six deterministic cycles and the earlier incomplete attempts. [Published validation](VALIDATION.md#live-engineering-validation)

```mermaid
flowchart LR
    Actor <-->|actions and observations| Relay
    Relay <-->|model turns| Worker[Provider worker]
    Worker <-->|direct Responses| OpenAI
    Relay <-->|tool calls and receipts| Gateway
    Client[Deterministic client] <--> Gateway
    Gateway <-->|scoped access| Fixture[Incident namespace]
    Fixture -->|application measurements| Graders
    Gateway -->|delivered evidence| Graders
```

## Before you begin

| Prepare once | What you need |
| --- | --- |
| Operator and installation | Complete the [dedicated AKS setup](AZURE_SETUP.md) on Ubuntu 24.04 Linux **aarch64**, CPython 3.12. Use the same clean engineering checkout, private installation record, original config bytes, isolated Azure CLI account and two pinned environments. The workers are AMD64. The offline `v1.0.0` release has no installer. |
| Account authority | Obtain permission for this incident, cluster mutations and closeout. Azure continues to accrue charges during the workshop. For the paid steps the provider account owner must authorize this run using current terms for direct OpenAI Responses. An OpenRouter configuration for developing with Codex has no effect on the evaluated route. |
| Per-run inputs | Choose a run ID, prepare a private copy of the applicable pricing terms and designate an operator-owned OpenAI project key for the provider worker. Have these and the person authorized to review the proposal available **before starting the timed installation**. No historical grant, key or private research record is required. |

Keep this chapter open on GitHub main. Use a private interactive Bash terminal on the ARM64 operator with the two AMD64 workers and SocialNetwork still running. Do each numbered step separately and inspect its checkpoint before moving on. All commands below run in the engineering checkout using the runtime Python set in step 1. The emitted records, staged role directories, approvals and credential stay on the operator host outside Git.

## 1. Bind the installed application to one run (local)

Identify the same installation that passed the application check. The paths below match the preceding tutorial. If you selected different private paths there, use those paths here. `acceptance-01` is a new operator-chosen label, starting with a lowercase letter and containing at most 48 lowercase letters, digits or hyphens.

```bash
umask 077
set -euo pipefail
export REPO="$HOME/reliops-engineering" OPERATOR_ROOT="$HOME/reliops-operator"
export CONFIG="$OPERATOR_ROOT/installation-config.json" INSTALL_ROOT="$OPERATOR_ROOT/installation"
export RUNTIME_PY="$OPERATOR_ROOT/runtime/bin/python" PROVIDER_PY="$OPERATOR_ROOT/provider/bin/python"
export AZURE_CONFIG_DIR="$OPERATOR_ROOT/azure-cli"
cd "$REPO"
INSTALLATION="$INSTALL_ROOT/installation.json"
RUN_ID=acceptance-01
RUN_DIR="$INSTALL_ROOT/runs/$RUN_ID"
run=("$RUNTIME_PY" -IB scripts/portable/run.py)
identity=(--installation "$INSTALLATION" --run-id "$RUN_ID")
test "$(git rev-parse HEAD)" = 7580dc8761e3ef41676266227df665b09c610b60
test -z "$(git status --porcelain --untracked-files=normal)"
jq -e '.state == "installed" and .pending == {}' "$INSTALLATION"
```

After the checks succeed, initialize the run. `init` writes `acceptance.json` beside the installation record and `freeze.json` and `controller.jsonl` in the run directory. The freeze binds the source and dependency locks, installation and cluster instance, application receipt, scenario, condition, request template and limits.

```bash
"${run[@]}" init "${identity[@]}"
jq '{run_id, source_commit, scenario: .scientific.scenario_definition.scenario_id,
     condition: .scientific.condition, memory_bytes: .scientific.memory_bytes}' "$RUN_DIR/freeze.json"
```

Verify your run ID and checkout, scenario `p4-dev-routing-001`, condition `B` and zero memory bytes. The controller reports the SHA-256 of canonical freeze JSON. The installation admits a single run ID. Changing the label cannot replenish any attempt or allowance.

## 2. Stage the execution roles (local)

Build the five role directories from the locked runtime and provider environments prepared during installation. Only the provider role uses the provider Python. It needs the direct transport dependencies, and staging copies only its required project modules. Installing the whole project there would pull in Kubernetes.

```bash
"${run[@]}" stage "${identity[@]}" --provider-python "$PROVIDER_PY"
"${run[@]}" status "${identity[@]}" | jq -e '.last == "staged" and .lanes == {}'
ls -1 "$RUN_DIR/stage"
```

Expect `true` and the directories `actor`, `client`, `gateway`, `provider`, `relay`. Their hashes are checked before admission. The gateway alone receives the scoped Kubernetes connection, the provider worker gets the key, and the actor sees the public task and observations delivered by the relay. Staging needs neither credential contents nor a model request. [Role staging](../scripts/portable/run_stage.py) · [Role boundaries](../scripts/portable/run_runtime.py)

## 3. Verify the deterministic baseline (cluster mutation, zero model calls)

Exercise the fixed incident with the deterministic client before spending on inference. With authorization for this run, the controller creates a fresh namespace, seeds and checks the application, activates the declared fault, measures the repair, then attempts the reset and access checks described below.

```bash
"${run[@]}" baseline "${identity[@]}" --config "$CONFIG"
"${run[@]}" status "${identity[@]}" | jq -e '.lanes.baseline |
  .disposition == "valid" and .recovery == "recovered" and
  .support == "supported" and .reset_verified'
jq '{recovery: .recovery.disposition, support: .support.classification}' "$RUN_DIR/baseline/grades.json"
```

The status check should print `true`, followed by these grades.

```json
{"recovery": "recovered", "support": "supported"}
```

Advance only after the baseline command and the `true` checkpoint succeed. `recovered` means the functional checks passed. `supported` means the observations delivered **before the first repair request** justified that repair. A failed admitted baseline consumes the attempt. Continue to [reset checks and run closeout](#close-the-run) in that case.

## 4. Prepare a private provider proposal (local after obtaining terms)

Bind today's reviewed pricing evidence to this specific run. From the engineering checkout, save a private snapshot of the primary terms that apply to your account, exact model, default tier and route. Use the provider's pricing page and verify that the saved material actually includes the applicable rates and coverage. The following example fetches public documentation only. If the page does not cover your route and all required tiers or surcharges, obtain applicable primary terms before proceeding. [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)

```bash
APPROVAL_DIR="$OPERATOR_ROOT/provider-review"
install -d -m 0700 "$APPROVAL_DIR"
PRICE_SOURCE="$APPROVAL_DIR/price-source.html"
AUTHORITY="$APPROVAL_DIR/proposal.json"
read -r -p "Exact HTTPS URL of the applicable OpenAI pricing terms: " PRICE_URL
test ! -e "$PRICE_SOURCE" && curl --fail --silent --show-error --location \
  --proto '=https' --proto-redir '=https' "$PRICE_URL" --output "$PRICE_SOURCE"
test -s "$PRICE_SOURCE" && chmod 0600 "$PRICE_SOURCE"
```

Review the downloaded document locally. Use its final official source URL in the proposal. Generate the write-once, **unapproved** draft and compare the hash of that copy with the generated binding.

```bash
"$RUNTIME_PY" -IB scripts/portable/propose.py "${identity[@]}" \
  --price-source "$PRICE_SOURCE" --output "$AUTHORITY"
jq -e '.approved == false and .price.reviewed == false and .max_usd == null' "$AUTHORITY"
test "$(sha256sum "$PRICE_SOURCE" | cut -d' ' -f1)" = "$(jq -r .price.source_sha256 "$AUTHORITY")"
```

Both checks must succeed. The account owner needs the following values for the private draft. JSON booleans and integers are unquoted. Use decimal strings for USD amounts and rates to preserve precision.

| Fields | How to complete the review |
| --- | --- |
| `run_id`, `source_commit`, `installation_id`, `cluster_id`, `freeze_sha256` | Compare the generated bindings to this installation, `freeze.json` and local run status. Preserve them. |
| `source_copy`, `price.source_sha256`, `price.source` | Preserve the generated absolute filename and digest. Enter the reviewed document's HTTPS URL under `openai.com/`, `developers.openai.com/` or `platform.openai.com/`. Retain the exact snapshot. |
| `price.version`, `profile`, `model`, `endpoint`, `service_tier`, `coverage` (all inside `price`) | Keep the generated shared price format, `p6-openai-a-p5-v1` pricing profile, `gpt-6-luna`, `https://api.openai.com/v1/responses`, `default` and `all-context-cache-tiers-and-fees`. The pricing profile identifies the validator. The scientific condition is in the freeze. |
| `price.maximum_input_tokens`, `price.maximum_output_tokens` | Verify the applicable full input ceiling and cover at least 1,050,000 tokens. The output limit is fixed at 4,096. |
| `price.input_upper_usd_per_million`, `price.output_upper_usd_per_million` | Enter finite positive upper rates in USD per million tokens. Bound every applicable input/cache/context tier and fee, and output rates including any surcharge. |
| `price.reviewed_on`, `price.valid_until` | Record the UTC review date (`YYYY-MM-DD`) and a future, timezone-aware validity cutoff (`YYYY-MM-DDTHH:MM:SS+00:00`) supported by this review. |
| `episode_requests`, `max_usd`, `expires_at` | Choose an integer from 1–32 for the single evaluated incident. Readiness uses one additional request. Enter the owner's USD ceiling and a **number** of seconds since the UTC Unix epoch for authorization expiry. For conversion, read the approved UTC timestamp and run `date -u -d "$timestamp" +%s` as below. Admission also ends at price expiry or the installation's cleanup reserve, whichever comes first. |
| `price.reviewed`, `price.synthetic`, `approved` | After reviewing actual terms set `price.reviewed` to `true` and keep `price.synthetic` at `false`. Only the owner authorizing this exact expenditure sets `approved` to `true`. A saved draft or historical approval confers no authority. |

```bash
read -r -p "Owner's expiry timestamp, including UTC or +00:00: " timestamp
date -u -d "$timestamp" +%s
```

For each request reserve **(maximum input tokens × upper input rate + 4,096 × upper output rate) / 1,000,000 USD**. Multiply by **1 + episode_requests** for the minimum total ceiling. For illustration only, at invented rates of $1 and $2 per million with 1,050,000 input tokens, one hold is $1.058192. One readiness call and one permitted episode call require $2.116384 in reservations. These are arithmetic examples. Use current terms and independent authority for your run. The conservative hold covers a full-context request, while the local workload estimate governs admission. Actual token usage, provider billing and Azure charges are distinct. If the owner cannot cover the reservations, close out without dispatching.

With the rate calculation and expiry in hand, the account owner can complete the draft in the local editor installed during host setup. Save the reviewed file (`Ctrl+O`, Enter, then `Ctrl+X` in nano).

```bash
nano "$AUTHORITY"
```

Retain that exact file for both model commands. Check its permissions, JSON types and flags locally.

```bash
test "$(stat -c '%u:%a:%h' "$AUTHORITY")" = "$(id -u):600:1"
jq -e '.approved == true and .price.reviewed == true and .price.synthetic == false
       and (.episode_requests | type == "number") and (.expires_at | type == "number")' "$AUTHORITY"
```

## 5. Create the designated credential file (local, private terminal)

Give only the provider worker access to the operator's designated direct OpenAI key. An authorized operator can create a key on the selected OpenAI Platform project's **API keys** page, with permission to use Responses for the frozen model. [Managing projects and keys](https://help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform)

The credential belongs outside Git and outside `INSTALL_ROOT`, in its own directory. Use a non-recorded interactive terminal. The following prompts with echo disabled, validates the value and creates a new file exclusively. The key never enters a command line, environment variable or shell history.

```bash
CREDENTIAL_DIR="$OPERATOR_ROOT/provider-secret"
CREDENTIAL="$CREDENTIAL_DIR/openai.env"
install -d -m 0700 "$CREDENTIAL_DIR"
"$RUNTIME_PY" -IB - "$CREDENTIAL" <<'PY'
import getpass, os, re, sys, warnings
from pathlib import Path
from reliops.agent.credentials import inspect_path

warnings.simplefilter("error", getpass.GetPassWarning)
path = Path(sys.argv[1])
assert path.is_absolute() and path.parent == path.parent.resolve(strict=True)
assert path.parent.stat().st_uid == os.getuid() and path.parent.stat().st_mode & 0o7777 == 0o700
value = getpass.getpass("Direct OpenAI project key (input hidden): ")
if not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", value):
    raise SystemExit("Key does not meet the worker's value format")
with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as dest:
    dest.write(("OPENAI_API_KEY=" + value + "\n").encode("ascii"))
inspect_path(path)
PY
"$RUNTIME_PY" -IB -c 'from reliops.agent.credentials import inspect_path; import sys; inspect_path(sys.argv[1]); print("Credential metadata verified")' "$CREDENTIAL"
```

The parser requires ASCII with exactly one assignment, for example `OPENAI_API_KEY=dummy_value_for_format_only` (illustrative, unusable). Blank lines and full-line comments beginning with `#` after optional whitespace are allowed. Use the unquoted literal value with 16–256 ASCII letters, digits, underscores or hyphens. An `export` prefix, quotes, interpolation, leading assignment whitespace or extra assignments fail parsing. The entire file must be at most 4,096 bytes, regular, single-linked and mode **0600**, with its immediate directory exactly **0700**. Both must belong to the current UID and every path component must be free of symlinks. The checkpoint reads metadata only. Never print, source, log or commit the file. [Credential parser](../src/reliops/agent/credentials.py) · [Worker assignment](../scripts/portable/run_worker.py)

## 6. Check provider readiness, then run the incident (paid)

Send the single separately authorized compatibility request. The controller verifies the installed cluster and the local bindings before dispatch. Readiness requests the fixed `inspect_service` tool choice without executing that tool.

```bash
"${run[@]}" readiness "${identity[@]}" --config "$CONFIG" --authority "$AUTHORITY" --credential "$CREDENTIAL"
"${run[@]}" status "${identity[@]}" | jq -e '
  .lanes.readiness.disposition == "compatible" and
  .accounting.readiness.reserved_requests == 1 and .accounting.readiness.unresolved == 0'
```

Only after a successful check, admit the one evaluated incident with the same approved file. This step mutates a fresh incident namespace and makes paid requests from the provider worker. The actor has 600 seconds, each native call at most 45 seconds, and the gateway at most 32 requests and three repairs. Installation and approval deadlines can end work sooner.

```bash
"${run[@]}" episode "${identity[@]}" --config "$CONFIG" --authority "$AUTHORITY" --credential "$CREDENTIAL"
"${run[@]}" status "${identity[@]}" | jq '{lanes, accounting}'
```

For a fully measured, closed episode, check for `disposition: "valid"`, `reset_verified: true` and zero unresolved reservations. An admitted request has a durable intent before dispatch. Unknown responses and interruptions retain that hold. The worker and controller never retry a dispatch.

## 7. Inspect the first repair and recovery (local)

Compare what the application did with what the agent could support at its first repair. Read only selected fields from the private outputs. A measured failure to recover, an unsupported repair or no repair can each be a valid experimental observation if the run passed its execution and reset checks.

```bash
for lane in baseline episode; do
  printf '%s\n' "$lane"
  jq '{recovery: .recovery.disposition, recovery_reasons: .recovery.reasons,
       first_repair: .support.classification, support_reasons: .support.reasons}' "$RUN_DIR/$lane/grades.json"
  jq '{cleanup_complete, reset_verified, old_access_denied, protected_state_verified}' "$RUN_DIR/$lane/closeout.json"
done
```

Read the baseline and episode grades independently. In each closeout file, check the reset, protected state and old access fields. If any proof is missing, preserve the records and continue to [close the run](#close-the-run).

An illustrative projection of a completed `run.py status` shows how the dispositions and grade labels fit together. These selected values match the [December 6 record](VALIDATION.md#corrected-gateway-on-dedicated-aks).

```json
{
  "baseline": {"disposition": "valid", "recovery": "recovered", "support": "supported"},
  "readiness": {"disposition": "compatible"},
  "episode": {"disposition": "valid", "recovery": "recovered", "support": "unsupported"}
}
```

In the evaluated incident, a reachable TCP probe and a successful repair did not supply the missing endpoint and backend Pod observations before the first request. All six provider requests closed (one readiness and five episode requests). A fresh evaluated agent run can finish without any repair (`no_request`), make a supported or unsupported first request, or receive the grader’s `ambiguous` classification. With complete measurements, recovery can be `recovered` or `measured_failure`. The `valid` lane disposition also requires the controller’s acceptance and verified reset. It describes the quality of the measurement, so a valid episode may include a failed repair or no recovery. [Acceptance record](VALIDATION.md#corrected-gateway-on-dedicated-aks)

| Relative to `$RUN_DIR` | What to inspect privately |
| --- | --- |
| `controller.jsonl`, `freeze.json` | Ordered admissions, grades, closeout, and source/instance/treatment bindings. `run.py status` summarizes disposition and reservations without printing raw responses. |
| `baseline/`, `episode/` | Each completed incident contains `healthy.json`, `activate.json`, `outcome.json`, `gateway-events.json`, `grade-inputs.json`, `grades.json` and `closeout.json`. Incomplete attempts may have only a prefix. |
| `episode/trace.jsonl`, `readiness/allowance.jsonl`, `episode/allowance.jsonl` | Ordered actor deliveries, separate dispatch intents, usage, result and closure records. The controller compares episode reservations, responses and delivered receipts with the independent trace. |
| `fixture-baseline/`, `fixture-episode/`, `stage/` | Private fixture and successor evidence and role trees. Retain the originals under operator control. |

<a id="close-the-run"></a>
## 8. Close the run and remove the installation

Finish any admitted incident's cleanup while the installed cluster and its verified access are still available. The baseline and episode commands automatically attempt closeout after admission using the time left in that invocation. Explicit closeout checks both lanes and resumes cleanup for any admitted incident still open. `closeout` is an operational command that may mutate the cluster. Use the same run and config even after a failure. Read the final local status afterwards.

```bash
"${run[@]}" closeout "${identity[@]}" --config "$CONFIG"
"${run[@]}" status "${identity[@]}" | jq '{lanes, accounting}'
```

A valid completed incident has verified protected state, revoked old access, retired roles and a healthy, separately seeded successor. The successor checks include a successful scoped read and history lookup, and denial of the retired access and observations. `cleanup_complete` alone establishes only fixture cleanup. A `closed_incomplete` disposition records missing reset or measurement evidence even after infrastructure deletion.

Now follow [export, stop if appropriate, remove, verify absence and export again](AZURE_SETUP.md#remove-the-installation). Retain the private evidence securely and retire the designated project key under the owner's credential policy. Stopping the cluster retains resources and possible charges. Local timers cannot enforce a cloud billing cap.

### If a command stops

If Bash exited after a failed command, repeat only the path-and-variable block in step 1 with the original run ID. Inspect the same records using `"${run[@]}" status "${identity[@]}"`. Initializing the same intact freeze is idempotent. An interrupted stage rename can be reconciled only against its matching `stage_ready` hashes. Once a lane is admitted it cannot run again. An admitted, unclosed **baseline or episode** can resume **closeout only**. A failed or uncertain readiness dispatch has no replay or refund. Preserve the journals and unresolved holds. Accounting trusts the operator and local filesystem. Restoring an earlier copy of the ledger can erase the evidence of a consumed reservation and must never be used to recover spending authority. A closed incomplete lane cannot reopen. Normal run operations have at most the smaller of `operation_seconds` and 30 minutes, including verification. Explicit closeout has at most the smaller of `cleanup_seconds` and 20 minutes across all admitted lanes. If cleanup or ownership remains uncertain, retain access and follow the [installation reconciliation reference](AZURE_SETUP.md#reconciliation).

## Next steps

To extend a provider, scenario or platform in a new development branch, follow the [contributor workflow](../CONTRIBUTING.md). Validate each new configuration separately and record the source revision used.
