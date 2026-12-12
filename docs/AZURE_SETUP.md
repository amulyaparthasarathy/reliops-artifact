# Install the application on a fresh AKS cluster

**This walkthrough follows the recorded AKS setup.** The commands below select source revision `7580dc8761e3ef41676266227df665b09c610b60`, used in live validation with an ARM64 operator, two AMD64 workers and one fixed incident. For local Python installation, role staging with simulated services, or a local installer preview on **x86_64 or ARM64**, use the newer revision and commands in the [contributor guide](../CONTRIBUTING.md). Live AKS execution from an x86_64 operator remains unvalidated.

## Overview

Install SocialNetwork on a dedicated Azure Kubernetes Service (AKS) cluster so an agent can investigate a failed post. Run the installer and its local `check` and `plan` commands on the ARM64 operator host. Step 6 provisions AKS. Step 7 deploys the containers on its two Linux AMD64 workers and verifies rollout. Follow a request through the installed application, then run the incident tutorial and return here to remove the cluster.

The fixture pins an nginx-thrift image available only for Linux AMD64. The other eight locked images include ARM64. Running the operator tools or Python tests on ARM64 does not demonstrate that the application runs on ARM64 workers. [Application image and chart pins](../infra/socialnetwork/README.md)

```mermaid
flowchart LR
    Operator["Operator host · Linux ARM64"] -->|Azure CLI| RG["Dedicated resource group<br/>VNet, subnet, identity and AKS"]
    Operator -->|"kubectl + Entra group, API /32"| App["SocialNetwork · 27 deployments"]
    RG --> Nodes["AKS-managed node group<br/>2 Linux AMD64 workers"]
    Nodes --- App
    Operator --- Record["Private installation record<br/>source, ownership and receipts"]
```

## Before you begin

