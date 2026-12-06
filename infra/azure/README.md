# Dedicated Azure installation

Use the [operator guide](../../docs/AZURE_SETUP.md), [configuration](../../configs/examples/azure-installation.example.json), and [controller](../../scripts/portable/installation.py). `check` and `plan` are offline; the other Azure lifecycle phases are separately invoked. This path starts from new, dedicated resource groups. It does not discover, adopt, or clean up the original installation. A plan is not operational authority.

The historical environment used East US, two Standard_D4ads_v6 Linux AMD64 workers (four vCPUs / 16 GiB each), Kubernetes 1.36.5, Ubuntu 24.04 ephemeral OS disks, Azure CNI Overlay with Cilium, restricted public API and Entra authentication with Kubernetes RBAC. The new implementation limits its first worker/Kubernetes profile to that evidence but changes network and ownership provisioning. It has not been live-validated on Azure. The offline example and reader do not use this route.
