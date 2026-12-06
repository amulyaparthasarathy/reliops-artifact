#!/usr/bin/env bash
# Independent bounded watchdog; no cluster stop without the owner check in stop.sh.
set -euo pipefail
root=${1:?private campaign root}
plan=${2:?private reviewed plan}
t0=${3:?campaign epoch}
supervisor_pid=${4:?supervisor process identity}
p4_now() {
  python3 "$(dirname -- "$0")/elapsed.py" now "$root/clock-anchor.json" || printf '%s\n' 922337203685477000
}
trap '' HUP
while [[ $(p4_now) -lt $((t0+5400)) ]]; do
  [[ ! -f "$root/STOPPED" ]] || exit 0
  # A vanished trusted supervisor is terminal even before the minute-90 cutoff.
  kill -0 "$supervisor_pid" 2>/dev/null || break
  [[ ! -f "$root/CLOSING" ]] || break
  sleep 15
done
date -u +%Y-%m-%dT%H:%M:%SZ > "$root/CLOSING"
if [[ -f "$root/active-controller.pid" ]]; then
  pid=$(cat "$root/active-controller.pid")
  # Reject PID reuse: only this session's controller command may be signaled.
  if [[ -r "/proc/$pid/cmdline" ]] && tr '\0' ' ' < "/proc/$pid/cmdline" | rg -F -- "$root/cycle-" > /dev/null; then
    kill -TERM "$pid"
  fi
fi
# Allow the fixed eight-minute owned reset phase, then explicitly stop compute.
for _ in {1..32}; do
  [[ ! -f "$root/STOPPED" ]] || exit 0
  sleep 15
done
bash "$(dirname -- "$0")/stop.sh" "$root" "$plan" "$t0"
