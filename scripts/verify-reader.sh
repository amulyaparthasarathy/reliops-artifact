#!/usr/bin/env bash
# Run from any directory after installing the project wheel and reader lock.
set -euo pipefail
if [[ $# != 2 ]]; then
  echo "Usage: $0 /absolute/path/to/venv /new/output/directory" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/.." && pwd)
venv=$(realpath "$1")
mkdir -- "$2"
out=$(realpath "$2")
py="$venv/bin/python"
cd "$out"
unshare -Urn "$venv/bin/reliops-example" "$out/example"
cd "$root"
unshare -Urn "$py" -IB scripts/final/reproduce.py "$out/analysis"
(cd "$out/analysis" && sha256sum -c "$root/docs/final/READER_OUTPUTS.sha256")
for suite in 'final test_reader.py' 'p4 test_scoring.py' 'm12 test_recovery.py' 'p7 test_memory_delivery.py' 'analysis test_m2_comparison.py'; do
  read -r directory pattern <<< "$suite"
  unshare -Urn "$py" -IB -m unittest discover -s "tests/$directory" -p "$pattern" -v
done
