# Azure installation design

The [installation example](../../configs/examples/azure-installation.example.json) leaves account, location, ownership, network and machine choices for the operator. It is a design record. The creation script, bound environment configuration and dated validation of the original installation stay in the canonical archive.

The [setup guide](../../docs/AZURE_SETUP.md) describes ownership checks, network separation, planned cleanup and evidence needed for a new installation. The installed example and reader run on Linux without Azure.

## Historical profile

The research environment used Azure East US and two Standard_D4ads_v6 Linux AMD64 workers with four vCPUs and 16 GiB of memory each. It used Kubernetes 1.36.5, Ubuntu 24.04 with ephemeral OS disks, Azure CNI Overlay with Cilium, a restricted public API and Entra authentication with Kubernetes RBAC. These are historical methodological settings. Azure portability and fresh deployment remain unvalidated.
