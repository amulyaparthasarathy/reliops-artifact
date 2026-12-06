#!/usr/bin/env bash
# Linux reader and historical rendering checks. Run from the destination repository.
set -euo pipefail
if [[ $# != 3 ]]; then
  echo "Usage: $0 COMMIT WHEELHOUSE NEW_DIRECTORY" >&2
  exit 2
fi
revision=$(git rev-parse --verify --end-of-options "$1^{commit}")
wheels=$(realpath -e -- "$2")
mkdir -- "$3"
work=$(realpath -- "$3")
mkdir "$work/checkout"
git archive "$revision" | tar -x -C "$work/checkout"
loader=()
if [[ -d /usr/lib64 ]]; then
  loader=(--symlink usr/lib64 /lib64)
fi
unshare -Urn bwrap "${loader[@]}" \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/sbin /sbin \
  --ro-bind /etc/fonts /etc/fonts --ro-bind /etc/os-release /etc/os-release \
  --proc /proc --dev /dev --tmpfs /tmp --dir /home/reader \
  --ro-bind "$wheels" /wheels --bind "$work" /work \
  --clearenv --setenv HOME /home/reader --setenv LANG C.UTF-8 \
  --setenv PATH /usr/bin:/bin --setenv MPLBACKEND Agg --chdir /work/checkout \
  /bin/bash -eu -o pipefail -c '
    test ! -e /workspace && test ! -e /state
    python3.12 -c "import socket; assert len(socket.if_nameindex()) == 1 and socket.if_nametoindex(\"lo\")"
    cat /etc/os-release
    uname -smr
    python3.12 -V
    python3.12 -m venv /work/venv
    py=/work/venv/bin/python
    "$py" -m pip install --no-index --find-links=/wheels -r requirements-reader.lock
    "$py" -m pip install --no-index --no-deps --no-build-isolation .
    "$py" -m pip check
    "$py" -m pip freeze --all
    bash scripts/verify-reader.sh /work/venv /work/results
    "$py" -IB -m unittest discover -s tests/final -p test_input_contract.py -v
    manifest="$PWD/docs/final/FD3_OUTPUTS.sha256"
    status=0
    (cd /work/results/analysis && sha256sum -c "$manifest") || status=1
    cmp docs/reviews/completion-matrix/figures/matrix.png /work/results/analysis/figures/matrix.png || status=1
    cmp docs/reviews/completion-matrix/figures/matrix.pdf /work/results/analysis/figures/matrix.pdf || status=1
    exit "$status"
  '
