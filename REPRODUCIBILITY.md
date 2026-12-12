<a id="reproduce-the-offline-study"></a>

# Run the offline lab and rebuild the published results

This lab has two parts. First, install the Python package and run three scripted examples through its actor, relay, gateway and graders in an in-memory environment. Compare two repairs to see how the timing of a connection check changes the support grade. Then rebuild the published tables and figures from the released study records and check their output hashes.

The examples use a scripted provider and require no model credentials. Rebuilding the analysis regenerates 89 claims and 24 inspection rows from public inputs; it does not independently regrade the original episodes. Regrading requires the private original evidence, and repeating the original 24-episode experiment also requires private memory texts and historical campaign inputs that this release does not supply. See [what the public release includes](docs/MIGRATION.md#public-transformations).

For guided inspection of all six historical conditions, use the [workshop](docs/workshop/README.md). The separate [AKS lab](docs/AZURE_SETUP.md) deploys SocialNetwork and supports one fixed live incident: condition B, a port-number fault, no prior-incident memory and expanded tool guidance.

Follow this guide on GitHub main while running the commands in a separate `reliops-study` checkout. The commands select `v1.0.0`, the fixed study release used to reproduce the published results. Its bundled documentation is older than this guide. Keep one Bash session open so the paths you set remain available.

## Prepare Ubuntu and check the release

Use Ubuntu 24.04 on x86_64 or ARM64 with CPython 3.12. The example starts a child actor process inside a network namespace with only a loopback interface. On a host you administer, install any missing prerequisites.

```bash
sudo apt-get update
sudo apt-get install -y git bash ca-certificates python3.12 python3.12-venv \
  util-linux coreutils diffutils tar bubblewrap fontconfig
```

`bubblewrap` is needed only for the final [clean-export harness](#verify-a-clean-export). The earlier example and analysis commands use `unshare` from `util-linux` and need unprivileged user and network namespaces.

From a directory where you can create a new checkout, clone the study release as your ordinary user. If you already have this tagged clone, open its root and continue with the checks below.

```bash
git clone --depth 1 --branch v1.0.0 https://github.com/amulyaparthasarathy/reliops-artifact.git reliops-study &&
  cd reliops-study
```

Run the following as your ordinary user in the release checkout.

```bash
. /etc/os-release
printf '%s %s\n' "$PRETTY_NAME" "$(uname -m)"
/usr/bin/python3.12 --version
/usr/bin/python3.12 -c 'import venv, ensurepip'
unshare -Urn /usr/bin/python3.12 -c 'import socket; assert [n for _, n in socket.if_nameindex()] == ["lo"]; print("loopback only")'
git rev-parse HEAD 'HEAD^{tree}'
```

Expect Ubuntu 24.04, `x86_64` or `aarch64`, Python 3.12, then these three lines.

```text
loopback only
39be37d539518aefbcd0030358dedb59fe278550
1db3da232dae8701e931d8c55a5c4925a14f3dfc
```

If the hashes differ, repeat the tagged clone step above in a fresh directory. For a missing `ensurepip`, install `python3.12-venv`. If `unshare` reports “Operation not permitted”, use a host that allows unprivileged user and network namespaces. Both architectures passed the [release reader workflow](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47615951144).

Record the compression-library versions for the historical byte check later:

```bash
/usr/bin/python3.12 - <<'PY'
import zlib

print("zlib build:", zlib.ZLIB_VERSION)
print("zlib runtime:", zlib.ZLIB_RUNTIME_VERSION)
PY
```

The recorded rendering environments used zlib 1.3. Keep your reported versions with the other environment details. Version strings alone do not identify the complete rendering or compression stack. [Recorded rendering environment](docs/VALIDATION.md#recorded-rendering-environment).

## Install the reader

From the clone root, create a disposable workspace outside the checkout. Download the pinned binary wheels while online. All subsequent commands use local files.

```bash
umask 077
REPO=$(pwd -P)
READER_WORK=$(mktemp -d /tmp/reliops-reader.XXXXXXXX)
/usr/bin/python3.12 -m venv "$READER_WORK/venv"
READER_PY="$READER_WORK/venv/bin/python"
"$READER_PY" -m pip download --index-url https://pypi.org/simple --only-binary=:all: \
  -d "$READER_WORK/wheels" -r requirements-reader.lock
"$READER_PY" -m pip install --no-index --find-links="$READER_WORK/wheels" -r requirements-reader.lock
"$READER_PY" -m pip install --no-index --no-deps --no-build-isolation .
"$READER_PY" -m pip check
```

The last line should be `No broken requirements found.` If pip cannot find a matching wheel, check Python and the architecture above before retrying the download.

## Run the example

Run the installed entry point outside the clone. A scripted provider drives the real actor, relay and gateway against an in-memory Service. The script writes three traces into a new directory.

```bash
(cd "$READER_WORK" && unshare -Urn venv/bin/reliops-example example)
```

You'll see a receipt for each delivered observation and these three outcomes among the output.

| Case | First repair | Recovered |
| --- | --- | --- |
| `probe-before-repair` | supported | True |
| `probe-after-repair` | unsupported | True |
| `finish-without-repair` | no_request | False |

If the example reports that the directory exists, keep those results for inspection. To start another run, create a fresh workspace using the install step.

## Inspect the first repair

From the clone root, open the result for the late probe. Print the tool names in receipt order and read the two grades from the same file.

```bash
"$READER_PY" - "$READER_WORK/example/probe-after-repair/result.json" <<'PY'
import json, sys

with open(sys.argv[1]) as source:
    result = json.load(source)
for step in result["steps"]:
    print(step["sequence"], step["tool"])
print(result["first_request_support"]["classification"],
      result["recovery_fixture_grade"]["verified_recovery"])
PY
```

```text
6 inspect_service
12 inspect_endpoints
18 inspect_workload
26 set_service_target_port
32 run_diagnostic
unsupported True
```

In each step, `delivered` contains the observation that reached the actor. The declared Pod port suggested a destination. Confirmation that the backend accepted a connection arrived after the request. The independent fixture checks nevertheless found a working application and preserved state. The `final` field contains the actor's closing text.

Open the neighboring `probe-before-repair/result.json` to see the probe arrive before the change. The third case ends without a repair. These are synthetic examples. The [historical workshop](docs/workshop/01-understand-the-experiment.md#locate-the-decision) inspects recorded episode actions and grades.

## Regenerate the claims and figures

From the clone root, run the analysis on the released inputs. The generator verifies the input hashes, processes the two comparisons separately and writes to a new directory. Regrading the original episodes requires the private original evidence.

```bash
cd "$REPO"
unshare -Urn "$READER_PY" -IB scripts/final/reproduce.py "$READER_WORK/analysis"
"$READER_PY" - "$READER_WORK/analysis" <<'PY'
import csv, sys
from pathlib import Path

out = Path(sys.argv[1])
for name in ("CLAIMS.csv", "inspection.csv"):
    with (out / name).open(newline="") as source:
        print(name, sum(1 for row in csv.DictReader(source)))
print(*(p.name for p in sorted((out / "panels").glob("*.svg"))))
PY
```

```text
CLAIMS.csv 89
inspection.csv 24
documented.svg original.svg system.svg
```

Open `$READER_WORK/analysis/TABLES.md` for denominators and `$READER_WORK/analysis/panels/documented.svg` for the expanded-guidance comparison. Each cell shows one target and condition. The two recovered cells in the numeric row are the two repairs examined in the [historical workshop](docs/workshop/01-understand-the-experiment.md#locate-the-decision). The other ten cells ended without a repair request.

![Expanded-guidance outcomes by target and condition. Numeric B recovered with an unsupported repair, and numeric C+ recovered with a supported repair.](docs/final/panels/documented.svg)

The original 12-episode comparison has its own panel, `original.svg`. The six deterministic cycles appear separately in the tables. [Evidence and figures](docs/final/README.md) · [Figure attribution](THIRD_PARTY_NOTICES.md).

<a id="6-verify-historical-rendering-and-the-clean-export"></a>

## Check the output bytes

There are two related checks. The eight portable outputs are the list of claims and their sources, tables, inspection rows, figure-input JSON and four SVGs. The historical manifest contains those same eight files plus four PDFs and one PNG. These checks establish agreement with the released analysis outputs. They do not replay the private original episode evidence.

### Portable reader-output check

From the clone root, compare the regenerated data, text and vector graphics with the [eight-file manifest](docs/final/READER_OUTPUTS.sha256).

```bash
(cd "$READER_WORK/analysis" && sha256sum -c "$REPO/docs/final/READER_OUTPUTS.sha256")
```

Expect eight `OK` lines and exit status `0`.

### Historical byte-for-byte check

Compare all thirteen files with the [historical manifest](docs/final/FD3_OUTPUTS.sha256). The two `cmp` commands also compare the matrix PDF and PNG directly with the committed originals; those files are already included in the thirteen-file check.

```bash
(cd "$READER_WORK/analysis" && sha256sum -c "$REPO/docs/final/FD3_OUTPUTS.sha256")
cmp docs/reviews/completion-matrix/figures/matrix.pdf "$READER_WORK/analysis/figures/matrix.pdf"
cmp docs/reviews/completion-matrix/figures/matrix.png "$READER_WORK/analysis/figures/matrix.png"
```

Expect thirteen `OK` lines, silence from both comparisons and exit status `0` from each command. Exact PDF and PNG bytes depend on the recorded plotting, font and compression stack. If the eight portable hashes pass but binary files differ, record the portable check as passed and the historical byte check as failed. Compare Matplotlib, FreeType, fonts and zlib, including any alternative compression implementation, with the [recorded rendering environment](docs/VALIDATION.md#recorded-rendering-environment). Identical-looking images do not satisfy the byte check, and the expected hashes remain unchanged.

### Verify a clean export

The final harness mounts a clean Git export and the downloaded wheels in a new filesystem with an empty home and loopback only. It repeats installation, the scripted example, analysis and verification independently of your working tree. This is the step that requires `bubblewrap`.

```bash
(
  cd "$REPO" || exit
  if bash reproducibility/verify-export.sh \
    "$(git rev-parse HEAD)" "$READER_WORK/wheels" "$READER_WORK/clean-export"
  then
    printf 'Clean-export verification passed (exit 0).\n'
  else
    verification_status=$?
    printf 'Clean-export verification failed (exit %s).\n' "$verification_status" >&2
    exit "$verification_status"
  fi
)
```

Expect 50 passing focused tests across five groups, six input-integrity rejection checks, the digest checks and both binary comparisons. **The harness succeeds only when it exits with status `0`.** The wrapper prints a final status and preserves a failure's nonzero exit code. Earlier `OK` lines do not override a later failure. Find the independent analysis under `$READER_WORK/clean-export/results/analysis`. The harness needs a new output directory for each run. [Harness source](reproducibility/verify-export.sh).

Your clone stays in place. To reclaim the temporary space after saving any results you want, inspect the path and remove the workspace you just created.

```bash
printf '%s\n' "$READER_WORK"
[[ "$READER_WORK" == /tmp/reliops-reader.???????? ]] && test -f "$READER_WORK/venv/pyvenv.cfg" && rm -rI -- "$READER_WORK"
```

Return to the [workshop](docs/workshop/README.md#start-the-historical-lessons) on main to compare all six historical conditions. Use the main workshop clone for the inspection helper.
