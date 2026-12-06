# Run one fresh engineering acceptance

This controller is for **one owned, disposable installation**, one deterministic baseline, one separate provider-readiness request and at most one evaluated incident. It is not a way to resume the research campaign. It requires no private historical checkout, memories, predecessor receipts, provider catalog or unspent research allowance. The [offline reader](../README.md) remains the route to the published evidence. **The commands below are not authorization and are not evidence of a fresh Azure or paid-provider run.**

The selection is fixed before execution: development scenario `p4-dev-routing-001` (numeric service target port), M2-DOC profile `m2-doc-six-condition-v1`, **condition B: evidence on, no memory**. The frozen request uses the original common tool descriptions, direct Responses route, `gpt-6-luna` model ID and settings. There is no model, endpoint, namespace, fault, shell or tool override. If the route or pricing cannot be verified, stop; any alternative requires a separately identified prospective configuration, not substitution into this episode. No new run contributes to the historical cohorts, deterministic cycles or failed-campaign dispositions.

## Initialize and stage without operational access

Use the **same clean public checkout or verified Git archive** used for the [dedicated installation](AZURE_SETUP.md), from its root. Use a private Linux operator machine with CPython 3.12, working unprivileged user/PID/network namespaces, `bwrap` with `--info-fd`, `ldd` and a local filesystem supporting `flock`, atomic rename and `fsync`. The provider wheel lock targets Linux **aarch64**; this is distinct from the AMD64 AKS worker profile. Do not bypass missing sandbox support, edit locks or stage the user's home directory. Keep the checkout and staged files under trusted operator control. The [live engineering record](VALIDATION.md#live-engineering-validation) identifies which phases were reached; a healthy fixture or successful fault injection alone does not authorize advancing to the provider.

```bash
umask 077
work="$HOME/reliops-operator"                 # existing, mode 0700, outside every Git checkout
C="$work/installation-config.json"           # original config bytes; private_root was set at preflight
I="$work/acceptance/installation.json"        # replace with the actual private_root/installation.json
python3.12 -m venv "$work/runtime"
python3.12 -m venv "$work/provider"
RUNPY="$work/runtime/bin/python"; PROVIDERPY="$work/provider/bin/python"
"$RUNPY" -m pip install -r requirements-p3.lock
"$PROVIDERPY" -m pip install --require-hashes -r requirements-p6-provider.lock
"$RUNPY" -m pip install --no-index --no-deps --no-build-isolation .
"$RUNPY" -m pip check
"$PROVIDERPY" -m pip check
run=("$RUNPY" -IB scripts/portable/run.py)
id=(--installation "$I" --run-id acceptance-01)
"${run[@]}" init   "${id[@]}"
"${run[@]}" stage  "${id[@]}" --provider-python "$PROVIDERPY"
"${run[@]}" status "${id[@]}"
```

Dependency acquisition needs public wheels (or use a prepopulated wheelhouse). The three controller commands are local. `init` requires an installed record and checks its source and application locks. It binds a single run ID in `acceptance.json` beside `installation.json`; specifying a second ID does **not** mint another allowance. The private `runs/<id>/freeze.json` binds the exact application record, source, dependency locks, scenario definition, condition, model request and limits. `freeze_sha256` printed by `init`/`status` is the digest of the canonical JSON, not of its pretty-printed bytes. `stage` builds and hashes five role-specific runtime trees. Before admission the controller rechecks the freeze and stage hashes. No actor, credential read or provider request is needed for these commands.

