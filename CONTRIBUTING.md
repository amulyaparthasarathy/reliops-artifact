# Develop and test ReliOps locally

Build the public Python package from current main and run a scoring test in which a repair succeeds without prior evidence to support it. The ARM64 integration suite also runs the installer and staged roles with simulated Azure, Kubernetes/application and provider responses. It renders Kubernetes manifests locally. To run the SocialNetwork containers, follow the [AKS lab](docs/AZURE_SETUP.md) on AMD64 workers.

```mermaid
flowchart LR
    Branch[Working checkout] --> Wheel[Installed runtime]
    Wheel --> Focused[Focused tests and scripted example]
    Commit[Committed Git tree] --> Export[Isolated portable harness]
    Inputs[Pinned chart, Helm and two wheelhouses] --> Export
    Export --> Roles[Staged roles and simulated transports]
```

## Before you begin

Use Bash on Ubuntu 24.04 with CPython 3.12 and working unprivileged user/network namespaces. Reader checks run on x86_64 and aarch64. Use **aarch64** for the portable integration harness because its provider wheels are locked for that architecture. Public access to GitHub and Python wheels is needed for setup. The integration preparation also downloads pinned Helm and application sources. All exercises below run without cloud accounts, kubeconfig, API keys or paid inference.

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

Clone public main into a new directory under `$HOME/src` and branch from its current remote head. The unique directory name lets you run this step alongside an existing checkout.

```bash
mkdir -p "$HOME/src" &&
  DEV_CHECKOUT=$(mktemp -d "$HOME/src/reliops-artifact.XXXXXXXX") &&
  git clone https://github.com/amulyaparthasarathy/reliops-artifact.git "$DEV_CHECKOUT" &&
  cd "$DEV_CHECKOUT" &&
  git switch -c dev/local-workflow origin/main &&
  pwd && git rev-parse HEAD && git status --short --branch
```

Save the printed checkout path and commit so you can return to your branch. Expect the new branch and a clean working tree. Use current public main for ongoing engineering. The frozen study instructions select a different revision. [Study reproduction](REPRODUCIBILITY.md)

## 2. Install the Python runtime

From the checkout root, create an external workspace, acquire the runtime and build dependencies, and install the project from your branch. Keep this shell open for the following steps.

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
| Reader, packaging, research analysis or figures | Follow the [reader workflow](REPRODUCIBILITY.md) with the reader lock (plotting dependencies included). For regression testing your change, select your branch commit in the clean-export harness. Study reproduction itself always uses the frozen tag. |
| Gateway, graded receipts or recovery | Run the scoring suite above and `unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/m12 -p test_recovery.py -v`. |
| Memory pairing or cohort comparisons | Run `unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/p7 -p test_memory_delivery.py -v`. Use the reader environment for the comparison suite in the reader workflow. |
| Installation and account/ownership checks | Run `unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/portable -p test_installation.py -v`. The test supplies the external transport. |
| Enrollment, provider admission or interrupted operations | Run `unshare -Urn "$DEV_PY" -IB -m unittest discover -s tests/portable -p test_run.py -v`. Also run the portable harness for changes affecting runtime, fixture, provider or controller integration. |
| Documentation and local links | Run `python3 scripts/check_scaffold.py` and follow the changed instructions in a new checkout. The scaffold check covers structure and file links only. |

## 5. Run integration tests with simulated services on ARM64

From the same checkout and development environment, prepare the public inputs for the disconnected integration harness. The first block needs network access. Use a clean, **committed** candidate. The harness archives the named Git commit and excludes working-tree edits.

```bash
cd "$DEV_REPO"
test "$(uname -m)" = aarch64
test -z "$(git status --porcelain)"
CHECK_SHA=$(git rev-parse HEAD)
"$DEV_PY" -m pip download --index-url https://pypi.org/simple --only-binary=:all: --require-hashes \
  -d "$DEV_ROOT/provider-wheels" -r requirements-p6-provider.lock
"$DEV_PY" -IB scripts/portable/application.py "$DEV_ROOT/fixture" > "$DEV_ROOT/prepared.json"
jq -e '.chart_sha256 and .rendered_sha256 and .helm_sha256' "$DEV_ROOT/prepared.json"
```

