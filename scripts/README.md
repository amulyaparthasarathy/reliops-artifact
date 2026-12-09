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

The portable controller reuses project code from the research implementation, including the [role builder](p3/stage_runtime.py). Historical directories preserve qualification, playbooks and campaign controllers. Their budgets, admissions and commands belong to their original executions, and some require private inputs that the public release does not distribute. The reader and portable entry points above provide the documented public workflows. [Executed-source map](../PROVENANCE.md)

## Directory map

| Directory | Purpose | How a public reader uses it |
| --- | --- | --- |
| [final/](final/) | Generates the published claims, tables, inspection rows and figures. | Run through the offline lab after installing its locked environment. |
| [portable/](portable/) | Current installation, run initialization, role staging and acceptance workflow. | Follow the contributor or AKS/live guide, each at its specified revision. |
| [p3/](p3/) | Role staging, restricted tool access, resource bindings and isolation probes. | Inspect the implementation reused by the portable controller. |
| [p4/](p4/) | Historical incident-cycle controller, fixture checks, reset and admission. | Inspect the laboratory foundation and its recorded predicates. |
| [p5/](p5/) | Development controllers, lifecycle checks and versioned campaign qualification. | Trace the historical controls used by later comparisons. |
| [p6/](p6/README.md) | Historical model-agent and provider operation. | Inspect the earlier integration and its private-input requirements. |
| [p7/](p7/) | Earlier no-memory evidence-instruction comparison and admission. | Trace the historical protocol without adding its episodes to the main cohorts. |
| [shared_a/](shared_a/) | Earlier no-memory, no-evidence-instruction agent path. | Inspect shared model and incident integration. |
| [m1/](m1/) | Deterministic diagnostic playbook baseline. | Inspect the playbook underlying the six admitted scripted cycles. |
| [m12/](m12/) | Shared M1/M2 lifecycle, fixture and evidence code. | Trace common infrastructure rather than a separate result population. |
| [m2/](m2/README.md) | Six-condition comparison controllers, exported analysis and plotting. | Inspect cohort construction and released analysis. The final generator is the public regeneration route. |
| [inference/](inference/) | Provider compatibility and offline staging checks. | Inspect engineering qualification code, separate from the study outcomes. |

The [glossary](../docs/GLOSSARY.md) explains M1, M2, M2-DOC, P3 to P7, FD-3, D1 and terms such as admission, lane and retirement. These names identify historical work and reusable components, not a sequence of installation steps.
