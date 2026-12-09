#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 5 ]]; then
  echo 'Usage: bash scripts/portable/verify-export.sh COMMIT GATEWAY_WHEELS PROVIDER_WHEELS PREPARED_JSON NEW_OUTSIDE_DIRECTORY' >&2
  exit 2
fi

revision=$(git rev-parse --verify --end-of-options "$1^{commit}")
repository=$(git rev-parse --show-toplevel)
gateway_wheels=$(realpath -e -- "$2")
provider_wheels=$(realpath -e -- "$3")
prepared=$(realpath -e -- "$4")
chart=$(jq -er .chart "$prepared")
helm=$(jq -er .helm "$prepared")
work=$(realpath -m -- "$5")
case "$work/" in "$repository/"*) echo 'Output must be outside the checkout' >&2; exit 2;; esac
mkdir -- "$work" "$work/checkout"
jq -e '{helm_sha256,chart_sha256,rendered_sha256} | select(all(.[];test("^[0-9a-f]{64}$")))' "$prepared" > "$work/identities.json"
git -C "$repository" archive "$revision" | tar -x -C "$work/checkout"
loader=()
if [[ -d /usr/lib64 ]]; then loader=(--symlink usr/lib64 /lib64); fi
touch "$work/empty-resolv.conf" "$work/empty-sitecustomize.py"

unshare -Urn bash -eu -c 'ip link set dev lo up; exec "$@"' verify bwrap "${loader[@]}" \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/sbin /sbin \
  --ro-bind /etc/os-release /etc/os-release --ro-bind "$work/empty-resolv.conf" /etc/resolv.conf \
  --ro-bind "$work/empty-sitecustomize.py" /etc/python3.12/sitecustomize.py \
  --proc /proc --dev /dev --tmpfs /tmp --dir /home/operator \
  --ro-bind "$gateway_wheels" /gateway-wheels --ro-bind "$provider_wheels" /provider-wheels \
  --ro-bind "$chart" /public-inputs/chart --ro-bind "$helm" /public-inputs/helm \
  --ro-bind "$work/identities.json" /public-inputs/identities.json \
  --bind "$work" /work --chdir /work/checkout --clearenv \
  --setenv LANG C.UTF-8 --setenv HOME /home/operator --setenv PATH /usr/bin:/bin \
  --setenv PIP_CONFIG_FILE /dev/null --setenv PIP_DISABLE_PIP_VERSION_CHECK 1 \
  --setenv GIT_CONFIG_NOSYSTEM 1 --setenv PORTABLE_TEST_COMMIT "$revision" \
  /bin/bash -eu -o pipefail -c '
    test ! -e .git && test ! -e /workspace && test ! -e /state
    python3.12 -c "import socket; assert [name for _, name in socket.if_nameindex()] == [\"lo\"]"
    printf "Portable integration, commit %s\n" "$PORTABLE_TEST_COMMIT"
    uname -smr
    cat /etc/os-release
    python3.12 -V
    provider_lock=$(python3.12 -IB scripts/portable/operator_host.py)
    sha256sum requirements-p3.lock "$provider_lock"
    python3.12 -m venv /work/runtime
    python3.12 -m venv /work/provider
    /work/runtime/bin/python -m pip install --report /work/runtime-install.json --quiet --only-binary=:all: --no-index --find-links=/gateway-wheels -r requirements-p3.lock
    /work/provider/bin/python -m pip install --report /work/provider-install.json --quiet --only-binary=:all: --no-index --find-links=/provider-wheels --require-hashes -r "$provider_lock"
    /work/runtime/bin/python -m pip install --quiet --no-deps --no-build-isolation --no-index .
    /work/runtime/bin/python -m pip check
    /work/provider/bin/python -m pip check
    /work/provider/bin/python -IB -c "import importlib.util as u; assert u.find_spec(\"kubernetes\") is None and u.find_spec(\"reliops\") is None"
    (cd /work && runtime/bin/reliops-example example)
    jq -e ".first_request_support.classification == \"unsupported\" and .recovery_fixture_grade.verified_recovery == true" \
      /work/example/probe-after-repair/result.json
    for suite in "p4 test_scoring.py" "m12 test_recovery.py" "p7 test_memory_delivery.py"; do
      read -r directory pattern <<< "$suite"
      /work/runtime/bin/python -IB -m unittest discover -s "tests/$directory" -p "$pattern" -v
    done
    sample=configs/examples/azure-installation.example.json
    installer=(/work/runtime/bin/python -IB scripts/portable/installation.py)
    "${installer[@]}" check --config "$sample" | jq -e ".application_pins.image_count == 9"
    "${installer[@]}" plan --config "$sample" | jq -e \
      ".node_pool.name == \"system\" and .config.node_count == 2 and .config.architecture == \"amd64\""
    export PORTABLE_PROVIDER_PYTHON=/work/provider/bin/python PORTABLE_PUBLIC_INPUTS=/public-inputs
    /work/runtime/bin/python -IB -m unittest discover -s tests/portable -p "test_*.py" -v
  '
