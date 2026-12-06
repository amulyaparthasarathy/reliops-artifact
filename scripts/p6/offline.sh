#!/usr/bin/env bash
# Build the intended path-limited candidate using a private index. No cloud/key use.
set -euo pipefail
umask 077
output=${1:?Usage: offline.sh NEW_PRIVATE_OUTPUT [VERIFIED_P2_PREPARED_SOURCE] [PROVIDER_WHEEL_CACHE]}
source_cache=${2:-}
provider_cache=${3:-}
[[ ! -e "$output" ]]
mkdir "$output"
output=$(realpath "$output")
repo=$(git rev-parse --show-toplevel)
export GIT_INDEX_FILE="$output/index"
cd "$repo"
git read-tree HEAD
git add -- .gitignore pyproject.toml requirements-p6-provider.lock src/reliops/agent \
  src/reliops/gateway/contract.py src/reliops/gateway/engine.py src/reliops/gateway/server.py \
  src/reliops/environment/p6_reset.py src/reliops/environment/p6_campaign.py src/reliops/environment/p6_deadlines.py src/reliops/evaluation/p6_recovery.py \
  scripts/p3/stage_runtime.py scripts/p6 configs/p6 configs/p3/trusted-binding.schema.json tests/p6 \
  README.md PROJECT_STATUS.md docs/SOURCE_MAP.md docs/DECISIONS.md docs/EVALUATION_READINESS.md \
  docs/MIDPOINT_EXECUTION_PLAN.md docs/P6_CONTRACT.md docs/P6_EXECUTION_2026-11-02.md AI_USAGE.md
git diff --cached --check
git write-tree > "$output/tree.txt"
mkdir "$output/candidate"
git archive "$(cat "$output/tree.txt")" | tar -x -C "$output/candidate"
cd "$output/candidate"
python3 - "$output" <<'PY'
import hashlib,json,pathlib,sys
root=pathlib.Path.cwd(); out=pathlib.Path(sys.argv[1])
files={str(p.relative_to(root)):{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'mode':oct(p.stat().st_mode&0o777)} for p in root.rglob('*') if p.is_file()}
(out/'candidate-manifest.json').write_text(json.dumps(files,sort_keys=True,indent=2)+'\n')
PY
python3 -m venv "$output/venv"
python3 -m venv "$output/provider-venv"
py="$output/venv/bin/python"
provider_py="$output/provider-venv/bin/python"
"$py" -m pip install --retries 0 -r requirements-p3.lock > "$output/install.txt" 2>&1
provider_options=()
if [[ -n "$provider_cache" ]]; then provider_options=(--no-index --find-links "$provider_cache"); fi
"$provider_py" -m pip install --retries 0 --require-hashes "${provider_options[@]}" -r requirements-p6-provider.lock > "$output/provider-install.txt" 2>&1
"$provider_py" -m pip check > "$output/provider-dependency-check.txt"
"$py" -m pip wheel --no-deps --no-build-isolation . -w "$output/wheels" > "$output/wheel.txt" 2>&1
"$py" -m pip install --no-deps "$output"/wheels/*.whl > "$output/wheel-install.txt" 2>&1
"$provider_py" -m pip install --no-deps "$output"/wheels/*.whl > "$output/provider-wheel-install.txt" 2>&1
# The project wheel also describes gateway modules. Its Kubernetes dependency is
# intentionally absent from this provider installation and never staged there.
# Verify this exact metadata exception instead of calling the whole env healthy.
"$provider_py" -m pip check > "$output/provider-role-metadata.txt" || true
[[ $(cat "$output/provider-role-metadata.txt") == 'reliops-gateway 0.1.0 requires kubernetes, which is not installed.' ]]
(cd "$output" && "$py" -I -c 'import reliops.agent.relay; print(reliops.agent.relay.__file__)') > "$output/outside-import.txt"
export P2_PYTHON="$py" P2_HELM="$HOME/.local/state/reliops/tools/helm-v4.3.1/helm"
[[ $("$P2_HELM" version --short) == v4.3.1+gc0d08d0 ]]
if [[ -n "$source_cache" ]]; then
  # Reconstruct upstream in a NEW copy, then check the pinned chart tree before
  # applying the unchanged patch. No private historical implementation is used.
  cp -a "$source_cache" "$output/source"
  git -C "$output/source" apply --unidiff-zero --reverse "$PWD/infra/socialnetwork/pod-policy.patch"
  "$py" infra/socialnetwork/check-source.py "$output/source/socialNetwork/helm-chart/socialnetwork" infra/socialnetwork/source.lock.json > "$output/source-check.txt"
  git -C "$output/source" apply --unidiff-zero "$PWD/infra/socialnetwork/pod-policy.patch"
  mkdir "$output/preparation"
  "$P2_HELM" template reliops-dev "$output/source/socialNetwork/helm-chart/socialnetwork" --namespace reliops-socialnetwork-dev \
    --kube-version 1.36.5 -f infra/socialnetwork/values.yaml > "$output/preparation/rendered.yaml"
else
  bash infra/socialnetwork/prepare.sh "$output/source" "$output/preparation" > "$output/prepare.txt" 2>&1
fi
export P2_RENDER="$output/preparation/rendered.yaml"
[[ $(sha256sum "$P2_RENDER" | cut -d' ' -f1) == ba5ca1f2863ed4e89e8c4e79e5b9007aabfed38dbe094e68c0d28d2510812b66 ]]
"$py" infra/socialnetwork/check-render.py "$P2_RENDER" infra/socialnetwork/images.lock.json infra/socialnetwork/probe.yaml > "$output/render-check.txt"
export P3_CLIENT_RUNTIME="$output/client" P3_GATEWAY_RUNTIME="$output/gateway" P6_ACTOR_RUNTIME="$output/actor" P6_PROVIDER_RUNTIME="$output/provider"
for role in client gateway actor relay; do
  "$py" scripts/p3/stage_runtime.py "$output/$role" --role "$role" > "$output/stage-$role.txt"
done
"$provider_py" scripts/p3/stage_runtime.py "$output/provider" --role provider > "$output/stage-provider.txt"
export P6_TEST_INVENTORY="$PWD/tests/fixtures/synthetic-endpoint-contract.json"
"$py" -m unittest discover -s infra/azure -p test_simple_cli.py -v > "$output/tests-infra.txt" 2>&1
"$py" -m unittest discover -s infra/socialnetwork -p 'test_*.py' -v > "$output/tests-p2.txt" 2>&1
"$py" -m unittest discover -s tests/p3 -v > "$output/tests-p3.txt" 2>&1
"$py" -m unittest discover -s tests/p4 -v > "$output/tests-p4.txt" 2>&1
"$py" -m unittest discover -s tests/p6 -v > "$output/tests-p6.txt" 2>&1
"$provider_py" -m unittest discover -s tests/p6/provider -v > "$output/tests-provider.txt" 2>&1
for script in scripts/p6/*.sh scripts/p4/*.sh; do bash -n "$script"; done
shellcheck scripts/p6/*.sh scripts/p4/*.sh > "$output/shellcheck.txt"
"$py" scripts/p6/validate_candidate.py "$output" > "$output/candidate-validation.json"
printf 'Offline integration checked; owner credential handoff still required: %s\n' "$(cat "$output/tree.txt")"
