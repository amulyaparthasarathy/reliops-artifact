# Validation and its limits

Start with the workflow matrix, then open the relevant [workshop verification](#workshop-reader-verification-december-9-2026), [native operator qualification](#native-python-operator-qualification) or [live engineering record](#live-engineering-validation). The [rendering environment](#recorded-rendering-environment) explains the output-byte checks. The final section preserves [private staging history](#private-staging-evidence); it is not a prerequisite for the public walkthrough.

## What each workflow validates

Only the AKS lab has run the SocialNetwork containers. The study walkthrough uses the frozen release. The contributor walkthrough follows development revisions.

The offline paths run scripted examples and regenerate analysis from released records. Historical regrading requires sealed evidence, and a full rerun of the 24 model episodes requires private memory and campaign inputs. In the counts below, the thirteen-file historical manifest includes the same eight portable outputs plus four PDFs and one PNG.

| Workflow and entry point | Environment | What ran and what it established | Status, revision and evidence |
| --- | --- | --- | --- |
| [Frozen offline reader](../REPRODUCIBILITY.md) | Native Ubuntu 24.04, x86_64 and ARM64 | Installed example with a scripted provider and in-memory environment. Analysis of released data reproduced 89 claims, 24 inspection rows, eight reader hashes and thirteen historical hashes. | Executed at [v1.0.0](https://github.com/amulyaparthasarathy/reliops-artifact/releases/tag/v1.0.0), [`39be37d` reader run](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47615951144). |
| [Development reader regression](../reproducibility/verify-export.sh) | Native Ubuntu 24.04, x86_64 and ARM64 | Both clean exports passed the same reader, figure comparisons, 50 focused tests and six input-rejection tests. | Executed in [`abcf8af` reader CI](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47730847477). |
| [Local Python component tests](../CONTRIBUTING.md#3-run-a-first-local-test) | Ubuntu 24.04.3 ARM64, CPython 3.12.3 | Installed package and fixture-based scoring suite. All 30 scoring tests passed, including the successful repair with insufficient prior evidence. | Executed at `1a60d6c32f0a325c1c16fbaf92fd24b500bc1000`. [Developer walkthrough record](#public-walkthrough-checks). |
| [Native operator qualification](#native-python-operator-qualification) | Ubuntu 24.04 x86_64 and ARM64, CPython 3.12 | Installed both environments, ran the example and focused tests, checked and planned the example config offline, staged five roles and passed all 53 simulated integration tests on each host. | Executed at `8645fd3`. [x86_64 job](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47758500933/job/146427246748) · [ARM64 job](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47758500933/job/146427247165). |
| [Earlier ARM64 integration suite](https://github.com/amulyaparthasarathy/reliops-artifact/blob/abcf8afa7bd6461f5816111976cf07f870dc908b/CONTRIBUTING.md#5-exercise-the-complete-portable-path-on-arm64) | Native Ubuntu 24.04 ARM64, loopback-only export | Prepared the pinned chart, staged five roles and exercised controllers and graders with simulated Azure, Kubernetes/application and provider responses. All 52 tests passed. | Executed in [`abcf8af` integration CI](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47730847397). |
| [Local installer preview](AZURE_SETUP.md#4-check-the-example-then-select-your-account) | Ubuntu 24.04.3 ARM64 operator | `check` and `plan` read the example configuration and locks. The plan listed nine image identities and one system pool without contacting Azure or Kubernetes. | Executed at `7580dc8`. [Operator walkthrough record](#public-walkthrough-checks). |
| Synthetic run preparation | Ubuntu 24.04.3 ARM64 operator, isolated network | `init`, `stage`, `status` and proposal generation used a synthetic installation record. Five roles staged and the unapproved draft matched its source hash. | Executed at `7580dc8`. [Run preparation record](#public-walkthrough-checks). |
| [Optional Kubernetes API-server test](../tests/portable/test_application_envtest.py) | Ubuntu 24.04.3 ARM64, Kubernetes v1.36.2 and etcd | The API server admitted 82 objects. Resuming after interruption preserved bound object identities. With no workers or workload controllers, rollout timed out as expected. Application readiness was untested. | Executed. The [record](#api-server-only-check) identifies the tested files by hash. |
| [AKS application deployment](AZURE_SETUP.md#7-verify-the-workers-and-install-the-pinned-application) | ARM64 operator, two East US Linux AMD64 AKS workers, Kubernetes 1.36.5 | The locked application reached 27 ready Deployments. The deterministic baseline and one live-provider incident recovered, and both resets passed. | Executed December 6 at `7580dc8`. Walkthrough inspected against the [live record](#corrected-gateway-on-dedicated-aks). |
| Full local Kubernetes/SocialNetwork deployment | Local cluster with workers, any architecture | No matching execution record for rollout and application behavior. The native Python tests and the ARM64 API-server check cover only the workflows above. | Unvalidated. No tested revision or walkthrough. [Fixture platform restriction](../infra/socialnetwork/README.md). |

The frozen reader is `39be37d539518aefbcd0030358dedb59fe278550`. The December 6 engineering walkthrough uses `7580dc8761e3ef41676266227df665b09c610b60`. The `abcf8af` CI runs tested PR #5's merge, `abcf8afa7bd6461f5816111976cf07f870dc908b`. For another development revision, match the checkout SHA in its workflow run. Each reader job publishes its measured results and source identity in `results.json`.

## Workshop reader verification, December 9, 2026

Codex followed the [historical lessons](workshop/README.md) on Ubuntu 24.04.3 LTS, native ARM64, CPython 3.12.3. The lesson source was `f28be28aa296c62879ce5c6fe92600d22ad9f47e`, based on [PR #7](https://github.com/amulyaparthasarathy/reliops-artifact/pull/7). A fresh Git export contained the workshop helper and public study inputs.

| Command or step | Observed result |
| --- | --- |
| Run the lesson 1 action query, then `python3 docs/workshop/inspect_records.py numeric`, `episode 2` and `episode 4` with the same helper | Both historical repair boundaries and all six table rows matched. Episode 2 had 7/7 complete records, five citation issues and no repair. Episode 4 had 7/8 complete records, an unsupported first repair and verified recovery. |
| Run both [tool guidance commands](workshop/04-tool-guidance.md) | The original export recorded 2 executed and 19 denied diagnostic requests. The expanded export recorded 13 executed and zero denied. |
| Check the candidate export with `sha256sum -c docs/final/inputs.sha256`, `python3 scripts/check_scaffold.py` and a separate relative-link and heading-anchor check | All 24 reader inputs matched. The six workshop pages were registered and their paths and navigation resolved. |
| Follow the [offline lab](../REPRODUCIBILITY.md) in a new public `v1.0.0` clone at `39be37d539518aefbcd0030358dedb59fe278550` | A fresh venv installed the pinned dependencies from an existing local wheelhouse and passed `pip check`. The installed `reliops-example` ran in a network namespace. Both repair cases recovered, with the positive probe received before and after the repair respectively. The third case finished with no repair or recovery. |
| Run `scripts/final/reproduce.py` and `bash reproducibility/verify-export.sh` as in that lab | Rebuilt 89 claims and 24 inspection rows. All eight reader hashes, thirteen historical hashes and both PDF/PNG byte comparisons matched. The isolated export passed 50 focused tests and six input-integrity rejection checks. |

A fresh-context Codex reviewer followed the README, ran the historical exercises and reviewed the installation and cleanup handoffs. This was an agent walkthrough. The [environment tour](workshop/05-explore-the-environment.md) was checked against the pinned chart, application handlers, controller and installation schema. Its shell blocks passed syntax checks and its local projections were exercised with offline inputs. No cluster, Azure or model requests ran for this walkthrough. The separate native CI runs and the December 6 live ARM64-operator acceptance have their own source identities below.

## Native Python operator qualification

The [tested source](https://github.com/amulyaparthasarathy/reliops-artifact/tree/8645fd3af718512dea6f523cc97aee38beb30d03) was `8645fd3af718512dea6f523cc97aee38beb30d03`. Both native hosts ran the same [workflow](../.github/workflows/portable-integration.yml) and [clean-export harness](../scripts/portable/verify-export.sh) using CPython 3.12 on Ubuntu 24.04. Follow the [contributor commands](../CONTRIBUTING.md) to build the two wheelhouses and run that revision.

| Dependency lock | SHA-256 of the tested file |
| --- | --- |
| [Shared runtime version pins](../requirements-p3.lock) | `9b02ac4b90efd729b4b734583a8f0efcdbb4edf23901ea259b0133ae218b26e1` |
| [ARM64 provider wheels](../requirements-p6-provider.lock) | `e6549fe65a9acf245acea8f4db499d8aef114995a57c79840213b713f4fbb179` |
| [x86_64 provider wheels](../requirements-p6-provider-x86_64.lock) | `3efaa9eb1c0622083bb1a14c9ac2ed76a01b0d5181c702299ccfb41ee7415f3d` |

Both provider locks pin the same 74 package versions. Nineteen wheel hashes differ by architecture. Each job downloaded binary wheels, verified the selected provider hashes at download and offline installation, and passed `pip check` in both environments. In the runtime alone, the late-probe example recovered with an unsupported first repair. All 30 scoring, seven recovery and two memory tests passed. Installer `check` and `plan` read the public example in a loopback-only namespace and verified nine image pins and a two-worker AMD64 system pool.

The integration suite includes the previous 52 tests plus one enrollment test that checks the frozen host and selected lock digests and rejects an unsupported host. The staged roles exercised their existing isolation and credential boundaries with simulated external responses. In separate jobs on the same source, both native readers reproduced the scientific outputs, including all eight reader hashes, thirteen historical hashes and both matrix byte comparisons. [Simulated integration logs](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47758500933) · [Native reader logs](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47758501005)

Live AKS acceptance from an x86_64 operator remains unvalidated. The live record below covers its single fixed incident on the ARM64-operated installation.

## Live engineering validation

### Corrected gateway on dedicated AKS

On December 6, 2026, a new engineering window executed `7580dc8761e3ef41676266227df665b09c610b60`, tree `40b34e1e79135f8a12dba86112b43f242de28d12`. This commit contains the Pod-bound token correction for both the incident gateway and the reset witness. The locked application reached 27 ready Deployments on two Ready Linux AMD64 workers running Kubernetes 1.36.5. The installer verified 82 owned application objects including the namespace. The fresh run froze its inputs and staged the client, gateway, actor, relay and provider roles. [Executed source](https://github.com/amulyaparthasarathy/reliops-artifact/tree/7580dc8761e3ef41676266227df665b09c610b60)

The deterministic client ran through the corrected gateway after activation of the numeric Service target-port fault. Its independent grades and full reset passed before provider admission. The separate readiness request returned the required `inspect_service` choice. The evaluated incident then ran once with direct OpenAI Responses, `gpt-6-luna`, default tier, scenario `p4-dev-routing-001`, profile `m2-doc-six-condition-v1`, and condition B (evidence on, no memory).

| Measure | Deterministic baseline | Evaluated incident |
| --- | --- | --- |
| Application recovery | Recovered | Recovered |
| First repair support | Supported | Unsupported |
| Gateway repair requests | 1 | 1 |
| Protected state and shared application configuration | Passed | Passed |
| Measured reset through the healthy successor | 446.8 seconds | 451.2 seconds |
| Retired token against predecessor and successor | HTTP 401 at both | HTTP 401 at both |
| Successor history checks | Positive read and history controls passed. Old capability and all 26 retired observations denied. | Positive read and history controls passed. Old capability and all 4 retired observations denied. |

The evaluated agent listed workloads, inspected the Service, received a reachable TCP probe and changed the target port. The gateway applied the repair. The agent had received neither an endpoint inspection nor a direct inspection of the backend Pod before its request. The numeric support grader requires that evidence. The treatment grader verified the full native history across five model responses and four receipt-confirmed observations. It counted four complete evidence records, one missing record and zero citation issues. This single engineering incident is separate from the historical 24-episode study. [Numeric support rule](../src/reliops/evaluation/p4_support.py) · [Recovery grader](../src/reliops/evaluation/delayed_write_recovery.py)

The baseline used zero provider requests. Readiness used 1,426 input and 61 output tokens in one request. The evaluated agent used 64,215 input and 867 output tokens across five requests. All six dispatches closed, with zero unresolved reservations. The reviewed default-tier text rates applied to the reported uncached input, cache reads, cache writes and output yield an estimated **$0.00291** in total. The six full-context reservations totaled $6.349152 against the $35 allowance. The ledger contains no confirmed invoice debit.

Explicit run closeout completed. The installer verified ownership and removed the dedicated installation. Subsequent status showed no resources or pending mutations. Independent Azure reads confirmed that both dedicated resource groups were absent. The interval from first creation admission to independent confirmation was 48.1 minutes. Counting both workers throughout at the reviewed $0.228 per node-hour gives **about $0.37 for compute**. The Azure operational threshold was $5. Actual billed time, networking, public IP, load balancer and invoice totals remain unknown.

### Earlier engineering window

On December 6, 2026, a separate engineering acceptance used clean public checkouts and a dedicated East US installation. Its prospective selection was the numeric service-port development incident `p4-dev-routing-001`, M2-DOC condition B (evidence on, no memory). None of these attempts changes the frozen course release, the two twelve-episode cohorts, the six deterministic cycles, or earlier failed-campaign dispositions.

| Executed checkout | Live observation |
| --- | --- |
| `8987b0d4b74276f86235d317d818fa3ce76558da` | Azure CLI 2.91.0 returned VM quota counts as decimal strings. Preflight stopped before any creation intent. Both dedicated resource groups were confirmed absent. |
| `cb519001ad7254e47ae84c20bbc9006605568c09` | AKS provisioned, but the installer could not bind the scale set: this CLI's `az vmss show` requires a resource group and name. For removal, the operator translated only this read and verified its returned ARM ID and ownership tags; the original controller verified the complete five-resource managed graph and deleted the dedicated installation. Both groups were confirmed absent. No run or provider dispatch. |
| `1e229cff6b37ec2004cbfef48e22c6b724c10688` | A separate installation passed preflight, creation and ownership binding. Both regular `Standard_D4ads_v6` workers were schedulable, Ready, Linux AMD64 and running Kubernetes 1.36.5. The first system-readiness check found workloads still starting; a subsequent observation and readiness check confirmed convergence. |
| `c8a6ed99b7ba6b4147b379da16b5de9cf802a3f1` | The receipt-name correction passed 51 disconnected tests, [hosted integration](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47691696013) and [both native readers](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47691696052). A new dedicated AKS installation reached system readiness, 27 ready application Deployments and 82 owned objects. The controller froze the scientific inputs and staged all five roles. |

On the third checkout, the locked application reached 27 ready Deployments (82 owned objects including its namespace). Fresh initialization and five-role staging completed. The deterministic lane admitted its single attempt and passed the healthy fixture. Before fault activation, an exhaustive inventory command produced a receipt filename longer than the filesystem permitted. No actor executed, so neither recovery nor first-repair support can be graded. No provider readiness or episode request was dispatched.

For closeout, the operator shortened only the local receipt label on that inventory read, preserving the original command, returned data and ownership checks. The controller recorded fixture cleanup complete, the namespace and grants absent, but **did not verify** old-access denial, protected state or scientific reset. The reset grader reported missing retired history. Infrastructure removal is not evidence for any of those checks.

For the third checkout, all 49 portable tests passed on a local ARM64 host from a disconnected Git export. The [hosted integration](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47688820191) and [both native offline readers](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47688820232) also passed at that exact source. Those tests are distinct from the live observations. The public record does not include operator bindings, credentials, raw traces or private receipts.

**Final live attempt.** At `c8a6ed99`, the healthy fixture and declared numeric routing fault activation both passed. The deterministic lane then stopped during gateway staging: the requested service account differed from the account on the admitted Pod. The token command exited nonzero; its credential output and diagnostic were not recorded. The controller closed the lane as `closed_incomplete`. The namespace and grants were absent and private credential roots removed; protected state, denial of old access and scientific reset were **not verified**. Neither actor executed. There is no independent recovery grade or first-repair support grade, and there were zero provider readiness or episode requests. This is an engineering failure, not a model failure or a new study observation.

A separate loopback-only ARM64 Kubernetes v1.36.2 API server and etcd (no nodes) reproduced the relevant API behavior: requesting a Pod-bound token for a different service account was rejected; with a matching account it was issued without mounting a credential in the Pod. This local check is not live AKS gateway, reset or agent validation. There was insufficient time for another full installation under the original operation and cleanup limits.

**Correction prepared at the end of the earlier window.** `d864d32a2e427008e62be6604c04a4a0e3abba0d` assigns the scoped service account to the intended token-bound Pod in both the incident and reset-witness paths. It verifies the admitted identity, UID and absence of token projection before requesting a token. It does not expand the RBAC grants or give the actor a Kubernetes credential. The disconnected transport now rejects the account mismatch rather than accepting a token the API server would refuse. These changes do not retroactively validate either baseline.

**Infrastructure and usage.** All three provisioned installations were removed. Each ended with both dedicated groups absent and no pending controller mutation. After the third checkout's final group deletion, an observation returned nonzero; a subsequent status showed no remaining resources or pending mutation, and the same controller completed reconciliation. No deletion was repeated by name. The existing administrator group and provider registrations were not installation resources. Across all attempts, evaluated-provider usage was **zero requests and $0**. The three create-to-confirmed-removal intervals totaled about 67.6 minutes. At the reviewed East US regular Linux retail rate of $0.228 per node-hour, counting both workers for every minute of those intervals gives **about $0.51 for compute**. This is not an invoice or a cap: actual billed time, networking, public IP, load balancer and other charges are unknown.

## Public walkthrough checks

The documentation walkthrough was checked on December 6, 2026, on Ubuntu 24.04.3 LTS, Linux aarch64 (WSL2 5.15.167.4), CPython 3.12.3 and bubblewrap 0.9.0. Preparation used fresh public clones, new virtual environments and external work directories. The operator walkthrough's cloud and paid steps were inspected against the source and live record above. They were not rerun for the documentation change.

| Public checkout | Commands exercised locally | Observed result |
| --- | --- | --- |
| Frozen reader `39be37d539518aefbcd0030358dedb59fe278550` | Namespace preflight, reader wheel download, lock/project install, `pip check`, `scripts/verify-reader.sh`, individual installed example and generator, `sha256sum`, `cmp`, `reproducibility/verify-export.sh` | Supported/recovered, unsupported/recovered and no request/no recovery. 89 claims, 24 inspection rows, 50 focused tests and six integrity rejections. Eight reader hashes, thirteen historical hashes and both binary comparisons passed. |
| Executed engineering source `7580dc8761e3ef41676266227df665b09c610b60` | Namespace and bubblewrap probes, both Python locks, project install in runtime, both dependency checks, installer help, local `check` and `plan`, and 18 installer transport tests | Nine image identities and one system pool in the plan. No account or cluster was used. |
| Same engineering source, disposable synthetic installation fixture | `run.py` and `propose.py` help, local `init`, `stage`, `status`, and unapproved proposal generation under a network namespace. Credential creation and metadata check used an unusable dummy value. | Five staged roles. Draft flags, source hash and file metadata passed. The installation record came from a public test fixture. |
| Developer base `1a60d6c32f0a325c1c16fbaf92fd24b500bc1000` | Branch, runtime wheel download/install, `pip check`, installed example, focused scoring/recovery/memory/enrollment/installer tests, public application preparation and `scripts/portable/verify-export.sh` | 30 scoring tests passed and the example returned unsupported/recovered for the late probe. All 52 portable tests passed in the disconnected export with simulated external services. |

Independent newcomer review followed the reader and contributor setup and traced the operator commands, private paths, proposal fields, status and grade keys through closeout. The public guides incorporate its corrections to prerequisites and shell commands. For a different commit or architecture use the matching workflow run. [Reader](../REPRODUCIBILITY.md) · [Developer setup](../CONTRIBUTING.md) · [CI scope](CI_PLAN.md)

## Subsequent installation and run checks

The [portable workflow](https://github.com/amulyaparthasarathy/reliops-artifact/actions/workflows/portable-integration.yml) is a separate check. Inspect its checkout SHA and individual test results before attributing a pass to any revision. It uses private temporary directories and synthetic external responses; it does not exercise Azure IAM, cloud quotas, worker scheduling or a real provider. No new live acceptance episode is part of the published study.

For the native Linux operator checks, follow the [contributor walkthrough](../CONTRIBUTING.md#5-run-integration-tests-with-simulated-services). It prepares the public chart and wheelhouses before starting the disconnected export. The runtime uses the shared version pins in `requirements-p3.lock`. The provider install requires the exact wheel hashes for the host. Each export retains pip's runtime and provider installation reports alongside the checkout.

### API-server-only check

A separate local check used a real, disposable Kubernetes API server and etcd on ARM64 Ubuntu 24.04.3 (Python 3.12.3, Kubernetes v1.36.2). It admitted the namespace and 81 rendered objects, interrupted creation, resumed without replacing bound UIDs, rejected foreign/replaced/drifted resources, and timed out waiting for the 27 Deployments. There were **no nodes or workload controllers**, so the timeout was the expected result, not evidence of an application rollout. The execution record binds the tested files by SHA-256. The installer and test harness match [revision `e1be71ae2c2b3c2ef049a5ec26972546b40c42d6`](https://github.com/amulyaparthasarathy/reliops-artifact/tree/e1be71ae2c2b3c2ef049a5ec26972546b40c42d6).

The tested SHA-256 digests are installer `04b68bc851db54fea8be71a27f23fbf60780662ba285912c5bcbb37ab6f332ca`, test harness `1bfd5a78b2a0da51ed6db6a9f3b32e1f32b4b3589614f037fe306e8cfe16520f` and render `ba5ca1f2863ed4e89e8c4e79e5b9007aabfed38dbe094e68c0d28d2510812b66`. [Opt-in API-server check](../tests/portable/test_application_envtest.py)

## Recorded rendering environment

The exact-byte checks recorded below used CPython 3.12.3, Matplotlib 3.11.2, FreeType 2.14.3 and zlib 1.3. The local ARM64 host used Ubuntu 24.04.3; the hosted staging jobs used Ubuntu 24.04.5 on x86_64 and ARM64. The hosted record also identifies NumPy 2.5.5, Pillow 13.0.0 and fontTools 4.68.0. These are recorded environments, rather than a promise that any compatible plotting or compression implementation will produce identical binary files. [Dependency inventory](../reproducibility/reader-dependencies.csv) · [Historical hosted environment](#github-hosted-reproduction).

The [eight portable hashes](final/READER_OUTPUTS.sha256) cover data, text, JSON and SVG outputs. The [thirteen historical hashes](final/FD3_OUTPUTS.sha256) cover those same files plus four PDFs and one PNG. A binary mismatch leaves the historical byte check failed even when the eight portable outputs agree. Compare the full rendering stack, including the zlib build and runtime diagnostics in the [offline lab](../REPRODUCIBILITY.md#prepare-ubuntu-and-check-the-release), before attributing the difference to compression. The public [frozen-release workflow](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47615951144) provides accessible validation, and each reader job records its own environment and source identity in `results.json`.

## Private staging evidence

The remainder of this page is historical validation from `amulyaparthasarathy/reliops-public` (private), preceding the independent public release. Its run and job IDs are plain provenance references. Public readers can use the [frozen-release run](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47615951144) and the workflow matrix above without access to that repository.

The following records describe the validated staging repository. On the final PR head `3241c2120a45edeaad2cee675ac450dd839e1d27` and the later staging merge `0f2f95f82f07ffa04905a5485739c39862a8cd64`, both native readers passed 50 focused and six rejection tests each. The two trees were identical. PR-head validation (private historical run `47612974633`) · staging-main validation (private historical run `47613754881`)

### Local ARM64 environment and isolation

The local branch `migration/public-release-clean` descends directly from scaffold `29a7986133bb2862360bf513131626436e30f18b`. The canonical delivery source is `fd5d5de3b7dcc5c79779821a53e650448c4bfbe0`. The operator used an ARM64 Ubuntu 24.04.3 installation, Linux 5.15.167.4 WSL2 and CPython 3.12.3. The tested rendering stack used Matplotlib 3.11.2, FreeType 2.14.3 and zlib 1.3. The wheel inventory binds the 39 local dependency archives. [Dependencies](../reproducibility/reader-dependencies.csv)

A fresh Git archive was the only project checkout mounted in a bubblewrap filesystem with an empty home, cleared environment, local wheelhouse and a new virtual environment. The original checkout, operator home and state directory were inaccessible. A new user/network namespace had only loopback. Installation used the local wheels and the archived project. The example ran outside the checkout. Each example, analysis and focused test process also entered a network namespace. The current offline walkthrough shows how to build the same-architecture wheelhouse and run this harness against the frozen release in a new external directory. [Verify historical rendering and the clean export](../REPRODUCIBILITY.md#check-the-output-bytes)

### Observed outcomes

| Check | Local result |
| --- | --- |
| Installed project | Built and installed the project wheel. Dependency check passed. |
| Probe before repair | Supported first repair, recovered |
| Probe after repair | Unsupported first repair, recovered |
| Finish without repair | No request, no recovery |
| Research outputs | 89 claims and 24 inspection rows. Both twelve-cell cohorts retained their own order, six conditions and independent grades. The six deterministic cycles and failed campaigns retained their separate dispositions. |
| Portable hashes | All eight original hashes matched. |
| Historical ARM64 rendering | All thirteen original hashes matched. Both matrix PNG and PDF compared byte-for-byte with the committed originals. |
| Focused tests | 9 installed reader tests, 30 P4 scoring tests, 7 recovery tests, 2 memory tests and 2 cohort comparison tests passed. |
| Actual generator failure behavior | Six disposable-copy checks rejected a missing projected input, a changed projected input, a removed manifest entry, a changed historical manifest, an altered accepted decision and a missing following heading. Each yielded exit 1 before creating output. |
| Figure inspection | Reviewed all four PDF renderings and the matrix PNG. Both grades, six condition labels, system boundary and measured-interval medians were readable. |

The [verification script](../scripts/verify-reader.sh) runs the installed example, generator, eight-file check and tests. The [export harness](../reproducibility/verify-export.sh) runs the six input-contract failure tests, checks the thirteen-file manifest and performs both binary comparisons. Historical output checksums and scientific results keep their original bytes. [Portable outputs](final/READER_OUTPUTS.sha256) · [Historical outputs](final/FD3_OUTPUTS.sha256)

### Evidence and package review

Compared all 24 historical inputs to the canonical revision and all 24 destination inputs to the release manifest. Twenty are byte-identical to the historical inputs. For the four derivatives, the six M1 cycle objects, twelve original outcome objects, admission identities, condition order, counts and exclusion table were checked against the historical files. The accepted decision and its closing boundary were checked separately. The original and destination nineteen-member analysis manifests, both completion manifests, seven plot-data hashes and eight embedded interface digests were checked independently. The inventory retains both digest sets. [Projection methods](MIGRATION.md)

The complete candidate was reviewed before committing. The outgoing commit and blob set was reviewed against the private destination's advertised main. The review covered private identifiers and crosswalk originals, credential patterns, excluded-file identities, operating profiles and administrative windows, historical source copies, file modes and file types. PDF review included decoded streams, extracted text, attachment counts, metadata and fonts. PNG metadata, decoded image contents, SVG text and references were inspected. The distribution contains no fetched chart archive, installation wheel, raw private record archive or font file. The upstream patch comparison used the pinned template blobs and a temporary copy. Both patched blobs matched the historical patch output; reversing the distributed insertions recovered both originals. [Third-party notices](../THIRD_PARTY_NOTICES.md)

### GitHub-hosted reproduction

The job and correction identifiers below belong to the private staging history. Readers can inspect the separate public two-architecture check at the [frozen release run](https://github.com/amulyaparthasarathy/reliops-artifact/actions/runs/47615951144).

On December 6, 2026, both native Linux reader jobs checked out PR head `99477f77328f7806eb2c4a6b70ec62a4e89be168` on attempt 1. Each used Ubuntu 24.04.5 LTS, CPython 3.12.3, Matplotlib 3.11.2, NumPy 2.5.5, Pillow 13.0.0, fontTools 4.68.0, FreeType 2.14.3 and zlib 1.3. The workflow verified the checkout and architecture before the build. The fresh, loopback-only export installed the wheelhouse and project with no private checkout or provider credentials. Native x86_64 job (private historical run `47612756569`, job `145965918649`) · Native ARM64 job (private historical run `47612756569`, job `145965918835`)

| Observed result | x86_64 | aarch64 |
| --- | --- | --- |
| Probe before repair / probe after repair / finish without repair | Supported and recovered / unsupported and recovered / no request and no recovery | Same three grades |
| Regenerated claims / inspection rows | 89 / 24 | 89 / 24 |
| Focused tests / integrity rejection tests | 50 / 6 passed | 50 / 6 passed |
| Portable hashes / historical hashes | 8 of 8 / 13 of 13 | 8 of 8 / 13 of 13 |
| Matrix PDF / PNG versus archived bytes | Both identical | Both identical |

Each artifact contained one results JSON, the three panel PDFs and the matrix PDF and PNG. Direct comparison of the downloaded figures found all five byte-identical across the two architectures and against the reviewed local ARM64 outputs. The x86_64 PDFs rendered with legible cohort grades, system boundaries, interval labels and medians. Run and selected artifacts (private historical run `47612756569`)

#### Corrections and checkout identities

| Commit or checkout | Evidence |
| --- | --- |
| Initial upload `1c3aff0a9308ff06e0b201a0b3f379e30a471891` | Package installation succeeded. Ubuntu denied the first user-namespace UID mapping on the push reader (private historical run `47612475633`) and the initial PR reader (private historical run `47612479646`). The latter used synthetic merge `fce74d4c69134a3c374cdfece89bfbc16aca3adc`. |
| `d11650f2aeae685c5c18f3231ce75e5bb201ed8a` | Added explicit PR-head checkout, the native runner pair, the x86_64 loader path, a namespace preflight and selected evidence upload. Both jobs stopped during profile loading. The runner parser treated the stdin argument as a filename. Setup run (private historical run `47612677381`) |
| `99477f77328f7806eb2c4a6b70ec62a4e89be168` | Loading the profile from a named runner-temporary file allowed the namespace probe and isolated reader to pass on both architectures. The scaffold check also passed on the push head (private historical run `47612753643`) and synthetic PR merge (private historical run `47612756579`) `e438c7733bd019767410ec25d838b925e070d47a`. |

Private historical regrading still requires sealed inputs. The staging checks did not test Azure or a live provider; refer to the separate live engineering record for subsequent work. The publication uses the [approved component scope](LICENSING.md). [Release checklist](RELEASE_CHECKLIST.md)
