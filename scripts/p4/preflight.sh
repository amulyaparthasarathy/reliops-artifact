#!/usr/bin/env bash
# shellcheck disable=SC2154
# Caller supplies py, helm and t0 after the appropriate gates.
# Sourced trusted supervisor. Gate A has no Kubernetes/Helm dependency.
p4_now() {
  "$py" "$P4_CANDIDATE/scripts/p4/elapsed.py" now "${P4_CLOCK_ANCHOR:-}" || printf '%s\n' 922337203685477000
}

p4_run() {
  local label=$1 seconds=$2 result=0; shift 2
  local prefix="$P4_RUN_ROOT/commands/$label"
  mkdir -p "$P4_RUN_ROOT/commands"
  [[ ! -e "$prefix.command.json" ]] || return 1
  "$py" - "$@" > "$prefix.command.json" <<'PY'
import json,sys
print(json.dumps(sys.argv[1:]))
PY
  date -u +%Y-%m-%dT%H:%M:%SZ > "$prefix.start"
  timeout --signal=TERM --kill-after=5 "$seconds" "$@" > "$prefix.stdout" 2> "$prefix.stderr" || result=$?
  printf '%s\n' "$result" > "$prefix.exit"
  P4_LAST_OUT="$prefix.stdout"
  return "$result"
}

p4_read() {
  local label=$1; shift
  p4_run "$label" 60 "$@" || return $?
  cp "$P4_LAST_OUT" "$P4_RUN_ROOT/$label.json"
}

p4_gate_a() {
  p4_read account az account show
  p4_read user az ad signed-in-user show
  p4_read aks-before az aks show --subscription "$SUBSCRIPTION_ID" -g "$RESOURCE_GROUP" -n "$CLUSTER_NAME"
  p4_read activity-before az monitor activity-log list --subscription "$SUBSCRIPTION_ID" -g "$RESOURCE_GROUP" --offset 3d --max-events 1000
  "$py" "$P4_CANDIDATE/scripts/p4/preflight.py" A "$P4_LIVE_PLAN" "$P4_RUN_ROOT" "$SUBSCRIPTION_ID" "$TENANT_ID" > "$P4_RUN_ROOT/gate-a.json"
}

