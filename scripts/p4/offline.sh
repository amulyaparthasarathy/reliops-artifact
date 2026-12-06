#!/usr/bin/env bash
# Validate the explicitly staged tree in a NEW private directory. No cloud calls.
set -euo pipefail
umask 077
output=${1:?Usage: offline.sh NEW_PRIVATE_DIRECTORY}
[[ ! -e "$output" ]]
mkdir "$output"
output=$(realpath "$output")
tree=$(git write-tree)
printf '%s\n' "$tree" > "$output/tree.txt"
git diff --cached --check
mkdir "$output/candidate"
git archive "$tree" | tar -x -C "$output/candidate"
cd "$output/candidate"
python3 - "$output" <<'PY'
import hashlib,json,pathlib,sys
root=pathlib.Path.cwd(); out=pathlib.Path(sys.argv[1])
files={str(p.relative_to(root)):{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'mode':oct(p.stat().st_mode&0o777)} for p in root.rglob('*') if p.is_file()}
(out/'candidate-manifest.json').write_text(json.dumps(files,sort_keys=True,indent=2)+'\n')
PY
python3 -m venv "$output/venv"
py="$output/venv/bin/python"
"$py" -m pip install --retries 0 -r infra/socialnetwork/requirements-test.txt -r requirements-p3.lock > "$output/install.txt" 2>&1
"$py" -m pip wheel --no-deps --no-build-isolation . -w "$output/wheels" > "$output/wheel.txt" 2>&1
"$py" -m pip install --no-deps "$output"/wheels/*.whl > "$output/wheel-install.txt" 2>&1
(cd "$output" && "$py" -I -c 'import reliops.environment.p4_protocol, reliops.evaluation.p4_recovery, reliops.gateway.p4_client; print(reliops.gateway.p4_client.__file__)') > "$output/outside-import.txt"
export P2_PYTHON="$py"
export P2_HELM="$HOME/.local/state/reliops/tools/helm-v4.3.1/helm"
[[ $("$P2_HELM" version --short) == v4.3.1+gc0d08d0 ]]
bash infra/socialnetwork/prepare.sh "$output/source" "$output/preparation" > "$output/prepare.txt" 2>&1
export P2_RENDER="$output/preparation/rendered.yaml"
[[ $(sha256sum "$P2_RENDER" | cut -d' ' -f1) == ba5ca1f2863ed4e89e8c4e79e5b9007aabfed38dbe094e68c0d28d2510812b66 ]]
namespace=reliops-p4-0123456789abcdef0123
"$P2_HELM" template reliops-p4 "$output/source/socialNetwork/helm-chart/socialnetwork" --namespace "$namespace" \
  --kube-version 1.36.5 -f infra/socialnetwork/values.yaml > "$output/p4-render.yaml"
"$py" scripts/p4/render.py "$output/p4-render.yaml" "$namespace" > "$output/p4-render-check.txt"
sha256sum "$output/p4-render.yaml" > "$output/p4-render.sha256"
"$py" -m unittest discover -s infra/azure -p 'test_simple_cli.py' -v > "$output/tests-infra.txt" 2>&1
"$py" -m unittest discover -s infra/socialnetwork -p 'test_*.py' -v > "$output/tests-p2.txt" 2>&1
export P3_CLIENT_RUNTIME="$output/client" P3_GATEWAY_RUNTIME="$output/gateway"
"$py" scripts/p3/stage_runtime.py "$P3_CLIENT_RUNTIME" --role client > "$output/stage-client.txt"
"$py" scripts/p3/stage_runtime.py "$P3_GATEWAY_RUNTIME" --role gateway > "$output/stage-gateway.txt"
"$py" -m unittest discover -s tests/p3 -v > "$output/tests-p3.txt" 2>&1
"$py" -m unittest discover -s tests/p4 -p 'test_*.py' -v > "$output/tests-p4.txt" 2>&1
for script in scripts/p4/*.sh infra/socialnetwork/*.sh; do
  bash -n "$script"
done
shellcheck scripts/p4/*.sh infra/socialnetwork/*.sh > "$output/shellcheck.txt"
"$py" -m compileall -q src scripts/p3 scripts/p4 tests/p3 tests/p4 infra/socialnetwork > "$output/compile.txt"
"$py" scripts/p4/validate_candidate.py "$output" > "$output/candidate-validation.json"
printf 'Offline staged candidate passed: %s\n' "$tree"
