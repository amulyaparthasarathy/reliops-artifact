#!/usr/bin/env bash
# Install a versioned client locally; nothing is installed in Kubernetes.
set -euo pipefail
version=v4.3.1
[[ $(uname -s) == Linux ]] || { echo 'This script supports Linux only.' >&2; exit 1; }
case $(uname -m) in
  aarch64|arm64) arch=arm64; checksum=8cf8f66ecbc252ac8f7f06cca68aba88508ddfde3a6a34feb1678ad1694b4f88 ;;
  x86_64) arch=amd64; checksum=0403a88ae20913d11b10a2467b50087721fea7581736da6b9d3992f5357fe54b ;;
  *) echo 'Unsupported client architecture' >&2; exit 1 ;;
esac
# Checksums: https://github.com/helm/helm/releases/tag/v4.3.1
# Compatibility: https://helm.sh/docs/topics/version_skew/ (Kubernetes 1.34–1.37).
destination=${1:-"$HOME/.local/state/reliops/tools/helm-$version"}
if [[ -e "$destination/helm" ]]; then
  installed=$("$destination/helm" version)
  [[ "$installed" == *"v4.3.1"* ]] || { echo 'Existing binary has a different version; preserve it.' >&2; exit 1; }
  printf '%s\n' "$installed"
  exit 0
fi
work=$(mktemp -d)
archive="helm-$version-linux-$arch.tar.gz"
curl --fail --location --max-time 120 "https://get.helm.sh/$archive" -o "$work/$archive"
curl --fail --location --max-time 30 "https://get.helm.sh/$archive.sha256sum" -o "$work/published.sha256sum"
[[ $(awk '{print $1}' "$work/published.sha256sum") == "$checksum" ]]
(cd "$work" && printf '%s  %s\n' "$checksum" "$archive" | sha256sum -c -)
tar -xzf "$work/$archive" -C "$work" "linux-$arch/helm" "linux-$arch/LICENSE"
mkdir -p "$destination"
install -m 755 "$work/linux-$arch/helm" "$destination/helm"
install -m 644 "$work/linux-$arch/LICENSE" "$destination/LICENSE"
cp "$work/published.sha256sum" "$destination/"
"$destination/helm" version
# Print literal PATH for the next shell.
# shellcheck disable=SC2016
printf 'Add to PATH: export PATH="%s:$PATH"\nArchive retained in: %s\n' "$destination" "$work"