p4_start_and_gate_b() {
  [[ -f "$P4_RUN_ROOT/gate-a.json" ]]
  local startup_seconds=1800
  if declare -F p4_startup_seconds > /dev/null; then startup_seconds=$(p4_startup_seconds); fi
  local power ready=0 attempt=0 access_deadline=$((t0+startup_seconds)) remaining
  [[ $(p4_now) -lt "$access_deadline" ]] || return 1
  power=$(jq -r '.power' "$P4_RUN_ROOT/gate-a.json")
  if [[ "$power" == Stopped ]]; then
    # Optional P5 task-wide reserve; failure must precede the native dispatch.
    if declare -F p4_before_start > /dev/null; then p4_before_start; fi
    printf '1\n' > "$P4_RUN_ROOT/startup-count"
    # A nonzero/timeout result may have been accepted. Poll, never resubmit.
    p4_run start 90 az aks start --subscription "$SUBSCRIPTION_ID" --resource-group "$RESOURCE_GROUP" --name "$CLUSTER_NAME" --no-wait || true
  else
    [[ "$power" == Running ]]
    printf '0\n' > "$P4_RUN_ROOT/startup-count"
  fi
  while [[ $(p4_now) -lt $((access_deadline-180)) ]]; do
    attempt=$((attempt+1))
    if p4_read "aks-poll-$attempt" az aks show --subscription "$SUBSCRIPTION_ID" -g "$RESOURCE_GROUP" -n "$CLUSTER_NAME"; then
      if jq -e '.powerState.code=="Running" and .provisioningState=="Succeeded"' "$P4_RUN_ROOT/aks-poll-$attempt.json" > /dev/null; then
        cp "$P4_RUN_ROOT/aks-poll-$attempt.json" "$P4_RUN_ROOT/aks-running.json"
        ready=1; break
      fi
    fi
    sleep 15
  done
  [[ "$ready" == 1 ]]
  if declare -F p4_before_api_access > /dev/null; then p4_before_api_access; fi
  if declare -F p4_user_credentials > /dev/null; then
    p4_user_credentials
  else
    p4_run credentials 60 az aks get-credentials --subscription "$SUBSCRIPTION_ID" --resource-group "$RESOURCE_GROUP" --name "$CLUSTER_NAME" --file "$KUBECONFIG" --overwrite-existing
  fi
  chmod 600 "$KUBECONFIG"
  p4_run kubelogin 30 kubelogin convert-kubeconfig --kubeconfig "$KUBECONFIG" -l azurecli
  # Optional versioned P5 trusted-context check, before any exec-auth consumer.
  if declare -F p4_validate_exec_auth > /dev/null; then p4_validate_exec_auth; fi
  local kube=(kubectl --kubeconfig "$KUBECONFIG" --context withheld-cluster-name.invalid --request-timeout=20s)
  ready=0; attempt=0
  while [[ $(p4_now) -lt $((access_deadline-120)) ]]; do
    attempt=$((attempt+1))
    p4_run "dns-$attempt" 20 getent ahosts "$(jq -r '.fqdn' "$P4_RUN_ROOT/aks-running.json")" || true
    if p4_run "readyz-$attempt" 30 "${kube[@]}" get --raw=/readyz; then
      if [[ $(cat "$P4_LAST_OUT") == ok ]]; then ready=1; break; fi
    fi
    sleep 15
  done
  [[ "$ready" == 1 ]]
  remaining=$((access_deadline-$(p4_now)))
  [[ "$remaining" -gt 0 ]]
  # A versioned engineering cleanup must finish before the unchanged Gate B.
  if declare -F p4_before_gate_b > /dev/null; then p4_before_gate_b; fi
  # Gate B's group of individually bounded reads also has one overall deadline.
  p4_gate_b_reads "$access_deadline"
  "$py" -B "$P4_CANDIDATE/scripts/p4/preflight.py" B "$P4_LIVE_PLAN" "$P4_RUN_ROOT" > "$P4_RUN_ROOT/gate-b.json"
  [[ $(p4_now) -lt "$access_deadline" ]]
}

p4_gate_b_reads() {
  local deadline=$1 label
  local kube=(kubectl --kubeconfig "$KUBECONFIG" --context withheld-cluster-name.invalid --request-timeout=20s)
  for label in context nodes namespaces-before releases-before resources-before system-pods; do
    [[ $(p4_now) -lt $((deadline-60)) ]] || return 1
    case "$label" in
      context) p4_read "$label" "${kube[@]}" config view --minify -o json ;;
      nodes) p4_read "$label" "${kube[@]}" get nodes -o json ;;
      namespaces-before) p4_read "$label" "${kube[@]}" get namespaces -o json ;;
      releases-before) p4_read "$label" "$helm" --kubeconfig "$KUBECONFIG" --kube-context withheld-cluster-name.invalid list -A -o json ;;
      resources-before) p4_read "$label" "${kube[@]}" get pods,deployments,statefulsets,daemonsets,jobs,cronjobs,services,configmaps,secrets,serviceaccounts,roles,rolebindings,networkpolicies,persistentvolumeclaims,leases -A -o json ;;
      system-pods) p4_read "$label" "${kube[@]}" get pods -n kube-system -o json ;;
    esac
  done
}

p4_prepare_session() {
  p4_gate_a
  # The caller installs independent watchdog + cleanup before the single start.
  p4_arm_cleanup
  p4_start_and_gate_b
  jq -e '.passed==true and .gate=="B"' "$P4_RUN_ROOT/gate-b.json" > /dev/null
}
