#!/usr/bin/env bash
# P6 single campaign, P4 laboratory controls: management Gate A -> one start -> live Gate B -> writes.
# This script never provisions infrastructure or adopts/deletes P2/P3 resources.
set -euo pipefail
umask 077
: "${P4_CANDIDATE:?Set the isolated tested candidate directory}"
: "${P4_VALIDATION:?Set the successful isolated offline output directory}"
: "${P4_LIVE_PLAN:?Set the reviewed private LIVE_PLAN.json}"
: "${P4_RUN_ROOT:?Set a NEW private campaign directory}"
: "${P4_SCENARIO:?Set the frozen private development scenario JSON}"
[[ ! -e "$P4_RUN_ROOT" ]]
mkdir "$P4_RUN_ROOT"
: "${P6_READINESS:?Owner readiness record required}"
: "${P6_TASK_LEDGER:?Persistent task ledger required}"
: "${P6_PRICE_INVENTORY:?Reviewed public endpoint inventory required}"
: "${P6_PRICE_HASH:?Frozen verified price contract hash required}"
# This check precedes config loading and ANY Azure read.
"$P4_VALIDATION/venv/bin/python" "$P4_CANDIDATE/scripts/p6/check_gate.py" --live \
  --readiness "$P6_READINESS" --ledger "$P6_TASK_LEDGER" --candidate "$(cat "$P4_VALIDATION/tree.txt")" \
  --price-hash "$P6_PRICE_HASH" --plan "$P4_LIVE_PLAN"
# shellcheck source=/dev/null
source "$HOME/.local/state/reliops/azure/config.sh"
export PATH="$HOME/.local/state/reliops/azure/bin:$PATH"
export KUBECONFIG="$HOME/.local/state/reliops/azure/kubeconfig"
py="$P4_VALIDATION/venv/bin/python"
helm="$HOME/.local/state/reliops/tools/helm-v4.3.1/helm"
exec 9> "$HOME/.local/state/reliops/azure/operation.lock"
flock -n 9
exec 8> "$HOME/.local/state/reliops/azure/p4-live.lock"
flock -n 8
"$py" "$P4_CANDIDATE/scripts/p6/validate_candidate.py" "$P4_VALIDATION" > "$P4_RUN_ROOT/candidate-check.json"
# shellcheck source=/dev/null
source "$P4_CANDIDATE/scripts/p4/preflight.sh"
session=$(jq -r '.session' "$P4_LIVE_PLAN")
owner=$(jq -r '.owner' "$P4_LIVE_PLAN")
tree=$(cat "$P4_VALIDATION/tree.txt")
supervisor="$P4_CANDIDATE/scripts/p4"
p4_arm_cleanup() {
  export P4_CLOCK_ANCHOR="$P4_RUN_ROOT/clock-anchor.json"
  t0=$("$py" "$supervisor/elapsed.py" start "$P4_CLOCK_ANCHOR")
  printf '%s\n' "$t0" > "$P4_RUN_ROOT/T0"
  printf '%s\n' "$session" > "$P4_RUN_ROOT/session"
  stop_at=$((t0+5400))
  printf '%s\n' "$$" > "$P4_RUN_ROOT/supervisor.pid"
  nohup bash "$supervisor/watchdog.sh" "$P4_RUN_ROOT" "$P4_LIVE_PLAN" "$t0" "$$" > "$P4_RUN_ROOT/watchdog.txt" 2>&1 &
  watchdog_pid=$!
  trap closeout EXIT
  trap 'closeout 130' INT
  trap 'closeout 143' TERM
}
closeout() {
  local result=${1:-$?}
  trap - EXIT INT TERM
  date -u +%Y-%m-%dT%H:%M:%SZ > "$P4_RUN_ROOT/CLOSING"
  if [[ -n "${phase_pid:-}" ]] && kill -0 "$phase_pid" 2>/dev/null; then
    kill -TERM "$phase_pid"
    # Controller owns its fixed bounded reset; the independent watchdog remains armed.
    wait "$phase_pid" || result=1
  fi
  bash "$supervisor/stop.sh" "$P4_RUN_ROOT" "$P4_LIVE_PLAN" "$t0" || result=1
  if [[ -f "$P4_RUN_ROOT/STOPPED" ]]; then
    kill "$watchdog_pid" 2>/dev/null || true
  fi
  exit "$result"
}
p4_prepare_session
# The frozen P4 elapsed/watchdog/stop and ownership gates remain active.
pair_seconds=$("$py" -c 'from reliops.environment.p6_campaign import PAIR_SECONDS; print(PAIR_SECONDS)')
previous=()
retired=()
for attempt in 1 2; do
  [[ ! -e "$P4_RUN_ROOT/CLOSING" && ! -e "$P4_RUN_ROOT/STOP_REQUESTED" && ! -e "$P4_RUN_ROOT/STOPPED" ]]
  [[ $((stop_at-$(p4_now))) -ge "$pair_seconds" ]]
  for witness in 0 1; do
    [[ ! -e "$P4_RUN_ROOT/CLOSING" && ! -e "$P4_RUN_ROOT/STOP_REQUESTED" && $(p4_now) -lt "$stop_at" ]]
    index=$((2*(attempt-1)+witness))
    namespace=$(jq -er ".namespaces[$index]" "$P4_LIVE_PLAN")
    output="$P4_RUN_ROOT/cycle-$attempt-$witness"
    if [[ "$witness" == 0 ]]; then
      "$py" - "$P6_TASK_LEDGER" "$attempt" "$tree" "$namespace" <<'PYCODE'
