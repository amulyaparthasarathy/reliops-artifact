#!/usr/bin/env bash
# One native manifest-inspection client. Does not pull image layers or install Docker.
set -euo pipefail
version=v0.22.1
[[ $(uname -s) == Linux ]]
case $(uname -m) in
  aarch64|arm64) arch=arm64; checksum=898c0cff975f898a33e8c4580bdafb0e7c02c7faa33374e946762f97c4ab7110 ;;
  x86_64) arch=x86_64; checksum=0ab7a1d6932a213aed964ce97666c3077fe691c8606413674a8b3e0b9ec4cda0 ;;
  *) echo 'Unsupported client architecture' >&2; exit 1 ;;
esac
destination=${1:-"$HOME/.local/state/reliops/tools/crane-$version"}
if [[ -e "$destination/crane" ]]; then
  installed=$("$destination/crane" version)
  [[ "$installed" == *"0.22.1"* ]] || { echo 'Existing binary has a different version; preserve it.' >&2; exit 1; }
  printf '%s\n' "$installed"
  exit 0
fi
work=$(mktemp -d)
archive="go-containerregistry_Linux_$arch.tar.gz"
base="https://github.com/google/go-containerregistry/releases/download/$version"
curl --fail --location --max-time 120 "$base/$archive" -o "$work/$archive"
curl --fail --location --max-time 30 "$base/checksums.txt" -o "$work/checksums.txt"
[[ $(awk -v file="$archive" '$2 == file {print $1}' "$work/checksums.txt") == "$checksum" ]]
(cd "$work" && printf '%s  %s\n' "$checksum" "$archive" | sha256sum -c -)
tar -xzf "$work/$archive" -C "$work" crane LICENSE
mkdir -p "$destination"
install -m 755 "$work/crane" "$destination/crane"
cp "$work/LICENSE" "$work/checksums.txt" "$destination/"
"$destination/crane" version
printf 'Installed in %s; download retained in %s\n' "$destination" "$work"
