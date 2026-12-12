# Develop and test the ReliOps Python components locally

Use this guide to install ReliOps, inspect a repair trace and test changes to its Python components on your computer. The offline example runs the actor, relay, gateway and graders with a scripted provider and an in-memory environment. The integration suite stages five roles and simulates responses from Azure, Kubernetes, the application and the model provider. Neither exercise starts SocialNetwork containers.

Use native Linux x86_64 or ARM64 for local development and operator preparation. Earlier releases supplied provider wheel hashes and integration evidence only for ARM64. The [AKS walkthrough](docs/AZURE_SETUP.md) uses the ARM64 operator and two AMD64 application workers from the recorded December 6 live validation. Live execution from an x86_64 operator and a complete local Kubernetes/SocialNetwork deployment both remain unvalidated. [Validation by workflow](docs/VALIDATION.md#what-each-workflow-validates)

```mermaid
flowchart LR
    Branch[Working checkout] --> Wheel[Installed runtime]
    Wheel --> Focused[Focused tests and scripted example]
    Commit[Committed Git tree] --> Export[Isolated portable harness]
    Inputs[Pinned chart, Helm and two wheelhouses] --> Export
    Export --> Roles[Staged roles and simulated transports]
```

## Before you begin

Use Bash on Ubuntu 24.04 with CPython 3.12 and working unprivileged user/network namespaces. The native reader and simulated integration jobs cover both x86_64 and aarch64 (ARM64). Use the system interpreter for your host architecture. Public access to GitHub and Python wheels is needed for setup. The integration preparation also downloads pinned Helm and application sources. All exercises below run without cloud accounts, kubeconfig, API keys or paid inference.

## 1. Check the host and create a branch

Start in your home directory in one Bash session. The package installation below uses Ubuntu's system Python and a fresh virtual environment. Use the package command on a development host you administer.

```bash
cd "$HOME"
sudo apt-get update
sudo apt-get install -y git bash python3.12-venv util-linux iproute2 bubblewrap jq openssl curl ca-certificates tar gzip coreutils
/usr/bin/python3.12 --version
uname -m
unshare -Urn bash -ec 'ip link set lo up; test "$(ip -o link show | wc -l)" -eq 1; ip -br link'
```

Expect Python 3.12 and only the loopback interface in the namespace. If the namespace command fails, use a host that permits the required namespaces. The reader CI includes the scoped AppArmor setup for its disposable runner. [Reader workflow](.github/workflows/offline-reader.yml)

Keep this guide open on GitHub **main** while using the tested checkout in your terminal. Clone into a new directory under `$HOME/src` and branch from the revision tested on both host architectures. For ongoing development you can substitute a later `origin/main` that contains this revision. The [README's activity guide](README.md#start-here) links to the separate instructions for the study release, live lab and contributor workflow.

```bash
mkdir -p "$HOME/src" &&
  DEV_CHECKOUT=$(mktemp -d "$HOME/src/reliops-artifact.XXXXXXXX") &&
  git clone https://github.com/amulyaparthasarathy/reliops-artifact.git "$DEV_CHECKOUT" &&
  cd "$DEV_CHECKOUT" &&
  git switch -c dev/local-workflow 8645fd3af718512dea6f523cc97aee38beb30d03 &&
  pwd && git rev-parse HEAD && git status --short --branch
```

Save the printed checkout path and commit so you can return to your branch. Expect the new branch and a clean working tree. The frozen offline instructions select a different revision. [Rebuild the published results](REPRODUCIBILITY.md)

## 2. Install the Python runtime

From the checkout root, create an external workspace, download the runtime and build dependencies, and install the project from your branch. Keep this shell open for the following steps.

```bash
umask 077
DEV_ROOT=$(mktemp -d /tmp/reliops-dev.XXXXXXXX)
DEV_REPO=$(pwd -P)
/usr/bin/python3.12 -m venv "$DEV_ROOT/runtime"
DEV_PY="$DEV_ROOT/runtime/bin/python"
"$DEV_PY" -m pip download --index-url https://pypi.org/simple --only-binary=:all: -d "$DEV_ROOT/runtime-wheels" -r requirements-p3.lock
"$DEV_PY" -m pip install --no-index --find-links="$DEV_ROOT/runtime-wheels" -r requirements-p3.lock
"$DEV_PY" -m pip install --no-index --no-deps --no-build-isolation .
"$DEV_PY" -m pip check
"$DEV_PY" -IB -c 'from reliops.gateway.engine import Engine; print(Engine.__name__)'
```

Expect `No broken requirements found.` and `Engine`. After changing code under `src/`, repeat the project installation before testing. Isolated Python imports the installed package. Source scripts and tests run from the checkout.

## 3. Run a first local test

From the checkout root, run the single scoring test that asks whether a successful guess was supported at the time. The fixture requests the repair before supplying the evidence. [Test and its two assertions](tests/p4/test_scoring.py#L17-L20) · [Support grader](src/reliops/evaluation/p4_support.py).

```bash
cd "$DEV_REPO"
unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/p4 -p test_scoring.py -k test_unsupported_guess_recovers_T17 -v
```

Look for this test name and a final `OK`.

```text
test_unsupported_guess_recovers_T17 (test_scoring.Scoring.test_unsupported_guess_recovers_T17) ... ok
```

The first assertion checks that the recorded events grade as `unsupported`. The second checks that the recovery fixture returns `verified_recovery=True`. A change that credits a lucky guess can fail the first assertion even if posting works. When editing the scorer, run the entire file next.

```bash
unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/p4 -p test_scoring.py -v
```

At the reviewed main revision this runs 30 tests. If an edit to the installed package seems to have no effect, reinstall it from the checkout using the last install command in step 2 before retrying.

For a short traced example in the same environment, run the installed entry point outside the checkout. Use a new output name each time.

```bash
(cd "$DEV_ROOT" && unshare -Urn runtime/bin/reliops-example example)
jq '{case, support: .first_request_support.classification, recovered: .recovery_fixture_grade.verified_recovery}' \
  "$DEV_ROOT/example/probe-after-repair/result.json"
```

Expect `probe-after-repair`, `unsupported`, and `true`. In that case the scripted provider returns an `inspect_service` call for `svc`, which the relay accepts. The gateway returns a bounded observation. The actor acknowledges its observation ID, occurrence and digest. The gateway confirms the receipt before the relay records delivery. The later repair changes the Service destination, but the positive TCP result arrives too late to justify it. Follow the [scripted calls](src/reliops/example/cli.py), [relay exchange](src/reliops/agent/relay.py), [gateway journal](src/reliops/gateway/journal.py) and [first-repair grader](src/reliops/evaluation/p4_support.py).

## 4. Select checks for your change

Stay in `$DEV_REPO` and use `$DEV_PY`. The [test map](tests/README.md) explains the fixtures.

| Area | Check to run |
| --- | --- |
| Reader, packaging, research analysis or figures | Follow the [reader workflow](REPRODUCIBILITY.md) with the reader lock (plotting dependencies included). For regression testing your change, select your branch commit in the clean-export harness. To rebuild the frozen release outputs, use the documented release tag. |
| Gateway, graded receipts or recovery | Run the scoring suite above and `unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/m12 -p test_recovery.py -v`. |
| Memory pairing or cohort comparisons | Run `unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/p7 -p test_memory_delivery.py -v`. Use the reader environment for the comparison suite in the reader workflow. |
| Installation and account/ownership checks | Run `unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/portable -p test_installation.py -v`. The test supplies the external transport. |
| Enrollment, provider admission or interrupted operations | Run `unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/portable -p test_run.py -v`. Also run the portable harness for changes affecting runtime, fixture, provider or controller integration. |
| Documentation and local links | Run `python3 scripts/check_scaffold.py` and follow the changed instructions in a new checkout. The scaffold check covers structure and file links only. |

## 5. Run integration tests with simulated services

From the same checkout and development environment, prepare the public inputs for the disconnected integration harness. The first block needs network access. Use a clean, **committed** candidate. The harness archives the named Git commit and excludes working-tree edits.

```bash
cd "$DEV_REPO"
PROVIDER_LOCK=$("$DEV_PY" -IB scripts/portable/operator_host.py) || exit 1
test -z "$(git status --porcelain)"
CHECK_SHA=$(git rev-parse HEAD)
"$DEV_PY" -m pip download --index-url https://pypi.org/simple --only-binary=:all: --require-hashes \
  -d "$DEV_ROOT/provider-wheels" -r "$PROVIDER_LOCK"
"$DEV_PY" -IB scripts/portable/application.py "$DEV_ROOT/fixture" > "$DEV_ROOT/prepared.json"
jq -e '.chart_sha256 and .rendered_sha256 and .helm_sha256' "$DEV_ROOT/prepared.json"
```

Expect `true`. The JSON points to the pinned chart and Helm binary in the external fixture directory. Keep those files together. Execute the harness with the same runtime wheelhouse from step 2 and a **new** external output path.

```bash
bash scripts/portable/verify-export.sh "$CHECK_SHA" "$DEV_ROOT/runtime-wheels" \
  "$DEV_ROOT/provider-wheels" "$DEV_ROOT/prepared.json" "$DEV_ROOT/portable"
```

Check the printed commit, host architecture, runtime and provider lock hashes, two dependency checks and final unittest `OK`. At the pinned revision, expect 30 scoring, seven recovery and two memory tests, followed by 53 simulated integration tests. The two pip install reports in `$DEV_ROOT/portable` identify the wheel files and SHA-256 hashes actually installed. The harness creates separate runtime and provider environments, runs in a clean export with only loopback, and stages five role-specific runtimes. Simulated Azure, Kubernetes/application and provider transports exercise enrollment, proposal creation, actor execution, grading and closeout. The separate opt-in Kubernetes API-server test uses a pinned ARM64 server archive and is outside this suite. [Harness](scripts/portable/verify-export.sh) · [CI job](.github/workflows/portable-integration.yml)

### Keep a provider environment for operator preparation

The harness builds its own disposable pair of environments. To keep a provider interpreter alongside the runtime from step 2, use the host-selected wheelhouse from step 5. Run from the same checkout in the same shell.

```bash
cd "$DEV_REPO"
/usr/bin/python3.12 -m venv "$DEV_ROOT/provider"
PROVIDER_PY="$DEV_ROOT/provider/bin/python"
PROVIDER_LOCK=$("$PROVIDER_PY" -IB scripts/portable/operator_host.py) || exit 1
"$PROVIDER_PY" -m pip install --only-binary=:all: --no-index --require-hashes \
  --find-links="$DEV_ROOT/provider-wheels" -r "$PROVIDER_LOCK"
"$PROVIDER_PY" -m pip check
```

Expect `No broken requirements found.` The project and Kubernetes client belong in the runtime. The provider has a separate dependency set. The staging command checks both interpreters against their respective locks.

### Preview the operator configuration

From `$DEV_REPO`, use the runtime Python from step 2 with the public example. These commands read local files inside a network namespace. They require no Azure or Kubernetes account.

```bash
cd "$DEV_REPO"
sample=configs/examples/azure-installation.example.json
unshare -Urn "$DEV_PY" -IB scripts/portable/installation.py check --config "$sample" |
  jq '.application_pins.image_count'
unshare -Urn "$DEV_PY" -IB scripts/portable/installation.py plan --config "$sample" |
  jq -r '[.node_pool.name, .config.node_count, .config.architecture, .config.node_vm_size] | @tsv'
```

Expect `9`, then `system  2  amd64  Standard_D4ads_v6` on either operator host. The architecture in the plan belongs to the AKS workers. During enrollment the controller separately records the operator architecture and hashes of the two selected dependency locks in `freeze.json`.

**Clean up.** There are no remote resources in this workflow. Keep any logs or example results you want. To discard the disposable environment, verify the printed path is your newly created temporary directory, then run the removal in the same shell.

```bash
printf 'Development workspace: %s\n' "$DEV_ROOT"
[[ "$DEV_ROOT" == /tmp/reliops-dev.???????? ]] && test -f "$DEV_ROOT/runtime/pyvenv.cfg" && rm -rI -- "$DEV_ROOT"
test ! -e "$DEV_ROOT"
```

## Plan the next change

| Proposed work | Where to start and what needs validation |
| --- | --- |
| Another scenario | Specify the fault, healthy-state checks and protected data in a new scenario contract before testing it. Follow the [current contract](scripts/portable/run_contract.py), [fixture adapter](scripts/portable/fixture_adapter.py) and [reset checks](scripts/portable/fixture_proof.py). Exercise healthy, adverse and interrupted paths, independent grading and access retirement. |
| Another model or provider | Review the [request protocol](src/reliops/agent/m2_doc_protocol.py), [worker](scripts/portable/run_worker.py), [request accounting](scripts/portable/run_account.py) and [role staging](scripts/portable/run_stage.py). A new route needs its own protocol, lock, credential boundary, pricing, allowance and bounded validation. |
| Another operator or cluster profile | Begin with the [installer config checks](scripts/portable/install_config.py), [ownership controller](scripts/portable/installation.py) and [application pins](infra/socialnetwork/README.md). Verify dependencies, isolation, resource identity, readiness, reset and removal on the proposed platform. |

Treat each extension as new development with its own validation. The current live workflow fixes its scenario, condition, provider and worker profile in code. Use a new Git branch for changes. Changing the run ID does not grant another attempt on an installation that has already used its single allowed run.

For a PR, explain the need and scope, give the exact tested revision, platform, commands and results, and identify which boundaries were simulated or exercised live. Review the outgoing diff for private configuration, traces, keys and acquired dependencies. Use a topic branch (or fork if you lack push access), open a PR into public main, and review checks on its actual head. [CI behavior](docs/CI_PLAN.md) · [Release checklist](docs/RELEASE_CHECKLIST.md) · [Licensing](docs/LICENSING.md)

Keep the original research source and frozen tag, input manifests, expected digests, cohort membership, paired memory bytes, prompts, tool limits, graders and reset contracts attributable to their executed revisions. Preserve the original and expanded-guidance 12-episode cohorts, six deterministic cycles, failed attempts and later live validation as separate populations. Record new configurations, source revisions and validation evidence for future work. [Methods](docs/METHODS.md) · [Provenance](PROVENANCE.md) · [Live validation](docs/VALIDATION.md)
