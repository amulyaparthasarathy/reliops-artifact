# Scripted example

The installed `reliops-example NEW_DIRECTORY` entry point runs three cases and writes a `result.json` per case. Follow the [offline walkthrough](../../../REPRODUCIBILITY.md) for installation, isolation and the expected grades.

The [case definitions](cli.py) order Service inspection, endpoint and backend observations, a TCP probe and an optional repair. They reuse the actor child, relay, gateway engine and journal. The [local environment](environment.py), scripted responses and [fixture checks](recovery.py) supply the synthetic boundaries. [Installed reader tests](../../../tests/final/test_reader.py)
