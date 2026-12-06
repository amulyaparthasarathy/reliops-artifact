#!/usr/bin/env bash
# One dedicated campaign: management Gate A -> one start -> live Gate B -> writes.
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
"$py" "$P4_CANDIDATE/scripts/p4/validate_candidate.py" "$P4_VALIDATION" > "$P4_RUN_ROOT/candidate-check.json"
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
# The supervisor stays immutable. A corrected controller/runtime is installed only
# after an exported failed attempt, its healthy reset witness and candidate checks.
previous=()
retired=()
streak=()
cycle=0
correction=0
witness=0
while true; do
  [[ ! -e "$P4_RUN_ROOT/CLOSING" && ! -e "$P4_RUN_ROOT/STOP_REQUESTED" && ! -e "$P4_RUN_ROOT/STOPPED" ]]
  needed=2115
  if [[ "$witness" == 1 ]]; then needed=1875; fi
  [[ $((stop_at-$(p4_now))) -ge "$needed" ]]
  cycle=$((cycle+1))
  output="$P4_RUN_ROOT/cycle-$cycle"
  # Additional serial names are authorized. Persist intent before any creation;
  # the controller independently checks absence and records the actual UID.
  namespace=$(jq -r ".namespaces[$((cycle-1))] // empty" "$P4_LIVE_PLAN")
  if [[ -z "$namespace" ]]; then namespace="reliops-p4-$(openssl rand -hex 10)"; fi
  jq -n --arg namespace "$namespace" --arg session "$session" --arg owner "$owner" --arg tree "$tree" \
    '{namespace:$namespace,session:$session,owner:$owner,candidate:$tree}' > "$output.intent.json"
  reset=()
  if [[ "$witness" == 1 ]]; then reset=(--reset-only); fi
  "$py" "$P4_CANDIDATE/scripts/p4/controller.py" --output "$output" --scenario "$P4_SCENARIO" \
    --kubeconfig "$KUBECONFIG" --helm "$helm" --chart "$P4_VALIDATION/source/socialNetwork/helm-chart/socialnetwork" \
    --client-runtime "$P4_VALIDATION/client" --gateway-runtime "$P4_VALIDATION/gateway" \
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
  "$py" "$supervisor/attempt.py" "$output" "$result" "${flags[@]}" > "$output.disposition.json"
  disposition=$(jq -r '.classification' "$output.disposition.json")
  case "$disposition" in
    passed)
      streak+=("$output")
      previous=(--previous "$output"); retired=()
      if [[ ${#streak[@]} == 3 ]]; then witness=1; fi
      ;;
    recoverable)
      # Do not debug while a protected predecessor reset clock is running.
      streak=(); previous=(--previous "$output"); retired=(); witness=1
      ;;
    witness)
      if [[ ${#streak[@]} == 3 ]]; then
        "$py" "$P4_CANDIDATE/scripts/p4/admit.py" --candidate "$tree" "${streak[@]}" "$output" > "$P4_RUN_ROOT/admission.json"
        break
      fi
      correction=$((correction+1))
      correction_end=$(( $(p4_now)+600 ))
      mkdir -p "$P4_RUN_ROOT/corrections"
      jq -n --arg previous "$output" --arg tree "$tree" --argjson deadline "$correction_end" \
        '{state:"correction",healthy_reset_witness:$previous,candidate:$tree,deadline:$deadline}' > "$P4_RUN_ROOT/corrections/$correction.waiting.json"
      ready="$P4_RUN_ROOT/corrections/$correction.ready.json"
      while [[ ! -f "$ready" ]]; do
        [[ ! -e "$P4_RUN_ROOT/CLOSING" && ! -e "$P4_RUN_ROOT/STOP_REQUESTED" ]]
        [[ $(p4_now) -lt "$correction_end" && $((stop_at-$(p4_now))) -ge 2115 ]]
        sleep 5
      done
      [[ ! -e "$P4_RUN_ROOT/CLOSING" && ! -e "$P4_RUN_ROOT/STOP_REQUESTED" && $(p4_now) -lt "$correction_end" ]]
      new_validation=$(jq -er '.validation' "$ready")
      "$py" "$supervisor/correction.py" "$P4_VALIDATION" "$new_validation" "$ready" > "$P4_RUN_ROOT/corrections/$correction.accepted.json"
      P4_VALIDATION="$new_validation"; P4_CANDIDATE="$P4_VALIDATION/candidate"; py="$P4_VALIDATION/venv/bin/python"
      "$py" "$P4_CANDIDATE/scripts/p4/validate_candidate.py" "$P4_VALIDATION" > "$P4_RUN_ROOT/corrections/$correction.runtime-check.json"
      tree=$(cat "$P4_VALIDATION/tree.txt")
      previous=(); retired=(--retired "$output"); witness=0
      ;;
    *) echo 'Terminal attempt: see private disposition; admissions closed' >&2; exit 1 ;;
  esac
done
