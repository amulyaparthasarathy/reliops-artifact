# Follow a post through the installed application

> **Goal:** Follow a create-post request to its backend, explain why a ready Pod can be unreachable through its Service, and locate the later independent create/read result.
>
> **Mode:** Live AKS, read-only operator inspection before an incident. Commands contact the installed cluster.
>
> **Before you start:** Complete [AKS setup, step 7](../AZURE_SETUP.md#7-verify-the-workers-and-install-the-pinned-application). You need the installed application, authorized operator access and time remaining in the installation window. The recorded configuration uses an ARM64 operator and two AMD64 workers.
>
> **Revision:** Read this page on public `main`. Run the commands at `7580dc8761e3ef41676266227df665b09c610b60`, the version used for the recorded live validation.
>
> **Where to run:** The same Bash session and repository root used in AKS setup.
>
> **Next:** [Run an incident and inspect the results](../LIVE_RUN.md), or [remove the installation](../AZURE_SETUP.md#remove-the-installation) if you finish here.

Without an AKS installation, read the expected observations and continue with the [historical exercises](README.md). The subsequent live run uses the destination-port fault with evidence instructions, no prior-incident memory and expanded tool guidance (condition B). It is separate from the recorded 24-episode study.

## Trace the application path

The fixture sends `/api/post/compose` to nginx-thrift on port 8080. Its HTTP handler makes a Thrift call to the compose-post Service on port 9090. Kubernetes routes that connection to a selected backend Pod. The compose handler stores the post and updates the timelines. To check readback, the fixture requests the author's user timeline and a follower's home timeline through nginx-thrift. This diagram follows those calls and omits other dependencies. [Fixture client](../../infra/socialnetwork/fixture.py) · [Pinned HTTP handlers](https://github.com/SREGym/SREGym-applications/tree/b2006cb6458785c1b353d0fd1753db7fe3a30795/socialNetwork/nginx-web-server/lua-scripts/api) · [Compose handler](https://github.com/SREGym/SREGym-applications/blob/b2006cb6458785c1b353d0fd1753db7fe3a30795/socialNetwork/src/ComposePostService/ComposePostHandler.h)

```mermaid
flowchart LR
    Probe["Fixture client"] -->|create or read| Front["nginx-thrift"]
    Front -->|compose| Service["compose-post Service"]
    Service -->|selected Pod and targetPort| Compose["Compose process"]
    Compose --> Storage["Post storage"]
    Compose --> Timelines["User and home timeline services"]
    Front -->|read back| Timelines
```

## Find the installed Service and its destination

Use the ARM64 operator host from setup. SocialNetwork runs on the two AMD64 workers. Keep the setup terminal open throughout these blocks. If you opened a new one, restore the original paths using the first block of [AKS setup, step 8](../AZURE_SETUP.md#remove-the-installation), then return here before removal.

**Run.** First read your local installation record. Get the Service name from the live lab's fixed scenario in your checkout. The array binds every subsequent read to the installer's saved kubeconfig, context and application namespace.

```bash
set -euo pipefail
cd "$REPO"
record="$INSTALL_ROOT/installation.json"
jq -e '.state == "installed" and .application.ready_deployments == 27' "$record"
namespace=$(jq -er '.application.namespace' "$record")
context=$(jq -er '.api_binding.context' "$record")
kubeconfig=$(jq -er '.kubeconfig' "$record")
k=(kubectl --kubeconfig "$kubeconfig" --context "$context" --namespace "$namespace" --request-timeout=30s)
target=$("$RUNTIME_PY" -B -c 'from scripts.portable.run_contract import scenario; print(scenario().service)')
printf 'Target Service: %s\n' "$target"
```

**Expected result.** Expect `true` and `Target Service: compose-post-service`. The 27 ready Deployments describe rollout at installation.

**Run.** Now read the current routing objects. These commands contact the cluster and only request existing objects.

```bash
service=$("${k[@]}" get service "$target" -o json)
jq '{selector: .spec.selector, ports: [.spec.ports[] | {port, targetPort}]}' <<< "$service"
"${k[@]}" get endpointslices.discovery.k8s.io -l "kubernetes.io/service-name=$target" -o json |
  jq -r '.items[] | .ports as $ports | .endpoints[] |
         [.targetRef.name, .conditions.ready, ($ports | map(.port) | join(","))] | @tsv'
selector=$(jq -er '.spec.selector | to_entries | map("\(.key)=\(.value)") |
                   join(",") | select(length > 0)' <<< "$service")
"${k[@]}" get pods -l "$selector" -o json |
  jq -r '.items[] | [.metadata.name, ([.spec.containers[].ports[]?.containerPort] | join(","))] | @tsv'
```

**Inspect the expected result.** Read the three kinds of objects together.

| Read the rows in order | Expected for this healthy chart |
| --- | --- |
| Service | Selector `service=compose-post-service`, client-facing `port` 9090, backend `targetPort` 9090. |
| EndpointSlice | A backend Pod name, ready flag `true` and destination 9090. Kubernetes derives endpoints from the Service's matching Pods. |
| Pod | The same Pod name and declared container port 9090. The Pod name varies by installation. A declaration describes the configuration. A successful TCP connection checks that a process actually accepts connections there. |

In a **selector fault**, the selector can match no Pods, leaving no ready destination. In a **destination-port fault**, selection can still identify the intended Pod while traffic goes to a port with no listener. Both can break posting. The live lab exercises only the second mechanism. [Live lab scenario](../../scripts/portable/run_contract.py) · [Healthy endpoint and listener checks](../../scripts/portable/fixture_cycle.py)

An empty endpoint row or `ready=false` can occur while Pods converge. Recheck the read-only block against the same installation. If the installation check fails, access is denied or readiness stays incomplete, use the [setup reconciliation guide](../AZURE_SETUP.md#reconciliation) before proceeding with an evaluated run.

## Locate the run evidence

The namespace you just inspected holds the installed reference application. The trusted controller deploys separate, freshly seeded namespaces for the scripted baseline and evaluated agent run. Each starts with three users and three posts, then the controller checks a new post, timeline readback, protected state and the healthy listener before activating the incident. A provider-readiness call checks compatibility between the two runs.

The controller, graders, agent, relay, gateway and provider worker execute on the operator host. Only the trusted controller manages the fixture lifecycle. The agent can request the catalog's reads, diagnostics and bounded repairs through its gateway. Keep the operator inspection above outside an evaluated episode. The provider worker handles the model credential. [Role boundaries](../ARCHITECTURE.md) · [Fixture checks and reset](../../scripts/portable/fixture_adapter.py)

| Under `$INSTALL_ROOT/runs/<run-id>/` after the next lesson | What it tells you |
| --- | --- |
| `freeze.json` | Source, scenario and inputs selected for this installation. |
| `episode/healthy.json`, `fixture-episode/lifecycle.jsonl` | Healthy checkpoint and ordered evidence, including `healthy_destination_verified`. |
| `episode/trace.jsonl`, `episode/gateway-events.json` | Model turns, tool requests and delivery receipts. |
| `episode/grades.json` | Separate `support.classification` and `recovery.disposition`. |
| `episode/closeout.json` | Verified reset, protection of existing application state and confirmation that old episode access no longer works. Infrastructure removal follows separately. |

**Check your understanding.** If the slice names a ready Pod and the Pod declares port 9090, which check confirms the listener? Which check proves users can post again? The targeted TCP connection answers the first question. The independent application create/read and preservation checks answer the second.

**Previous** [Tool guidance](04-tool-guidance.md) · **Next** [Run an incident and inspect the results](../LIVE_RUN.md). If you finish here, [remove the installation and verify absence](../AZURE_SETUP.md#remove-the-installation).
