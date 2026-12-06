# Configuration and frozen inputs

For a first AKS installation, copy [azure-installation.example.json](examples/azure-installation.example.json) into your private operator directory. The [setup guide](../docs/AZURE_SETUP.md) explains each field and validates the copy locally before any cloud operation. A run ID and an installation record enroll the acceptance. The provider proposal is generated later against that run's freeze. There is no reusable approved config in this repository. [Initialize a run and prepare a proposal](../docs/LIVE_RUN.md)

For development, compare the [public gateway schemas](p3/public-schemas.json) and [example request](p3/request.example.json) with the [trusted binding schema](p3/trusted-binding.schema.json). The actor sees a bounded tool view. The gateway uses a separate trusted binding to identify permitted resources. Private credentials and account settings belong outside the checkout.

The [development configuration](m12/development-v1.json), [shared context](p5/common-context-v1.json) and versioned treatment profiles are research inputs. The portable acceptance selects its numeric fault, condition B and direct Responses request in the [run contract](../scripts/portable/run_contract.py) and [controller](../scripts/portable/run.py). Introduce new study or engineering contracts prospectively with their own validation.
