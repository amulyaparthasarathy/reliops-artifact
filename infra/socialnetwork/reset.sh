#!/usr/bin/env bash
# Explicit clean initialization only, never during a protected episode.
# Archive baseline/check/snapshots first. No namespace deletion or force deletion.
set -euo pipefail
: "${KUBECONFIG:?Export the private kubeconfig path}"
: "${P2_CONTEXT:?Set the verified AKS context}"
: "${P2_HELM:?Set the pinned Helm binary}"
: "${P2_PYTHON:?Set the documented Python interpreter}"
output=${1:?Supply a NEW private reset-evidence directory}
[[ "$P2_CONTEXT" == withheld-cluster-name.invalid ]]
[[ ! -e "$output" ]]
umask 077
mkdir -p "$output"
here=$(cd -- "$(dirname -- "$0")" && pwd)
k=(kubectl --kubeconfig "$KUBECONFIG" --context "$P2_CONTEXT" --request-timeout=20s -n reliops-socialnetwork-dev)
h=("$P2_HELM" --kubeconfig "$KUBECONFIG" --kube-context "$P2_CONTEXT" -n reliops-socialnetwork-dev)
"${k[@]}" get namespace reliops-socialnetwork-dev -o json > "$output/namespace.json"
jq -e '.metadata.labels["reliops-task"] == "p2" and .metadata.labels["app.kubernetes.io/part-of"] == "reliops"' "$output/namespace.json" > /dev/null
"${k[@]}" get pods -o json > "$output/pods-before.json"
"${k[@]}" get events -o json > "$output/events-before.json"
"${h[@]}" list --filter '^reliops-dev$' -o json > "$output/releases.json"
# Missing is different from a failed read. Refuse unrelated helper objects.
for resource in pod/fixture-probe configmap/p2-fixture; do
  file="$output/${resource//\//-}.json"
  "${k[@]}" get "$resource" --ignore-not-found -o json > "$file"
  if [[ -s "$file" ]]; then
    jq -e '.metadata.labels["reliops-task"] == "p2"' "$file" > /dev/null
  fi
done
if jq -e 'length == 1 and .[0].name == "reliops-dev" and .[0].namespace == "reliops-socialnetwork-dev"' "$output/releases.json" > /dev/null; then
  "${h[@]}" status reliops-dev -o json > "$output/helm-status.json"
  "${h[@]}" get manifest reliops-dev > "$output/manifest.yaml"
  "$P2_PYTHON" "$here/check-render.py" "$output/manifest.yaml" "$here/images.lock.json"
  # Check each existing release object before Helm is allowed to delete it.
  "$P2_PYTHON" - "$output/manifest.yaml" > "$output/resources.txt" <<'PY'
import sys, yaml
for doc in yaml.safe_load_all(open(sys.argv[1])):
    print(doc['kind'].lower() + '/' + doc['metadata']['name'])
PY
  while IFS= read -r resource; do
    "${k[@]}" get "$resource" --ignore-not-found -o json > "$output/ownership.json"
    if [[ -s "$output/ownership.json" ]]; then
      jq -e '.metadata.labels["app.kubernetes.io/managed-by"] == "Helm" and
        .metadata.annotations["meta.helm.sh/release-name"] == "reliops-dev" and
        .metadata.annotations["meta.helm.sh/release-namespace"] == "reliops-socialnetwork-dev"' "$output/ownership.json" > /dev/null
    fi
  done < "$output/resources.txt"
  "${h[@]}" uninstall reliops-dev --wait --timeout 180s > "$output/uninstall.txt"
else
  jq -e 'length == 0' "$output/releases.json" > /dev/null
fi
# Both resources were checked above; absence is safe, ownership mismatch is not.
"${k[@]}" delete pod fixture-probe --ignore-not-found --wait=true --timeout=120s
"${k[@]}" delete configmap p2-fixture --ignore-not-found
# Read-only bounded polling: never use namespace-wide deletion or forced removal.
# A leftover/unrelated Pod causes failure and must be investigated, not deleted.
for attempt in {1..25}; do
  "${k[@]}" get pods -o json > "$output/pods-after.json"
  if jq -e '.items | length == 0' "$output/pods-after.json" > /dev/null; then
    echo 'Old Pods gone; clean initialization may proceed.'
    exit 0
  fi
  if [[ "$attempt" -lt 25 ]]; then sleep 5; fi
done
echo 'Pods remain after 120 seconds; retain evidence and inspect.' >&2
exit 1