| Prepare once | What you need |
| --- | --- |
| Operator host | Ubuntu 24.04 on **Linux aarch64**, Bash, CPython 3.12 with venv and working user, mount, PID, IPC, UTS and network namespaces. The provider wheel hashes are specific to this platform. This pinned checkout predates the x86_64 operator lock. Use an operator-owned local Linux filesystem supporting `flock`, atomic rename and `fsync`. |
| Account | An enabled Azure public-cloud subscription, an interactive Entra user and an existing Entra administrator group that includes that user. Obtain the subscription ID and tenant ID from **Subscriptions → Overview** and the group object ID from **Microsoft Entra ID → Groups**. Keep them private. |
| Permissions | The account owner must authorize reads for preflight and ownership checks, creation and deletion of the dedicated resource group, VNet/subnet, managed identity and AKS, cluster-user credential retrieval, stopping AKS, and creating, listing and deleting a subnet-scoped Network Contributor assignment. The group's Kubernetes RBAC access must permit application deployment, the complete live run and cleanup. Check policy, deny assignments and locks with the owner. Use an exclusive scope with one writer throughout. |
| Network and capacity | Obtain a stable public egress IPv4 `/32` and unused RFC 1918 private CIDRs from your network administrator (within `10.0.0.0/8`, `172.16.0.0/12` or `192.168.0.0/16`). Require reachable package repositories, GitHub, Helm downloads, Azure/Entra APIs, the AKS API and locked image registries. Confirm current, non-preview **1.36.5** availability, two regular **Standard_D4ads_v6** AMD64 workers with ephemeral disks, plus surge quota. East US was exercised. Other locations and future availability require their own validation. |
| Per installation | Agree on the account, region, operation window, cleanup owner and cost limit. Estimate both workers for the entire window plus load balancer, IP, storage and transfer. Local deadlines and estimates cannot cap a bill. The later model run requires separate, current provider terms, key and spending authority. Neither resource creation nor inference is part of local planning. [Azure pricing calculator](https://azure.microsoft.com/en-us/pricing/calculator/) · [AKS quotas and regional limits](https://learn.microsoft.com/en-us/azure/aks/quotas-skus-regions) |

You can complete the local preview in step 4 before signing in or creating any resources. For an actual deployment, have the run ID, project credential and person authorized to review pricing available before the installation timer starts. [Paid run prerequisites](LIVE_RUN.md#before-you-begin).

The installer creates its own Azure resources. Account selection, group membership, provider registration and quota changes belong to the operator and account administrator. Reserve time for run closeout and infrastructure removal even if the incident stops early.

## 1. Prepare the host and pin the source

Use a fresh Bash shell in your home directory to install the Ubuntu tools and clone the source used for the recorded live validation. No Python environment is active yet. Use new sibling paths on the local filesystem. The first holds the checkout and the second holds private files. Keep this guide open on GitHub **main** while running the pinned checkout. The older checkout contains earlier instructions.

```bash
cd "$HOME"
set -euo pipefail
umask 077
test "$(uname -sm)" = 'Linux aarch64'
sudo apt-get update
sudo apt-get install -y git bash python3.12 python3.12-venv bubblewrap util-linux \
  libc-bin coreutils tar gzip unzip curl jq openssl iproute2 ca-certificates nano
export REPO="$HOME/reliops-engineering"
export OPERATOR_ROOT="$HOME/reliops-operator"
test ! -e "$REPO"
test ! -e "$OPERATOR_ROOT"
mkdir -m 700 "$OPERATOR_ROOT"
git clone https://github.com/amulyaparthasarathy/reliops-artifact "$REPO"
cd "$REPO"
git switch --detach 7580dc8761e3ef41676266227df665b09c610b60
test "$(git rev-parse HEAD)" = 7580dc8761e3ef41676266227df665b09c610b60
test "$(git rev-parse HEAD^{tree})" = 40b34e1e79135f8a12dba86112b43f242de28d12
test -z "$(git status --porcelain --untracked-files=all)"
export CONFIG="$OPERATOR_ROOT/installation-config.json"
export INSTALL_ROOT="$OPERATOR_ROOT/installation"
export AZURE_CONFIG_DIR="$OPERATOR_ROOT/azure-cli"
export RUNTIME_PY="$OPERATOR_ROOT/runtime/bin/python"
export PROVIDER_PY="$OPERATOR_ROOT/provider/bin/python"
mkdir -m 700 "$AZURE_CONFIG_DIR"
```

The two identity checks select the source executed on December 6. PR #3 subsequently published its results on main at `1a60d6c`. The frozen study release `v1.0.0` at `39be37d` predates the installer. Keep the same clean checkout, Python environments and config through final removal. [Live validation record](VALIDATION.md#corrected-gateway-on-dedicated-aks)

## 2. Verify local isolation

Check that this host can start the isolated child processes used by the live workflow. From `$REPO`, use the system tools before creating either Python environment.

```bash
cd "$REPO"
/usr/bin/python3.12 --version
unshare -Urn true
/usr/bin/bwrap --unshare-user --unshare-pid --unshare-ipc --unshare-uts --unshare-net \
  --ro-bind /usr /usr --symlink usr/lib /lib --proc /proc --dev /dev \
  --size 16777216 --tmpfs /scratch --chmod 0700 /scratch --info-fd 1 /usr/bin/true |
  jq -e '."child-pid" > 1 and ."pid-namespace" > 1'
```

Expect Python 3.12.x, exit zero and `true`. If the namespace or bubblewrap probe fails, use a host whose administrator permits these features. The release workflow includes an Ubuntu runner-specific namespace setup. [Portable CI](../.github/workflows/portable-integration.yml) · [Bubblewrap](https://github.com/containers/bubblewrap)

## 3. Create the runtime and provider environments

Install both dependency sets before provisioning, so application installation can import PyYAML and staging can use its separate provider Python. From `$REPO`, use the Ubuntu system interpreter to create the two venvs and their absolute interpreters for every install command.

```bash
cd "$REPO"
/usr/bin/python3.12 -m venv "$OPERATOR_ROOT/runtime"
/usr/bin/python3.12 -m venv "$OPERATOR_ROOT/provider"
"$RUNTIME_PY" -m pip install --only-binary=:all: -r requirements-p3.lock
"$PROVIDER_PY" -m pip install --only-binary=:all: --require-hashes -r requirements-p6-provider.lock
"$RUNTIME_PY" -m pip install --no-index --no-deps --no-build-isolation .
"$RUNTIME_PY" -m pip check
"$PROVIDER_PY" -m pip check
"$RUNTIME_PY" -IB -c 'import yaml, kubernetes, reliops.gateway'
test -z "$(git status --porcelain --untracked-files=all)"
```

Both dependency checks should report `No broken requirements found.` The runtime hosts trusted controllers and the Kubernetes client. The project wheel depends on Kubernetes and belongs in that environment. Staging copies only the provider role's required modules from source into its locked provider runtime. Keep the whole project wheel out of the provider venv.

## 4. Check the example, then select your account

First see what the installer would create using only the example on disk. Run these local commands in `$REPO` with the runtime Python. No account, credentials, output directory or network access is needed for either command.

```bash
cd "$REPO"
sample="$REPO/configs/examples/azure-installation.example.json"
"$RUNTIME_PY" -IB scripts/portable/installation.py check --config "$sample" |
  jq '.application_pins.image_count'
"$RUNTIME_PY" -IB scripts/portable/installation.py plan --config "$sample" |
  jq -r '[.node_pool.name, .config.node_count, .config.architecture, .config.node_vm_size] | @tsv'
```

```text
9
system	2	amd64	Standard_D4ads_v6
```

The nine image pins target the workers. The plan calls for two AMD64 workers in the system node pool. The Python environments you just built run on the ARM64 operator. You can stop here after a local preview. If you continue, the following steps connect the operator to your account.

### Install the Azure and Kubernetes clients

On a fresh host, follow steps 1–3 of Microsoft’s **Option 2: Step-by-step installation instructions** for Ubuntu apt to install the repository prerequisites, signing key and the package feed matching the host (`dpkg --print-architecture`). Then run the versioned installation below. Azure CLI **2.91.0** was observed in the December 6 engineering work. On Ubuntu Noble with the Microsoft repo enabled, select that package if available. [Azure CLI installation and version selection](https://learn.microsoft.com/en-us/cli/azure/install-azure-cli-linux?pivots=apt)

```bash
cd "$REPO"
sudo apt-get update
apt-cache policy azure-cli
sudo apt-get install -y azure-cli=2.91.0-1~noble
az version --query '"azure-cli"' --output tsv
```

For a new host, the following installs matching-minor kubectl and the Azure kubelogin exec plugin from versioned upstream releases. Run from the repository root with system tools. The installer checks for kubectl 1.35, 1.36 or 1.37, the required Azure CLI switches and a responsive kubelogin client. The public live record leaves the kubelogin patch unspecified. Select downloads using the operator host architecture. The ARM64 clients were checksum- and version-checked for this walkthrough. [Kubernetes Linux client and checksum instructions](https://kubernetes.io/docs/tasks/tools/install-kubectl-linux/) · [Azure kubelogin installation](https://azure.github.io/kubelogin/install.html)

```bash
cd "$REPO"
mkdir -m 700 "$OPERATOR_ROOT/client-downloads"
(
  cd "$OPERATOR_ROOT/client-downloads"
  arch=$(dpkg --print-architecture)
  case "$arch" in arm64|amd64) ;; *) echo "Unsupported client architecture: $arch" >&2; exit 1 ;; esac
  kubectl_url="https://dl.k8s.io/release/v1.36.5/bin/linux/$arch/kubectl"
  curl -fsSLo kubectl "$kubectl_url"
  curl -fsSLo kubectl.sha256 "$kubectl_url.sha256"
  printf '%s  kubectl\n' "$(cat kubectl.sha256)" | sha256sum -c -
  plugin_url=https://github.com/Azure/kubelogin/releases/download/v0.2.10
  archive="kubelogin-linux-$arch.zip"
  binary="bin/linux_${arch}/kubelogin"
  curl -fsSLO "$plugin_url/$archive"
  curl -fsSLO "$plugin_url/$archive.sha256"
  sha256sum -c "$archive.sha256"
  unzip -q "$archive" "$binary"
  sudo install -m 0755 kubectl "$binary" /usr/local/bin/
)
command -v az kubectl kubelogin
kubectl version --client --output json | jq -er '.clientVersion.gitVersion'
kubelogin --version
```

Both downloads must pass checksum verification. Confirm the installed versions on a trusted PATH. These version commands require no cluster login.

### Verify the account and group

For an authorized installation, sign in as your Entra user with the isolated CLI profile prepared in step 1. In `$REPO`, use the host CLI and enter the three IDs obtained from the account administrator. The sign-in and membership lookup contact Microsoft. The selection updates the local CLI profile. Complete any browser/MFA prompts. [Interactive Azure CLI sign-in](https://learn.microsoft.com/en-us/cli/azure/authenticate-azure-cli-interactively) · [Group membership check](https://learn.microsoft.com/en-us/cli/azure/ad/group/member#az-ad-group-member-check)

```bash
cd "$REPO"
read -r -p 'Tenant ID: ' tenant_id
read -r -p 'Subscription ID: ' subscription_id
read -r -p 'Existing Entra admin group object ID: ' admin_group_id
az login --tenant "$tenant_id" --output none
az account set --subscription "$subscription_id"
az account show --output json | jq -e --arg tenant "$tenant_id" --arg sub "$subscription_id" \
  '.tenantId == $tenant and .id == $sub and .environmentName == "AzureCloud"
   and .state == "Enabled" and .user.type == "user"'
member_id=$(az ad signed-in-user show --query id --output tsv)
az ad group member check --group "$admin_group_id" --member-id "$member_id" --output json |
  jq -e '.value == true'
```

Both checks must print `true`. If directory reads are restricted, obtain the group and membership confirmation through your directory administrator. Before creating anything, ensure each of the following resource providers is registered or registration-free. An authorized subscription administrator handles missing registrations separately. [Azure resource providers](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/resource-providers-and-types)

```bash
for namespace in Microsoft.ContainerService Microsoft.Compute Microsoft.Network \
                 Microsoft.ManagedIdentity Microsoft.Authorization; do
  az provider show --namespace "$namespace" --subscription "$subscription_id" --output json |
    jq -e '.registrationState == "Registered" or .registrationPolicy == "RegistrationFree"'
done
```

## 5. Prepare the private installation config

Build an operator-owned JSON file from the public example using the selected account, stable egress address and private installation path. From `$REPO`, use host jq to write the file and the runtime Python to validate it. Read the table first and review the network and time limits with the relevant owners.

| Field | Meaning and illustrative inputs |
| --- | --- |
| `installation_id` | Operator-chosen label, e.g. `acceptance`. Use 2–20 lowercase letters, digits or hyphens, beginning with a letter and ending with a letter or digit. |
| `private_root` | Absolute new `$INSTALL_ROOT` on the private filesystem. Its parent exists. Keep the config, both venvs, Azure profile and later provider credential outside this root and outside Git. Paths must contain no symlinks. |
| `tenant_id`, `subscription_id`, `admin_group_id` | The three distinct nonzero lowercase UUIDs verified in step 4. |
| `location` | Azure region name. `eastus` is the exercised region. Confirm current capability and pricing for your account before authorizing creation. |
| `architecture`, `node_vm_size`, `node_count`, `kubernetes_version` | Keep the implemented worker profile exactly `amd64`, `Standard_D4ads_v6`, integer `2`, and `1.36.5`. |
| `operator_ipv4_cidr` | Your stable public source IPv4 with suffix `/32`, as confirmed by the network administrator. The example `192.0.2.1/32` is for local planning only. |
| `network.vnet_cidr`, `network.node_cidr` | A new private VNet (example `10.80.0.0/16`) containing the node subnet (example `10.80.0.0/24`, prefix length at most 27). |
| `network.pod_cidr`, `network.service_cidr` | Private pod range (example `10.81.0.0/16`, prefix length at most 22) and service range (example `10.82.0.0/24`, prefix length 16–24). VNet, pod and service ranges must be mutually disjoint. Avoid `172.30.0.0/16`, `172.31.0.0/16` and conflicts with VPN, peering or on-premises routes. |
| `network.dns_service_ip` | A usable address inside the service range, after the first host address, e.g. `10.82.0.10`. |
| `operation_seconds`, `session_seconds`, `cleanup_seconds` | Integer limits for a command (60–3,600), the session from first create (900–14,400) and protected closeout time (300–3,600). The example uses 1,800, 7,200 and 1,200 respectively. The session must exceed operation plus cleanup. Choose times sufficient for the installation, both resets and removal. |

```bash
cd "$REPO"
read -r -p 'Stable public egress IPv4 including /32: ' egress_cidr
jq --arg root "$INSTALL_ROOT" --arg tenant "$tenant_id" --arg sub "$subscription_id" \
   --arg group "$admin_group_id" --arg ip "$egress_cidr" \
   '.private_root=$root | .tenant_id=$tenant | .subscription_id=$sub |
    .admin_group_id=$group | .operator_ipv4_cidr=$ip' "$sample" > "$CONFIG"
chmod 0600 "$CONFIG"
nano "$CONFIG"
test "$(stat -c %a "$CONFIG")" = 600
test "$(jq -r .private_root "$CONFIG")" = "$INSTALL_ROOT"
"$RUNTIME_PY" -IB scripts/portable/installation.py check --config "$CONFIG"
"$RUNTIME_PY" -IB scripts/portable/installation.py plan --config "$CONFIG" > "$OPERATOR_ROOT/plan.json"
jq '{worker:.config.node_vm_size,count:.config.node_count,region:.config.location,
     node_pool,network:.config.network,creation:.create_order}' "$OPERATOR_ROOT/plan.json"
```

Use your editor to enter the approved private ranges and limits from the table. Review the full private plan with the account owner. Confirm the new dedicated scope and subnet assignment match authorization. Preserve the exact config bytes from preflight through cleanup.

## 6. Preflight and create the installation

Run each phase individually from `$REPO` with `$RUNTIME_PY` in the authorized window. Preflight makes **read-only remote checks** and writes `$INSTALL_ROOT/installation.json` locally. It checks both group names are unused, client features, regional patch, unrestricted SKU and enough regional and SKU-family vCPU quota for two workers plus one surge (12 vCPUs).

```bash
cd "$REPO"
"$RUNTIME_PY" -IB scripts/portable/installation.py preflight --config "$CONFIG"
jq -e '.state == "preflight" and (.intents | length == 0)' "$INSTALL_ROOT/installation.json"
```

A successful preflight permits review. It cannot guarantee capacity, every permission or workload admission. With explicit creation authority, start within 30 minutes of preflight. The following **creates billable infrastructure**, records private ownership and starts the session deadline. `status` reads the remote inventory.

```bash
cd "$REPO"
"$RUNTIME_PY" -IB scripts/portable/installation.py create --config "$CONFIG"
"$RUNTIME_PY" -IB scripts/portable/installation.py status --config "$CONFIG"
```

If creation stops partway, keep the config and installation record and inspect [reconciliation](#reconciliation) before another mutation. Expect `state: created`, `power: Running`, `provisioning: Succeeded` and an empty `pending` object. The controller creates the RG, VNet/subnet, identity, subnet-scoped role assignment and AKS cluster. AKS creates its own ReadOnly-locked node resource group. The cluster uses Azure CNI Overlay/Cilium, a Standard Load Balancer, one outbound IPv4 and a public API restricted to the operator's /32. Keep these groups dedicated.

## 7. Verify the workers and install the pinned application

Verify the cluster and its system workloads before deploying ReliOps' application fixture. Use the same private account context, config, checkout root and runtime Python. `ready` performs remote reads, retrieves scoped **user** access into private local storage, validates the API identity and saves a private kubeconfig. `install` acquires the pinned Helm client, upstream chart and packaged dependencies, verifies the render and **creates Kubernetes objects**. Workers download the locked AMD64 images. See the [SocialNetwork chart and image pins](../infra/socialnetwork/README.md) and [historical worker configuration](../infra/azure/README.md).

```bash
cd "$REPO"
"$RUNTIME_PY" -IB scripts/portable/installation.py ready --config "$CONFIG"
jq -e '.state == "ready" and .ready_at != null' "$INSTALL_ROOT/installation.json"
"$RUNTIME_PY" -IB scripts/portable/installation.py install --config "$CONFIG"
"$RUNTIME_PY" -IB scripts/portable/installation.py export --config "$CONFIG"
jq -e '.state == "installed" and .application.ready_deployments == 27' "$INSTALL_ROOT/installation.json"
jq -e '.phase == "ready" and (.uids | length == 82) and .pending == null' "$INSTALL_ROOT/application-journal.json"
test -s "$INSTALL_ROOT/installation-evidence.json"
```

The readiness check requires two schedulable Ready workers at the exact patch and ready system Deployments and DaemonSets. After installation the journal binds the namespace and 81 application objects to their UIDs. `export` writes an allowlisted summary locally. Keep the detailed record, journal, kubeconfig, acquired application and evidence private. Installation proves rollout. Incident grades come from separate observations.

**Continue to [explore the installed environment](workshop/05-explore-the-environment.md) before running the incident.** Leave the cluster and application running and keep the Azure CLI session signed in. Carry forward the same `$REPO`, both Python environments, byte-identical `$CONFIG`, `$AZURE_CONFIG_DIR` and the entire `$INSTALL_ROOT` (including its kubeconfig and journals). The tour reads the existing installation. The [run chapter](LIVE_RUN.md) restores those paths in Bash. Complete its baseline, reset, paid incident and closeout within the installation window, then return here. **Stopping after setup?** Skip the run chapter and [remove the installation now](#remove-the-installation) while the original account and ownership records are available.

<a id="remove-the-installation"></a>

## 8. Remove the installation and verify absence

Complete any admitted run's [reset checks and closeout](LIVE_RUN.md#close-the-run) while the cluster still runs. Preserve its recorded outcome even if reset was incomplete. If you kept the setup shell open, its paths are ready. If you closed it, open Bash on the same operator and restore the paths below. Use the original values if you chose different directories during setup.

```bash
export REPO="$HOME/reliops-engineering" OPERATOR_ROOT="$HOME/reliops-operator"
export CONFIG="$OPERATOR_ROOT/installation-config.json" INSTALL_ROOT="$OPERATOR_ROOT/installation"
export AZURE_CONFIG_DIR="$OPERATOR_ROOT/azure-cli" RUNTIME_PY="$OPERATOR_ROOT/runtime/bin/python"
cd "$REPO"
test "$(git rev-parse HEAD)" = 7580dc8761e3ef41676266227df665b09c610b60 &&
  test -x "$RUNTIME_PY" && test -s "$CONFIG" && test -s "$INSTALL_ROOT/installation.json" &&
  printf 'Original checkout and installation files found\n'
```

Continue when you see `Original checkout and installation files found`. From `$REPO`, export the installation summary locally.

```bash
cd "$REPO"
"$RUNTIME_PY" -IB scripts/portable/installation.py export --config "$CONFIG"
cp "$INSTALL_ROOT/installation-evidence.json" "$OPERATOR_ROOT/pre-removal-summary.json"
```

If you must stop a stable installed cluster before removal, use the following **Azure mutation**, then the read-only status check. Stopping is terminal for this session. The network, IP and other resources can still incur charges. For immediate removal, continue directly to `remove`.

```bash
"$RUNTIME_PY" -IB scripts/portable/installation.py stop --config "$CONFIG"
"$RUNTIME_PY" -IB scripts/portable/installation.py status --config "$CONFIG"
```

A confirmed stop reports `stopped`, `Stopped` and `Succeeded`. The following **deletes** the dedicated owned resources, snapshots `before-removal.json` before deletion and retains the local evidence. Run the separate **remote read** and **local export** afterwards.

```bash
cd "$REPO"
"$RUNTIME_PY" -IB scripts/portable/installation.py remove --config "$CONFIG"
"$RUNTIME_PY" -IB scripts/portable/installation.py status --config "$CONFIG" |
  jq -e '.state == "removed" and .present == [] and .pending == {}'
"$RUNTIME_PY" -IB scripts/portable/installation.py export --config "$CONFIG"
jq -e '.state == "removed" and .pending == {}' "$INSTALL_ROOT/installation-evidence.json"
```

Both checks must print `true`. To confirm the two group names independently against Azure, use the saved IDs in the private record for **read-only** existence checks.

```bash
(
  record="$INSTALL_ROOT/installation.json"
  if ! subscription=$(jq -er '.subscription_id | strings |
      select(test("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$"))' "$CONFIG"); then
    printf 'Cannot read the saved subscription ID from %s\n' "$CONFIG" >&2
    exit 1
  fi

  failed=0
  for kind in group nodes; do
    if ! name=$(jq -er --arg sub "$subscription" --arg kind "$kind" '
        select(.subscription_id == $sub and .resource_ids.group != .resource_ids.nodes)
        | ("/subscriptions/" + $sub + "/resourceGroups/") as $prefix
        | .resource_ids[$kind] | strings | select(startswith($prefix)) | ltrimstr($prefix)
        | select(test("^[a-z0-9-]+$"))' "$record"); then
      printf 'Invalid saved resource group ID for %s in %s\n' "$kind" "$record" >&2
      exit 1
    fi

    if ! exists=$(az group exists --name "$name" --subscription "$subscription" --output json); then
      printf 'Azure read failed for %s\n' "$name" >&2
      failed=1
    elif ! jq -es '. == [false]' <<< "$exists" > /dev/null; then
      printf 'Absence unconfirmed for %s (expected one JSON false)\n' "$name" >&2
      failed=1
    fi
  done
  (( failed == 0 ))
) && printf 'Azure confirmed both resource groups are absent.\n'
```

Continue only when the final confirmation appears. A failed check names the affected group and leaves Bash open so you can inspect the saved record and Azure’s response. After independent confirmation and final export, sign out of the isolated Azure CLI profile if your work on this account is finished.

```bash
cd "$REPO"
test "$AZURE_CONFIG_DIR" = "$OPERATOR_ROOT/azure-cli"
az logout
```

The pre-existing Entra group and registrations belong to the account. Store the private records securely and review the actual Azure bill. Infrastructure removal does not establish that an incident's reset checks passed or change its grades. Continue with [local development](../CONTRIBUTING.md) for future work.

<a id="reconciliation"></a>

## If a phase stops

Preserve the original config, installation record and pending intents. Read `status` before further action. A preflight can be repeated on the same unused allocation. During creation an observed, uniquely owned object can be reconciled by `create`. A missing object after uncertain dispatch cannot be retried blindly. `ready` can recheck converging workers and `install` can resume its journal or verify an installed receipt. The original deadline and cleanup reserve still apply. A reboot ends admission of new work.

Removal verifies the saved ownership, managed group relationships and inventory. It snapshots the private state, deletes the verified cluster and owned assignment, identity and VNet, and deletes the primary group only when empty. AKS removes its own node group. After a timeout inspect Azure operation state and the controller's pending record. A request may still be active after the CLI exits. Never clear a pending entry, retag a resource or delete a group by name to force progress. Retained resources remain the operator's cleanup responsibility. [Installation controller](../scripts/portable/installation.py) · [Application installer](../scripts/portable/application.py) · [Dated examples of incomplete phases and reconciliation](VALIDATION.md#earlier-engineering-window)

<details>
<summary>Ownership records used during reconciliation</summary>

The local installation lock serializes controller operations. The saved configuration hash binds even whitespace. `installation.json` binds the source revision, application pins, operator identity, allocation nonce, intended and observed resource IDs, API binding and phase history. Preserve a secure backup. Losing this record prevents automatic adoption by name.

The installer binds the named `system` pool, the cluster UID and its managed node group to the underlying Azure objects. The AKS Machines API returns machine and VM instance IDs. The controller requires two distinct instances of one inventoried scale set. Only same-endpoint and same-pool pagination at the pinned API version is accepted. It also checks resource tags, the group's `managedBy`, scale set network interfaces, identities, outbound IP and load balancer frontend. Later removal compares the live inventory with the saved IDs. Extra, drifted or unverified resources block automatic removal. [AKS Machines API](https://learn.microsoft.com/rest/api/aks/machines/list?view=rest-aks-2026-03-01) · [AKS tags](https://learn.microsoft.com/azure/aks/use-tags) · [Node resource group lockdown](https://learn.microsoft.com/azure/aks/node-resource-group-lockdown)

`before-removal.json` is a private write-once snapshot whose digest is bound to the installation record. Resuming removal verifies that file. If a timed-out delete is later observed absent, the controller can reconcile it. A still-present pending delete requires inspection. A local timeout cannot cancel an Azure long-running operation. No background worker enforces the cleanup deadline.

</details>
