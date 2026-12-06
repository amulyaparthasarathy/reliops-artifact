# Plan for a fresh Azure installation

The [configuration example](../configs/examples/azure-installation.example.json) describes operator choices for a new installation. The original infrastructure bindings and creation program are in the private canonical archive. This design has no live validation.

## Outcome

A successful installation should produce:

- A dedicated, identifiable AKS environment in the operator's own account.
- A verified application fixture built from pinned inputs.
- Private operator credentials separated from the agent runtime.
- A manifest of created resources and their ownership.
- A record of the exact versions, image digests and checks performed.
- A clear stop and removal procedure.

Provisioning a cluster is only the first part of live reproducibility. The [live run guide](LIVE_RUN.md) describes how a new experiment should be initialized and checked.

## 1. Select the environment profile

Select a region, machine type, architecture, capacity and Kubernetes version for the new account. Record them in a new profile.

The local operator environment is separate. The historical full staging route used Linux ARM64 and Python 3.12. A public release should state which local architectures were actually tested. It should not imply native Windows or macOS support from the presence of Python files.

## 2. Check account, permissions and capacity

The operator selects the subscription and tenant deliberately. The implementation should compare the active identity and account with that selection before a mutation.

Validate permission to create the intended resources and assign the required scoped roles. An Entra administrator group should be provided or separately created through an explicitly documented prerequisite. Do not silently broaden permissions after a failure.

Allow for steady-state and surge capacity in both regional and machine-family quotas.

Record policy restrictions and locks that affect the proposed resources. Keep account identifiers and raw identity output in private installation records.

## 3. Choose dedicated resources and addresses

The recommended default is a new project resource group and VNet. Choose nonoverlapping node, Pod and Service ranges after considering the operator's connected networks.

The generated installation manifest should identify:

| Information | Purpose |
| --- | --- |
| Installation ID | Distinguish this environment from every other installation |
| Subscription and tenant | Bind operations to the intended account |
| Resource IDs and ownership tags | Verify exact targets before changes or cleanup |
| Newly created versus reused resources | Define deletion boundaries |
| Cluster and network settings | Detect unexpected drift |
| Source release and profile version | Connect setup to the published procedure |

A shared-VNet installation needs an additional ownership and dependency review. A public tool must not delete shared infrastructure during cleanup.

## 4. Establish access and credential handling

The operator keeps Azure sign-in state and a dedicated administrative kubeconfig outside the checkout. The model provider key belongs only to the isolated provider worker. The gateway receives only its scoped connection and capability files.

Use a verified API access route and a restricted allowlist. Do not resolve connectivity failures by opening access to the whole internet or placing administrator credentials in the agent runtime.

The installation record may identify credential locations, but it must not contain key values, tokens, private keys or certificate secrets. Such records remain private even when they contain no literal password.

## 5. Review cost and session limits

Prepare a current estimate for:

- Active worker time, including startup, validation and shutdown.
- Retained load balancer and public IP resources.
- Any storage, transfer or registry resources actually selected.
- Model calls, if a later live experiment is in scope.
- A clearly identified allowance for uncertainty.

Historical prices and budgets are reference material. They are not a quote for a new account or a hard spending limit.

Choose the intended session limits and closeout behavior before starting. A cluster stop can leave billable resources. A spending estimate does not implement an automatic shutdown.

## 6. Create and verify the cluster

The future provisioner should inspect collisions and partial setup before writing. An existing resource must not be adopted solely because its name matches.

After creation, verify the resulting resource IDs, identity assignments, API access policy, node pool, OS/disk mode, network plugin and dataplane, and selected versions.

Then verify Kubernetes readiness. A completed Azure operation is not sufficient evidence that the workers, networking and system workloads are ready.

Retain failures and partial-resource inventories. The implementation should not erase diagnostic evidence or delete unrelated resources to make a retry pass.

## 7. Prepare and install the application

Follow the [application guide](../infra/socialnetwork/README.md). Preserve the source and image pins, reviewed patch and chart values.

Verify source acquisition, image platform compatibility, registry acquisition, workload health and actual application behavior. Initialize synthetic data and save its baseline off-cluster.

Document which operations depend on external downloads. Dependency acquisition and later network-disabled checks are distinct stages.

## 8. Verify the trusted and evaluated runtimes

Stage the operator/controller, gateway, provider worker and actor with their required inputs. Inspect the actual staged content and permissions.

Test that the actor cannot read the repository, administrative credentials, hidden fault definitions or grader inputs. Exercise the allowed tool path and real denial behavior. Do not treat directory names or a manifest alone as proof of isolation.

Use deterministic development cases before paid model execution. Verify recovery scoring, first-repair support, protected data, reset and denial of old access.

## 9. Record acceptance honestly

A new installation record should state:

- The public source revision used.
- The exact platform and dependency versions.
- The selected Azure profile and resulting resource settings.
- The commands actually run after implementation.
- The outputs and checks that passed or failed.
- Any untested steps or environmental differences.
- The final observed resource state.

Do not reuse historical test counts as new results. Do not describe an offline syntax or mocked test as fresh cloud acceptance.

## 10. Stop or remove the installation

Before closeout, copy required evidence out of disposable cluster storage. Revoke temporary access and verify the final fixture or cleanup state required by the experiment.

For a stop, verify the resulting cluster state and inventory retained resources. For removal, compare every target against the installation's ownership manifest, preserve declared evidence, delete only owned resources, and verify what remains.

A dedicated resource group simplifies this process but does not eliminate the need to inspect dependencies. Any reused VNet, administrator group or external resource must stay outside automatic removal.

The destination validation exercised only the offline reader. Fresh-account provisioning and cleanup remain pending.

## Reference and scope

The original [Azure guide](https://github.com/amulyaparthasarathy/reliops/blob/fd5d5de3b7dcc5c79779821a53e650448c4bfbe0/infra/azure/README.md) and [getting-started guide](https://github.com/amulyaparthasarathy/reliops/blob/fd5d5de3b7dcc5c79779821a53e650448c4bfbe0/docs/getting-started.md) distinguish historical deployment from untested fresh provisioning. This document proposes a portable successor. It does not change the original research protocol, outcomes or evidence.
