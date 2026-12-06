# Reproduce the frozen offline study

## Overview

Investigate an in-memory service in three scripted cases, then rebuild the published claim ledger, tables and figures from the frozen study inputs. The two activities share an installation and answer different questions.

```mermaid
flowchart LR
  A[Scripted responses] --> B[Actor and relay]
  B <--> C[Gateway and in-memory service]
  C --> D[Receipt journal and fixture checks]
  D --> E[Three graded examples]
  F[Published study inputs] --> G[Analysis and plotting scripts]
  G --> H[Ledger, tables and figures]
```

## Before you begin

| Requirement | What to prepare |
| --- | --- |
| Host | Ubuntu 24.04, native x86_64 or aarch64, CPython 3.12, and permission to create unprivileged user and network namespaces. Both architectures passed the [frozen release workflow](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47615951144). |
| Access | A normal Linux user with writable local disk. An administrator can install the host packages once. GitHub, Ubuntu package servers and the public Python Package Index must be reachable during preparation. No cloud account, credentials, Kubernetes cluster or paid inference is involved. |
| Inputs | The public Git tag supplies all study inputs. The reader lock supplies the dependency versions. The commands create a new directory under `/tmp` for the checkout, downloaded wheels, Python environment and results. Copy any results you want to keep to persistent storage. |

Use the **same Bash session** throughout. Keep this page open while working in the frozen checkout, whose own documentation predates this tutorial.

## 1. Prepare the host and test isolation