Expect `true`. The JSON points to the pinned chart and Helm binary in the external fixture directory. Keep those files together. Execute the harness with the same runtime wheelhouse from step 2 and a **new** external output path.

```bash
bash scripts/portable/verify-export.sh "$CHECK_SHA" "$DEV_ROOT/runtime-wheels" \
  "$DEV_ROOT/provider-wheels" "$DEV_ROOT/prepared.json" "$DEV_ROOT/portable"
```

Check the printed commit, architecture, two dependency checks and final unittest `OK`. The harness creates separate runtime and provider environments, runs in a clean export with only loopback, and stages five role-specific runtimes. Simulated Azure, Kubernetes/application and provider transports exercise enrollment, proposal creation, actor execution, grading and closeout. The separate opt-in Kubernetes API server test has its own instructions and is outside this no-cloud loop. [Harness](scripts/portable/verify-export.sh) · [CI job](.github/workflows/portable-integration.yml)

**Clean up.** There are no remote resources in this workflow. Keep any logs or example results you want. To discard the disposable environment, verify the printed path is your newly created temporary directory, then run the removal in the same shell.

```bash
printf 'Development workspace: %s\n' "$DEV_ROOT"
[[ "$DEV_ROOT" == /tmp/reliops-dev.???????? ]] && test -f "$DEV_ROOT/runtime/pyvenv.cfg" && rm -rI -- "$DEV_ROOT"
test ! -e "$DEV_ROOT"
```

## Plan the next change

| Proposed work | Where to start and what needs validation |
| --- | --- |
| Another scenario | Model the fault, healthy witness and protected state in a new prospective contract. Follow the [current contract](scripts/portable/run_contract.py), [fixture adapter](scripts/portable/fixture_adapter.py) and [reset proof](scripts/portable/fixture_proof.py). Exercise healthy, adverse and interrupted paths, independent grading and access retirement. |
| Another model or provider | Review the [request protocol](src/reliops/agent/m2_doc_protocol.py), [worker](scripts/portable/run_worker.py), [allowance](scripts/portable/run_account.py) and [role staging](scripts/portable/run_stage.py). A new route needs its own protocol, lock, credential boundary, pricing, allowance and bounded validation. |
| Another operator or cluster profile | Begin with the [installer config checks](scripts/portable/install_config.py), [ownership controller](scripts/portable/installation.py) and [application pins](infra/socialnetwork/README.md). Verify dependencies, isolation, resource identity, readiness, reset and removal on the proposed platform. |

These are prospective engineering changes. The current acceptance fixes its scenario, condition, provider and worker profile in code. A new Git branch enables development. A new run ID does not replenish an enrolled installation's single acceptance.

For a PR, explain the need and scope, give the exact tested revision, platform, commands and results, and identify which boundaries were simulated or exercised live. Review the outgoing diff for private configuration, traces, keys and acquired dependencies. Use a topic branch (or fork if you lack push access), open a PR into public main, and review checks on its actual head. [CI behavior](docs/CI_PLAN.md) · [Release checklist](docs/RELEASE_CHECKLIST.md) · [Licensing](docs/LICENSING.md)

Keep the original research source and frozen tag, input manifests, expected digests, cohort membership, paired memory bytes, prompts, tool limits, graders and reset contracts attributable to their executed revisions. Preserve the original and expanded-guidance 12-episode cohorts, six deterministic cycles, failed attempts and later engineering acceptance as separate populations. Develop new contracts with new identities and evidence. [Methods](docs/METHODS.md) · [Provenance](PROVENANCE.md) · [Engineering validation](docs/VALIDATION.md)
