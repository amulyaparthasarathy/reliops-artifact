# Script entry points

Run these commands from the public checkout with the environment specified by the linked guide. For a first run, pick the entry point that matches the result you want.

| Entry point | Inputs and output |
| --- | --- |
| [verify-reader.sh](verify-reader.sh) | Installed reader environment and a new external output directory → scripted examples, study analysis, eight hash checks and focused tests. [Clone-to-results guide](../REPRODUCIBILITY.md) |
| [final/reproduce.py](final/reproduce.py) | Authenticates the released study inputs and generates the claim ledger, inspection rows, tables and figures in a new directory. The [panel renderer](final/report_figures.py) draws the two cohort panels and the system diagram. |
| [portable/installation.py](portable/installation.py) | Validates an operator config locally with `check` and `plan`. The separately invoked lifecycle operations bind an account, application and removal record to one dedicated installation. [AKS setup](../docs/AZURE_SETUP.md) |
| [portable/run.py](portable/run.py) | Uses the installed application's record to freeze one run, stage five roles, control admissions, grade incidents and record closeout. [First acceptance](../docs/LIVE_RUN.md) |
| [portable/propose.py](portable/propose.py) | Takes a freeze via the installation and run ID, a private pricing snapshot and a new output filename. Writes an unapproved draft. |
| [portable/verify-export.sh](portable/verify-export.sh) | Takes a committed revision, two wheelhouses, prepared public fixture JSON and a new external directory. Runs the staged roles and tests on native x86_64 or ARM64 with simulated transports. [Developer commands](../CONTRIBUTING.md) |

The portable controller reuses project code from the research implementation, including the [role builder](p3/stage_runtime.py). The numbered research directories and `shared_a/` preserve earlier qualification, playbooks and campaign controllers. Their budgets, admissions and historical commands apply to their original executions. Use the portable entry points above for new work. [Executed-source map](../PROVENANCE.md)
