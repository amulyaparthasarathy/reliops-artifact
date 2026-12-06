# Install one dedicated AKS environment

The [installation CLI](../scripts/portable/installation.py) provisions **new** resources in an operator-selected Azure public-cloud account. Two commands work offline. The other steps require current authorization. A [separate live engineering run](VALIDATION.md#live-engineering-validation) verified one dedicated East US deployment of the locked application. This is not a qualification of other subscriptions, versions or prices. The [offline reader](../README.md) does not need any of these resources.

## Plan without an Azure account

From the public source root, with Python 3.12 on Linux:

```bash
sample=configs/examples/azure-installation.example.json
python3.12 scripts/portable/installation.py check --config "$sample"
python3.12 scripts/portable/installation.py plan --config "$sample"
```

Neither command reads Azure credentials, starts a subprocess, resolves network addresses, nor creates an output directory. `check` validates fields, address relationships, limits and the nine locked Linux/AMD64 image identities. `plan` adds the selected profile, CIDRs and an ARM resource-ID preview. `ALLOCATION` is a placeholder: preflight assigns a random suffix to avoid collisions across installations. Planning is not an Azure availability, permissions, or price quote.

## Set private inputs

Use a clean checkout at the selected release revision or its verified Git archive. Keep the config, CLI profile, output and any model credentials **outside** source trees. Use a private Linux directory on a local filesystem with reliable `flock`, `fsync` and atomic rename. Use one trusted operator with exclusive write access to the dedicated Azure resource groups. Do not use a shared subscription administration session concurrently with these commands.

```bash
umask 077
work="$HOME/reliops-operator"
mkdir -m 700 "$work"                 # new private operator directory
config="$work/installation-config.json"
install -m 600 configs/examples/azure-installation.example.json "$config"
```

Edit the JSON as data, not shell code. Set `private_root` to an **absolute** new path such as the `acceptance` subdirectory of `work`; create its parent first. Do not put the config inside `private_root`. Replace the example IDs and TEST-NET address. Do not edit the file after preflight: its exact bytes, including whitespace, bind the private record.

| Choices | Required values and checks |
| --- | --- |
| `installation_id`, `location` | A short lowercase installation name and a concrete Azure region, not a display name. |
| `tenant_id`, `subscription_id`, `admin_group_id` | Three distinct UUIDs. The operator must already be a member of the Entra administrator group. No user, group, policy, provider registration or subscription selection is created/changed by the CLI. |
| `architecture`, `node_vm_size`, `node_count`, `kubernetes_version` | This first route deliberately accepts **only Linux/AMD64, 2 × Standard_D4ads_v6, Kubernetes 1.36.5**. This is the available historical capacity evidence, not proof that a smaller SKU is inadequate or that this patch is available now. A different region must separately offer the exact profile. Do not substitute an unsupported version to get past preflight. |
| `operator_ipv4_cidr` | The operator's stable public egress IPv4 `/32`; verify it through the operator's trusted network channel. The documentation range is rejected by operational CLI calls. No `0.0.0.0/0`, automatic IP-discovery service or connectivity fallback. |
| `network` | Explicit RFC1918 VNet, contained node subnet, separate pod and service CIDRs, and usable service DNS IP. Review VPN/peering/on-premises ranges yourself; local validation cannot see them. No shared VNet, NSG, NAT gateway, peering, subnet, or role assignment is adopted. |
| `operation_seconds`, `session_seconds`, `cleanup_seconds` | Per-command timeout, total admission window, and protected closeout reserve in seconds. Example: 1,800 / 7,200 / 1,200. Choose the actual authorized bounds before preflight. No rate, dollar, session renewal or scheduling authority is inferred. |

## Preconditions for operational commands

- Use an isolated operator Azure CLI sign-in with the selected subscription **already active**. The CLI compares tenant, subscription, cloud, account state and a private operator fingerprint; it passes the selected subscription to scoped commands. It never calls `az login`, `az account set`, or provider registration. Use a CLI supporting the documented `az aks create` flags, including node-group lockdown, node-pool tags, Ubuntu2404 and `--skip-subnet-role-assignment`. Install `kubectl` compatible with the selected server and Microsoft `kubelogin` on a trusted PATH.
- Verify explicit rights to create/read/delete the dedicated RG, VNet/subnet and managed identity; assign and delete the **Network Contributor** role at that subnet; create/delete/stop AKS and retrieve cluster-user credentials. Access to the Kubernetes API requires the Entra group / Kubernetes RBAC path. Do not use local AKS admin credentials. Check organizational policies, deny assignments and inherited locks before reserving resources. Preflight is a read-only account/quota/availability check, **not** an exhaustive authorization or admission-policy simulation.
- Install application dependencies as described by the [pinned fixture](../infra/socialnetwork/README.md): Python with PyYAML, Git, Bash, curl and standard Linux archive/hash utilities. The install phase acquires the exact upstream revision, pinned Helm and chart dependencies through the existing preparer; registries must be reachable for the locked image digests. Never use a floating replacement tag when a dependency is unavailable.
- Obtain approval for a specific region/account, window and budget. Estimate two regular D4ads_v6 workers for the entire window plus Standard Load Balancer, public IPv4, applicable storage, transfer and tax using the [Azure calculator](https://azure.microsoft.com/pricing/calculator/). A stopped cluster can retain billable resources. No current account pricing, reserved capacity, credits or provider pricing is asserted here. A spend alert and an operator on call for cleanup are separate safeguards; the local controller cannot enforce an Azure billing cap.

## Create, verify and install

Run each phase separately. The sample commands assume `config` points to the private copy and a Python 3.12 environment with the required application dependencies is active. Printed plans and operational output are private by default.

```bash
python scripts/portable/installation.py preflight --config "$config"
python scripts/portable/installation.py create    --config "$config"
python scripts/portable/installation.py status    --config "$config"
python scripts/portable/installation.py ready     --config "$config"
python scripts/portable/installation.py install   --config "$config"
python scripts/portable/installation.py export    --config "$config"
```

1. **Preflight** reserves a private allocation nonce and checks the active account, both target-group names, provider registration, the exact non-preview AKS patch, the SKU's AMD64/ephemeral disk capabilities, and regional + SKU-family quota for two nodes plus one surge. No new Azure resources are created. Start creation within 30 minutes of preflight or repeat preflight on the same unused allocation. Capacity, role propagation and actual availability can still change.
2. **Create** writes an intent *before* each dispatch. It builds the dedicated RG, single-subnet VNet, cluster identity, deterministic subnet-only Network Contributor assignment and AKS cluster on the Free control-plane tier. The initial system pool uses Ubuntu2404 ephemeral OS disks, Azure CNI Overlay/Cilium, no SSH key or local accounts, and one outbound IPv4 via a Standard Load Balancer. The operator API route is a public `/32` behind Entra + Kubernetes RBAC. AKS owns the separate, `ReadOnly`-locked node group. Both cluster and pool receive the private allocation tags. Do not attach shared resources or apply unrelated workloads in either group.
3. **Ready** checks ARM bindings, cluster UID/profile/power, managed node-group ownership, network and subnet role. It fetches *user* credentials into a fresh private temporary directory. It requires the ARM FQDN over HTTPS, explicit CA, selected context, AKS public-cloud audience and Entra exec flow. It writes a minimal private kubeconfig with a fixed `kubelogin` invocation, not arbitrary downloaded hooks. After verifying `kube-system` UID, it requires two schedulable Ready Linux/AMD64 nodes on the selected patch and ready system deployments/daemonsets. Unready is a failure, not a passed readiness receipt; inspect, then rerun within the original session.
4. **Install** repeats scoped readiness under the installation lock before calling the [application installer](../scripts/portable/application.py). The application journal binds rendered resources and UIDs and supports reconciliation after a failed rollout. Once `installed`, repeating the command checks the current application against the original receipt. If verification fails, the command reports failure; it does not reinstall, repair resources or replace the receipt. This check does not prove incident behavior: use the [fresh run guide](LIVE_RUN.md) for deterministic fixture and reset checks. No model call is part of installation.

## Records, partial failure and closeout

`<private_root>/installation.json` records the selected account, exact public source, raw config hash, application pin hashes, ownership nonce, planned ARM IDs, observed created resources, requests in flight, limits, last verified API identity and phase outcomes. Reused-resource inventory must be empty for this route. `<private_root>/kubeconfig`, the application work/journal and `<private_root>/runs/<run_id>/` never belong to an actor or public export. `export` writes `installation-evidence.json` beside the record, using an allowlist; it omits credentials, account IDs and API address. Review even this private summary before disclosure. Keep a secure backup; loss of the unique ownership record is **not** grounds for adoption by name.

One local installation lock serializes state-changing operations. A wall-clock and boot-bound monotonic deadline limits new work starting with `create`; a reboot blocks new work, not cleanup. No operation replenishes the session. Subprocess timeouts kill the local process group but **cannot cancel an Azure long-running operation**. If a request may have landed, its pending entry remains. Inspect `status` and Azure operation state without changing anything. Re-running `create` may reconcile an observed, uniquely owned resource; if an uncertain create is still absent, it refuses to repeat it or declare cleanup successful. A timed-out delete can reconcile observed absence; a still-present pending delete is not blindly reissued. An ambiguous or failed provisioning result can require manual review under a separate bounded operational decision. Never clear pending state or retag a resource to force cleanup.

Before any delete, `remove` automatically saves a private, write-once `before-removal.json` with the original scope, source, pins, observed IDs, power, pending requests and disposition. Its SHA-256 is bound to the installation record. Resuming cleanup verifies, rather than overwrites, this snapshot. This is **local evidence**, not tamper-proof external custody; keep it with the detailed incident evidence. A snapshot failure blocks deletes, not emergency `stop`. Resource absence is infrastructure evidence only: it cannot certify scientific fixture reset, old-access denial, recovery or an agent outcome.

The [AKS CLI](https://learn.microsoft.com/cli/azure/aks#az-aks-create) documents an initial pool named `nodepool1` and a default VM set type of `VirtualMachineScaleSets`. This installation explicitly requests `--nodepool-name system --vm-set-type VirtualMachineScaleSets` and verifies one pool with that name, type and `System` mode. It does not guess the Azure-generated scale set name. In the [pinned Machines List API](https://learn.microsoft.com/rest/api/aks/machines/list?view=rest-aks-2026-03-01), `id` identifies the AKS machine and `properties.resourceId` identifies the underlying **VM instance**, not its parent scale set. The controller needs two distinct instances of one inventoried scale set in the dedicated node group. It accepts bounded pagination only at the same HTTPS ARM endpoint, pool path and API version. Standalone VMs, bare scale set IDs, duplicates, missing machines and unverifiable continuations block initial binding.

Microsoft [documents tag propagation for specific resources](https://learn.microsoft.com/azure/aks/use-tags), not every possible item in a node group. Cluster tags cover the node group, relevant network resources and AKS-managed kubelet/add-on identities; `--nodepool-tags` separately covers the scale set and its instances. A matching tag is necessary for each inventoried top-level resource on this path, but never sufficient proof of origin. The controller also checks the group's ARM [`managedBy`](https://learn.microsoft.com/azure/azure-resource-manager/templates/template-functions-scope#resourcegroup) and binds the exact IDs reached from the machine records, [scale set NIC security groups](https://learn.microsoft.com/azure/virtual-machine-scale-sets/virtual-machine-scale-sets-networking), AKS identities, outbound IP and its load balancer frontend. Later cleanup compares the live inventory with the saved IDs. It never deletes node-group members or the node group directly.

If propagation is incomplete, an extra item appears (even with copied tags), or a partial build lacks verifiable relationships, automatic removal refuses to proceed. Preserve the record and reconcile under separate scoped authority; do not apply missing tags, edit the allowlist or delete the group to bypass the check. Retained resources may continue to cost money.

```bash
python scripts/portable/installation.py export --config "$config"
python scripts/portable/installation.py stop   --config "$config"  # verify Succeeded / Stopped
python scripts/portable/installation.py status --config "$config"
python scripts/portable/installation.py remove --config "$config"
python scripts/portable/installation.py status --config "$config"  # removed, present: [], pending: {}
python scripts/portable/installation.py export --config "$config"
```

Finish incident evidence and revoke old access **before** stop/removal. The deadline controls admission; it is not a background watchdog, forced stop or provider-side cost ceiling. Someone must explicitly run closeout even if a terminal dies. `stop` is terminal for this engineering session; it does not remove the VNet, managed resources, IP or load balancer. `remove` also works directly on safely identifiable partial allocations. It rechecks the account, intent, IDs/tags, network children, direct subnet assignment, managed group relationship/lockdown and node-group inventory. It deletes the verified cluster (never deletes the AKS-managed RG directly), removes the owned assignment, identity and VNet individually, and requests RG deletion **only after finding it empty**. It confirms both groups absent and retains the local record; inspect the provider bill separately. Refuse rather than delete unexpected, shared, untagged or reused resources. Inventory checks are not an atomic Azure-wide lock: a dedicated scope with no concurrent writers is mandatory.

## Verification and primary references

Run `python -B -m unittest discover -s tests/portable -p 'test_install*.py'` for the Azure CLI/Kubernetes transport tests. They exercise controller decisions, not Azure APIs or billing. The [historical profile](../infra/azure/README.md) is not a portability certification. Consult Microsoft's [AKS CLI reference](https://learn.microsoft.com/cli/azure/aks), [AKS tags](https://learn.microsoft.com/azure/aks/use-tags), [managed identity and subnet permissions](https://learn.microsoft.com/azure/aks/use-managed-identity), [node resource group lockdown](https://learn.microsoft.com/azure/aks/node-resource-group-lockdown), [authorized IP ranges](https://learn.microsoft.com/azure/aks/api-server-authorized-ip-ranges), [kubelogin](https://learn.microsoft.com/azure/aks/kubelogin-authentication), [cluster resource UID](https://learn.microsoft.com/rest/api/aks/managed-clusters/get), and [stop/start semantics](https://learn.microsoft.com/azure/aks/start-stop-cluster). Kubernetes describes [kubeconfig trust](https://kubernetes.io/docs/concepts/configuration/organize-cluster-access-kubeconfig/) and [node conditions](https://kubernetes.io/docs/reference/node/node-status/).