import sys
from reliops.agent.direct_accounting import DirectLedger
ledger=DirectLedger(sys.argv[1])
try:ledger.admit_attempt(int(sys.argv[2]),sys.argv[3],sys.argv[4])
finally:ledger.close()
PYCODE
    fi
    jq -n --arg namespace "$namespace" --arg session "$session" --arg owner "$owner" --arg tree "$tree" \
      '{namespace:$namespace,session:$session,owner:$owner,candidate:$tree}' > "$output.intent.json"
    reset=()
    if [[ "$witness" == 1 ]]; then reset=(--reset-only); fi
    "$py" "$P4_CANDIDATE/scripts/p6/controller.py" --output "$output" --scenario "$P4_SCENARIO" \
      --kubeconfig "$KUBECONFIG" --helm "$helm" --chart "$P4_VALIDATION/source/socialNetwork/helm-chart/socialnetwork" \
      --client-runtime "$P4_VALIDATION/client" --gateway-runtime "$P4_VALIDATION/gateway" \
      --actor-runtime "$P4_VALIDATION/actor" --provider-runtime "$P4_VALIDATION/provider" \
      --credential /srv/reliops-archive/secrets/openai.env --task-ledger "$P6_TASK_LEDGER" \
      --readiness "$P6_READINESS" --price-inventory "$P6_PRICE_INVENTORY" --price-hash "$P6_PRICE_HASH" --attempt "$attempt" \
      --namespace "$namespace" --session "$session" --owner "$owner" --candidate "$tree" --admission-deadline "$stop_at" \
      "${previous[@]}" "${retired[@]}" "${reset[@]}" > "$output.stdout" 2> "$output.stderr" &
    phase_pid=$!
    printf '%s\n' "$phase_pid" > "$P4_RUN_ROOT/active-controller.pid"
    result=0
    wait "$phase_pid" || result=$?
    phase_pid=''
    rm "$P4_RUN_ROOT/active-controller.pid"
    printf '%s\n' "$result" > "$output.exit"
    [[ ! -e "$P4_RUN_ROOT/CLOSING" && ! -e "$P4_RUN_ROOT/STOP_REQUESTED" ]]
    flags=()
    if [[ "$witness" == 1 ]]; then flags=(--witness); fi
    "$py" "$P4_CANDIDATE/scripts/p6/attempt.py" "$output" "$result" "${flags[@]}" > "$output.disposition.json"
    classification=$(jq -r '.classification' "$output.disposition.json")
    if [[ "$witness" == 0 ]]; then
      [[ "$classification" == valid || "$classification" == recoverable_harness_defect ]]
      incident="$output"; disposition="$classification"
      previous=(--previous "$output"); retired=()
    else
      [[ "$classification" == witness ]]
      if [[ "$disposition" == valid ]]; then
        jq -n --arg incident "$incident" --arg witness "$output" --arg candidate "$tree" \
          '{engineering_episode_gate:true,incident:$incident,witness:$witness,candidate:$candidate,closeout_still_required:true}' > "$P4_RUN_ROOT/admission.json"
        break 2
      fi
      [[ "$attempt" == 1 ]]
      correction_end=$(( $(p4_now)+600 ))
      "$py" - "$P6_TASK_LEDGER" "$incident" "$output" <<'PYCODE'
