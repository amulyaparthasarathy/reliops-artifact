#!/usr/bin/env bash
# Explicit local acquisition/render. Does not connect to Azure or Kubernetes.
set -euo pipefail
source_dir=${1:?Usage: prepare.sh NEW_SOURCE_DIRECTORY OUTPUT_DIRECTORY}
output_dir=${2:?Supply a private output directory}
revision=b2006cb6458785c1b353d0fd1753db7fe3a30795
here=$(cd -- "$(dirname -- "$0")" && pwd)
: "${P2_PYTHON:?Set P2_PYTHON to the documented test venv Python}"
: "${P2_HELM:?Set P2_HELM to the pinned Helm binary}"
[[ ! -e "$source_dir" ]] || { echo 'Use a new source directory; preserve existing work.' >&2; exit 1; }
git clone --no-checkout https://github.com/SREGym/SREGym-applications.git "$source_dir"
git -C "$source_dir" checkout --detach "$revision"
chart="$source_dir/socialNetwork/helm-chart/socialnetwork"
# The upstream lock and every dependency are already vendored at this commit.
# Verify the entire original chart tree and packaged archives before patching.
"$P2_PYTHON" "$here/check-source.py" "$chart" "$here/source.lock.json"
git -C "$source_dir" apply --unidiff-zero --check "$here/pod-policy.patch"
git -C "$source_dir" apply --unidiff-zero "$here/pod-policy.patch"
umask 077
mkdir -p "$output_dir"
"$P2_HELM" dependency list "$chart" > "$output_dir/dependencies.txt"
"$P2_HELM" lint "$chart" --kube-version 1.36.5 -f "$here/values.yaml"
"$P2_HELM" template reliops-dev "$chart" --namespace reliops-socialnetwork-dev \
  --kube-version 1.36.5 -f "$here/values.yaml" > "$output_dir/rendered.yaml"
"$P2_PYTHON" "$here/check-render.py" "$output_dir/rendered.yaml" "$here/images.lock.json" "$here/probe.yaml"
sha256sum "$output_dir/rendered.yaml"