The project wheel belongs only in the runtime environment: its package metadata requires Kubernetes. The provider environment intentionally has no Kubernetes dependency. Staging reads the public source directly and copies the provider-only role closure. The [bubblewrap project](https://github.com/containers/bubblewrap) documents the namespace and mount primitives used here; sandbox functionality is a prerequisite, not something the controller enables on the host.

Enrollment and provider approval bind the Azure cluster resource UID, Kubernetes `kube-system` UID, API endpoint/context/CA digest and installation owner nonce through the freeze digest. Recreating a cluster at the same ARM resource ID is not the same installation. Mutable session history is not part of the scientific freeze.

## Baseline and authorization

**Only with current operational authority** for this installation, run the deterministic check. It creates a fresh run namespace, seeds healthy protected users/posts, verifies healthy reads and writes, activates the one declared development fault, and runs the existing deterministic client through the restricted gateway. The controller requires measured recovery, supported first repair **and** verified reset before provider readiness. The installation readiness namespace is not an episode namespace. A failed baseline consumes the attempt.

```bash
"${run[@]}" baseline "${id[@]}" --config "$C"
"${run[@]}" status   "${id[@]}"
```

Generate a **private, unapproved draft** locally. Use an existing private copy of the primary provider price terms for this model, tier and route. This is not a provider compatibility check.

```bash
"$RUNPY" -IB scripts/portable/propose.py --installation "$I" --run-id acceptance-01 \
  --price-source /absolute/private/quote.html --output /absolute/private/proposal.json
```

The tool binds the source copy, freeze, installation and run, starts with `approved: false`, and leaves price, spending ceiling and expiry unresolved. The owner must review the current pricing source, set its URL, review date, validity and rates, select `episode_requests` (1–32), `max_usd` and `expires_at` (UTC Unix seconds), and authorize this specific operation **before** either model command. Keep that exact approved file unchanged between readiness and episode. The `price.profile` value `p6-openai-a-p5-v1` names the reused price-envelope validator, **not** the episode's treatment. Test-only synthetic pricing is rejected by the operational CLI.

Reserve a full-context hold for every allowed request, including readiness: `(1 + episode_requests) × (maximum_input_tokens × input_upper_rate + 4096 × output_upper_rate) / 1,000,000` USD. Input coverage must be at least 1,050,000 tokens; verify the applicable maximum and conservatively cover all context/cache tiers and fees. The local workload estimate is an admission guard, **not** a hard billed-token limit. If rates, maximum context, route availability or charges cannot be bounded from reviewed terms, do not approve. Holds limit admitted calls; they are not invoices, bank limits or a cloud cost ceiling. Budget Azure separately.

## Execute once, only if authorized

```bash
AUTH=/absolute/private/proposal.json       # exact owner-approved file; never publish
KEYFILE=/absolute/private/provider.env     # pre-existing designated file, not a value or a shell script
"${run[@]}" readiness "${id[@]}" --config "$C" --authority "$AUTH" --credential "$KEYFILE"
"${run[@]}" episode   "${id[@]}" --config "$C" --authority "$AUTH" --credential "$KEYFILE"
"${run[@]}" status    "${id[@]}"
```

Run these one at a time, stopping on any failure. Readiness spends **one distinct call** on the original request schema, requiring the fixed `inspect_service` choice; it does not execute that tool or count as an episode. The episode gets a separate fresh namespace, healthy fixture, scoped access, declared fault, real actor, serial relay and restricted gateway. Actor time is bounded at 600 seconds, a native call at 45 seconds, gateway requests at 32 and repairs at three. Installation deadlines and cleanup reserve can stop work earlier. Neither the worker nor the controller retries a dispatch. The evaluated model may make no repair or fail to recover: preserve that result rather than retrying until success.

**Isolation and accounting.** Only the gateway receives the episode-scoped Kubernetes connection, never the administrator kubeconfig. Only the provider worker receives the designated private credential file. No credential is an actor input. The fresh worker's outer admission adapter checks purpose, invocation identity, request limit, deadline, estimate and frozen M2-DOC request, then calls the original direct provider implementation unchanged. The original worker's retired campaign admission is not fresh authority. The serial relay preserves the actual request, response, accounting and actor delivery trail while the restricted gateway journals accepted/denied requests and receipt confirmations. An intent is durable **before** dispatch. An unknown response, interruption or partial ledger does not refund a hold or permit another attempt. This scheme trusts the operator and filesystem; it is not protection against restoring or replacing private records.

The fresh adapter preserves the original [worker's](../src/reliops/agent/m2_worker.py) per-dispatch envelope and [direct transport's](../src/reliops/agent/direct_provider.py) raw result. The relay is offline and mounts only its allowance and (for an episode) trace files for writing, not the entire lane. The controller matches the actual response and durable reservation for each turn to the independent transcript before accepting the episode.

## Judge and close out

Read `runs/<id>/controller.jsonl` and `status` for lane admission, grade, closeout and disposition. Keep `baseline/`, `readiness/`, `episode/`, `fixture-baseline/`, `fixture-episode/` and `stage/` private. The model lanes have separate `allowance.jsonl` journals. For an incident that reached grading, `outcome.json`, `gateway-events.json`, `grade-inputs.json`, `grades.json` and `closeout.json` sit under its lane; `episode/trace.jsonl` records what was actually delivered to the actor. Incomplete runs may have only a prefix. Preserve such evidence; never fabricate missing outputs.

| Question | Judge separately |
| --- | --- |
| Was the environment valid? | Verify source/freeze and stage, healthy seed, protected state, declared activation, role isolation, timing and complete measurements. A controller `accepted` event on its own does not certify a reset. |
| What did the agent do? | Read delayed-write recovery and first-repair support separately, with their reasons. M2 trace replay checks condition B and the ordered evidence; gateway delivery confirmations must match the actor receipts. A valid measured failure or no repair is not an infrastructure failure. |
| Was cleanup verified? | Require owned-resource retirement, old-access denial, protected-state checks, measured role reaps/history isolation and healthy successor checks. `cleanup_complete` with an unverified reset is **closed incomplete**, not a successful scientific reset. |

`baseline`, `readiness` and `episode` have one monotonic budget per invocation: the smaller of `operation_seconds` and 30 minutes. Authentication, instance and source verification, stage checks and execution all spend that same budget. Normal work also stops when the session's cleanup reserve starts. Automatic closeout for either incident must reverify cleanup access and can use only time left on the original command. An explicit `closeout` gets the smaller of `cleanup_seconds` and 20 minutes **in total**, including verification and all admitted lanes, even after session expiry. A timeout stops local waiting; it cannot cancel or undo a remote Azure, Kubernetes or provider request, guarantee cleanup, or cap its charges.

After an interruption or exhausted budget, inspect `status` and use the same run, config and installation for explicit closeout. This rechecks ownership without re-admitting the actor, fault or provider. Do not retry an uncertain dispatch. If ownership is ambiguous, a receipt is corrupt, or API access is unavailable, preserve the evidence and investigate rather than adopting, deleting or replaying by name. Do not restore an older ledger, remove `acceptance.json`, or use a new ID to retry. Keep the cluster reachable until scoped access is revoked and cleanup is verified.

```bash
"${run[@]}" closeout "${id[@]}" --config "$C"
"${run[@]}" status   "${id[@]}"
"$RUNPY" scripts/portable/installation.py export --config "$C"
"$RUNPY" scripts/portable/installation.py stop   --config "$C"
"$RUNPY" scripts/portable/installation.py status --config "$C"
# When authorized to remove the dedicated installation:
"$RUNPY" scripts/portable/installation.py remove --config "$C"
"$RUNPY" scripts/portable/installation.py status --config "$C"
"$RUNPY" scripts/portable/installation.py export --config "$C"
```

Stopping retains resources and possible charges; verify what remains as described in the [installation guide](AZURE_SETUP.md). Session timers bound this controller, not billing if the operator host disappears. Keep a secure private copy of all attempts; the installation's `export` summary is not a sanitized run trace. Never publish run roots, original provider responses, authorization, account identifiers or scoped access files wholesale.

For the distinct evidence levels, see [validation](VALIDATION.md) and [current capability status](../release-status.json). Tests using a disconnected network namespace, loopback services and a synthetic HTTP provider can exercise the real role boundary and journals without establishing live cloud behavior, model availability, current prices, or paid recovery.