import sys,time
from reliops.agent.direct_accounting import DirectLedger
ledger=DirectLedger(sys.argv[1])
try:ledger.append('direct_correction_window',deadline=time.monotonic()+600,
                 reset_verified=True,incident=sys.argv[2],witness=sys.argv[3])
finally:ledger.close()
PYCODE
      mkdir "$P4_RUN_ROOT/correction"
      jq -n --arg previous "$output" --arg tree "$tree" --argjson deadline "$correction_end" \
        '{state:"correction",healthy_reset_witness:$previous,candidate:$tree,deadline:$deadline}' > "$P4_RUN_ROOT/correction/waiting.json"
      ready="$P4_RUN_ROOT/correction/ready.json"
      while [[ ! -f "$ready" ]]; do
        [[ ! -e "$P4_RUN_ROOT/CLOSING" && ! -e "$P4_RUN_ROOT/STOP_REQUESTED" ]]
        [[ $(p4_now) -lt "$correction_end" && $((stop_at-$(p4_now))) -ge "$pair_seconds" ]]
        sleep 5
      done
      [[ $(p4_now) -lt "$correction_end" && ! -e "$P4_RUN_ROOT/CLOSING" ]]
      new_validation=$(jq -er '.validation' "$ready")
      "$py" "$P4_CANDIDATE/scripts/p6/correction.py" "$P4_VALIDATION" "$new_validation" "$ready" > "$P4_RUN_ROOT/correction/accepted.json"
      P4_VALIDATION="$new_validation"; P4_CANDIDATE="$P4_VALIDATION/candidate"; py="$P4_VALIDATION/venv/bin/python"
      "$py" "$P4_CANDIDATE/scripts/p6/validate_candidate.py" "$P4_VALIDATION" > "$P4_RUN_ROOT/correction/runtime-check.json"
      old_readiness="$P6_READINESS"
      tree=$(cat "$P4_VALIDATION/tree.txt")
      P6_READINESS="$P4_RUN_ROOT/correction/derived-readiness.json"
      "$py" - "$old_readiness" "$P6_READINESS" "$tree" <<'PYCODE'
import json,os,sys
from reliops.agent.authorization import validate
old,new,tree=sys.argv[1:]
record=validate(json.load(open(old)))
record['candidate']=tree
fd=os.open(new,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as stream:
 json.dump(record,stream,sort_keys=True);stream.flush();os.fsync(stream.fileno())
PYCODE
      previous=(); retired=(--retired "$output")
      "$py" "$P4_CANDIDATE/scripts/p6/check_gate.py" --live \
        --readiness "$P6_READINESS" --ledger "$P6_TASK_LEDGER" --candidate "$tree" \
        --price-hash "$P6_PRICE_HASH" --plan "$P4_LIVE_PLAN"
    fi
  done
done