Confirm that the host can isolate an ordinary user's processes **before installing Python dependencies**. From any directory, using system Python, install any missing host packages using Ubuntu's package manager. [Ubuntu package installation](https://ubuntu.com/server/docs/how-to/software/package-management/)

```bash
sudo apt-get update
sudo apt-get install -y git bash ca-certificates python3.12 python3.12-venv \
  util-linux coreutils diffutils tar bubblewrap fontconfig
```

Run the following as your ordinary user. Expect Ubuntu 24.04, `x86_64` or `aarch64`, Python 3.12, tool paths, and `loopback only`. A successful namespace has only the local loopback interface.

```bash
cat /etc/os-release
uname -m
/usr/bin/python3.12 --version
/usr/bin/python3.12 -c 'import venv, ensurepip'
command -v git bash unshare sha256sum cmp tar bwrap
unshare -Urn /usr/bin/python3.12 -c 'import socket; assert [name for _, name in socket.if_nameindex()] == ["lo"]; print("loopback only")'
```

## 2. Clone and identify the frozen source

Fetch the public release into its own directory. Start anywhere in the same Bash session, without activating a virtual environment. `READER_WORK` is the absolute path for this run. `REPO` is its source subdirectory.

```bash
umask 077
READER_WORK=$(mktemp -d /tmp/reliops-reader.XXXXXXXX)
REPO="$READER_WORK/source"
git clone --branch v1.0.0 --single-branch \
  https://github.com/amulyaparthasarathy/reliops-artifact.git "$REPO"
cd "$REPO"
git switch --detach v1.0.0
git rev-parse HEAD 'HEAD^{tree}'
test "$(git rev-parse HEAD)" = 39be37d539518aefbcd0030358dedb59fe278550
test "$(git rev-parse 'HEAD^{tree}')" = 1db3da232dae8701e931d8c55a5c4925a14f3dfc
```

Both checks must exit zero. The first hash identifies the offline publication commit and the second its complete tree. Historical experiment runs have their own [executed source identities](PROVENANCE.md).

## 3. Install the reader

Build a private Python environment beside the checkout. From `$REPO`, use system Python to create it, then use its interpreter (`READER_PY`) for all package operations. Only the download command below needs the package index. The reader lock includes the runtime, plotting and build tools.

```bash
cd "$REPO"
/usr/bin/python3.12 -m venv "$READER_WORK/venv"
READER_PY="$READER_WORK/venv/bin/python"
"$READER_PY" -m pip download --index-url https://pypi.org/simple --only-binary=:all: \
  -d "$READER_WORK/wheels" -r requirements-reader.lock
"$READER_PY" -m pip install --no-index --find-links="$READER_WORK/wheels" -r requirements-reader.lock
"$READER_PY" -m pip install --no-index --no-deps --no-build-isolation .
"$READER_PY" -m pip check
test -x "$READER_WORK/venv/bin/reliops-example"
```

Expect `No broken requirements found.` and an installed `reliops-example` executable. The `wheels` directory can be reused on the same Python version and architecture for the clean-export check below.

## 4. Run the example and regenerate the study outputs

Run the reader from `$REPO`, passing the absolute virtual environment and a **new** output path. The script creates the output directory, runs the installed example outside the checkout, and starts each example, analysis and test process in a network namespace.

```bash
cd "$REPO"
bash scripts/verify-reader.sh "$READER_WORK/venv" "$READER_WORK/output"
```

The checkpoint is exit zero, eight checksum lines ending in `OK` and five passing test groups (50 tests). The example prints each delivered observation and both grades. To run just the example and analysis individually later, use fresh output names once per invocation.

```bash
cd "$REPO"
(cd "$READER_WORK" && unshare -Urn "$READER_WORK/venv/bin/reliops-example" "$READER_WORK/separate-example")
unshare -Urn "$READER_PY" -IB scripts/final/reproduce.py "$READER_WORK/separate-analysis"
(cd "$READER_WORK/separate-analysis" && sha256sum -c "$REPO/docs/final/READER_OUTPUTS.sha256")
```

## 5. Inspect the grades, counts and figures

Read the generated files using the reader Python. All paths in the table are relative to `$READER_WORK/output`.

| File | What to look for |
| --- | --- |
| `example/probe-before-repair/result.json` | Supported first repair, fixture recovered. The actor received the confirming probe before requesting repair. |
| `example/probe-after-repair/result.json` | Unsupported first repair, fixture recovered. The same probe arrived after the request. |
| `example/finish-without-repair/result.json` | No repair request, fixture did not recover. |
| `analysis/CLAIMS.csv` | 89 claims with units, denominators, source identity and interpretation limits. |
| `analysis/inspection.csv` | 24 inspection rows, one per episode across two separate 12-episode development cohorts. |
| `analysis/TABLES.md` | Rendered tables covering the six deterministic cycles, intervention delivery and exploratory inspection. |
| `analysis/panels/` | `system`, `original` and `documented`, each as SVG and PDF. The last two show the original and expanded-guidance cohorts. |
| `analysis/figures/` | `figure-input.json` and `matrix.svg`, `matrix.pdf`, `matrix.png` for the expanded-guidance matrix with measured intervals. |

```bash
cd "$REPO"
"$READER_PY" - "$READER_WORK/output" <<'PY'
import csv, json, sys
from pathlib import Path

out = Path(sys.argv[1])
for path in sorted((out / "example").glob("*/result.json")):
    result = json.loads(path.read_text())
    print(result["case"], result["first_request_support"]["classification"],
          result["recovery_fixture_grade"]["verified_recovery"])
for name, expected in [("CLAIMS.csv", 89), ("inspection.csv", 24)]:
    with (out / "analysis" / name).open(newline="") as source:
        count = sum(1 for row in csv.DictReader(source))
    print(name, count)
    assert count == expected
PY
```

Compare the three pairs printed with the table. **Support** asks what observations had been delivered before the first repair request. **Recovery** reports separate checks of application behavior and protected state. The example uses scripted model responses, synthetic usage, in-memory resources and authored application fixtures. Regenerating the study summaries uses published, sanitized records. Full regrading of the historical raw traces requires sealed evidence. [How to read an individual result](docs/REPRODUCTION_GUIDE.md)

## 6. Verify historical rendering and the clean export

Compare the rendering with the frozen historical files. From `$REPO`, in the same session, use the ordinary output from step 4. These shell checks require no additional Python environment.

```bash
cd "$REPO"
(cd "$READER_WORK/output/analysis" && sha256sum -c "$REPO/docs/final/FD3_OUTPUTS.sha256")
cmp docs/reviews/completion-matrix/figures/matrix.pdf "$READER_WORK/output/analysis/figures/matrix.pdf"
cmp docs/reviews/completion-matrix/figures/matrix.png "$READER_WORK/output/analysis/figures/matrix.png"
```

The ordinary eight checks cover three text/CSV files, plot input JSON and four SVGs. The historical manifest includes those eight plus four PDFs and one PNG. Expect thirteen `OK` lines and two silent successful byte comparisons. PDF and PNG byte identity depends on the rendering stack. [Validation environments](docs/VALIDATION.md#observed-outcomes)

For the strongest check, start the release harness from `$REPO`. It exports the named commit with Git, mounts the export and wheels in a fresh bubblewrap filesystem with an empty home, creates a second virtual environment and runs with loopback only.

```bash
cd "$REPO"
bash reproducibility/verify-export.sh "$(git rev-parse HEAD)" "$READER_WORK/wheels" "$READER_WORK/clean-export"
```

Exit zero confirms the ordinary reader, six input-integrity rejection tests, the thirteen historical checks and both byte comparisons. The isolated outputs are under `$READER_WORK/clean-export/results`. [Harness source](reproducibility/verify-export.sh)

## Clean up and continue

Copy any results you want to retain, then remove the disposable reader directory. Run from outside that directory in the same Bash session. This removes the clone, both environments, wheels and generated outputs.

```bash
cd /tmp
[[ "$READER_WORK" == /tmp/reliops-reader.???????? ]] && rm -r -- "$READER_WORK"
test ! -e "$READER_WORK"
```

For a missing `ensurepip`, install Ubuntu's `python3.12-venv` in step 1. For a failed namespace check or a different architecture, use a supported host that permits the preflight. The [native reader workflow](.github/workflows/offline-reader.yml) records the runner setup. To continue with your own code, follow the [contributor workflow](CONTRIBUTING.md). For a dedicated cloud installation, start a **separate engineering checkout** using the [AKS setup guide](docs/AZURE_SETUP.md).
