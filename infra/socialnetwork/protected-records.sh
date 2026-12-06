#!/usr/bin/env bash
# Read-only full collections; trusted baseline and output are private, off-cluster.
set -euo pipefail
: "${KUBECONFIG:?Export the dedicated private kubeconfig}"
: "${P2_CONTEXT:?Set the intended AKS context}"
: "${P2_PYTHON:?Set the documented Python interpreter}"
[[ "$P2_CONTEXT" == withheld-cluster-name.invalid ]] || { echo 'Wrong context' >&2; exit 1; }
baseline=${1:?Usage: protected-records.sh SAVED_BASELINE NEW_OUTPUT [VERIFICATION_TOKEN]}
output=${2:?Supply a NEW private output directory}
here=$(cd -- "$(dirname -- "$0")" && pwd)
[[ ! -e "$output" ]] || { echo 'Refusing to reuse evidence' >&2; exit 1; }
"$P2_PYTHON" "$here/fixture.py" validate-baseline "$baseline"
umask 077
mkdir -p "$(dirname -- "$output")"
work=$(mktemp -d "${output}.pending.XXXXXX")
# On any failure leave raw output/stderr in a distinct diagnostics directory.
trap 'echo "Capture failed; diagnostics retained at $work" >&2' ERR
cp -- "$baseline" "$work/baseline.json"
k=(kubectl --kubeconfig "$KUBECONFIG" --context "$P2_CONTEXT" --request-timeout=20s -n reliops-socialnetwork-dev)
# No identity/text filter: a changed protected identity must not disappear from view.
# Six documents exceed both allowed cardinalities, so the bound cannot hide surplus.
timeout 30s "${k[@]}" exec deployment/user-mongodb -- mongo --quiet --eval \
  'db.getSiblingDB("user").user.find({}).sort({_id:1}).limit(6).forEach(printjsononeline)' > "$work/users.txt" 2> "$work/users.stderr"
timeout 30s "${k[@]}" exec deployment/post-storage-mongodb -- mongo --quiet --eval \
  'db.getSiblingDB("post").post.find({}).sort({_id:1}).limit(6).forEach(printjsononeline)' > "$work/posts.txt" 2> "$work/posts.stderr"
args=()
if [[ $# -eq 3 ]]; then args=(--token "$3"); else [[ $# -eq 2 ]]; fi
"$P2_PYTHON" "$here/protected_records.py" capture "$work/baseline.json" "$work" "$work/snapshot.json" "${args[@]}" > "$work/validation.txt" 2> "$work/validation.stderr"
(cd "$work" && sha256sum baseline.json users.txt posts.txt snapshot.json > SHA256SUMS)
# -T refuses to nest into an output another process created; never reuse stale files.
mv -T -- "$work" "$output"
trap - ERR
printf 'Validated snapshot published at %s/snapshot.json\n' "$output"
