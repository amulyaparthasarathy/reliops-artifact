# Continuous integration

The [documentation job](../.github/workflows/scaffold-check.yml) checks packaging, JSON and local paths in the active documentation index. It also guards the repository homepage against common README filenames in `.github/`, which GitHub would render ahead of the workshop. Check the signed-out homepage and follow its lab links when changing navigation.

The [portable integration job](../.github/workflows/portable-integration.yml) acquires the pinned public application and dependencies before entering a clean Git export. Developer and operator inputs are not mounted. External API traffic is simulated; a passing job is not an AKS installation or model result. The native readers below remain the regression checks for the frozen scientific outputs.

On a pull request, the reader jobs check out the PR head SHA on native Ubuntu x86_64 and ARM64 runners. Both jobs also run on pushes to main and manual dispatches. The scaffold workflow checks documentation and JSON on pushes and PRs. Its PR checkout uses GitHub's synthetic merge commit.

The reader downloads public binary wheels before entering a filesystem and network namespace. A fresh export and virtual environment run with an empty home, a cleared environment and loopback as the only interface. On Ubuntu images that restrict user namespaces, the job loads a runner-local AppArmor profile for the unshare executable and requires the namespace probe to pass. Each example, analysis and focused test process also enters its own network namespace. Both official actions are pinned, the workflow token has read-only contents access and checkout credential persistence is disabled.

Each architecture produces a results JSON, five selected figures, figure attribution, CC BY 4.0 legal text and the complete DejaVu notice. The record includes the tested head, run and attempt, environment, three grades, row counts, eight portable digests, thirteen historical digests and two matrix byte comparisons. The job logs contain the individual test results. Artifacts have a fourteen-day retention period. [Workflow](../.github/workflows/offline-reader.yml) · [Observed runs](VALIDATION.md)
