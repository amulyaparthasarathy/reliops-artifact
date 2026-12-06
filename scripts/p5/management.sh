#!/usr/bin/env bash
# Trusted finite supervisor adapter. Never invoke without fresh owner approval.
set -euo pipefail
umask 077
mode=${1:?A, start, or stop}
: "${P5_PLAN:?}" "${P5_CAMPAIGN_ROOT:?}" "${P5_CANDIDATE:?}" "${P5_PY:?}"
if [[ "$mode" == A || "$mode" == start ]]; then
  "$P5_PY" -I -B "$P5_CANDIDATE/scripts/p5/startup_inputs.py" "$P5_PLAN"
fi
"$P5_PY" -B "$P5_CANDIDATE/scripts/p5/trusted_env.py"
# Existing trusted configuration is used only in a separately authorized live run.
source "$HOME/.local/state/reliops/azure/config.sh"
# Match the exact approved nonsecret target before any management command.
"$P5_PY" - "$P5_PLAN" "$SUBSCRIPTION_ID" "$TENANT_ID" "$RESOURCE_GROUP" "$NODE_RESOURCE_GROUP" "$CLUSTER_NAME" <<'PYCODE'
import json,sys
p=json.load(open(sys.argv[1]))
if p['subscription_id']!=sys.argv[2] or p['tenant_id']!=sys.argv[3]:
    raise SystemExit('approved target differs from installed configuration')
if sys.argv[4:]!=['withheld-resource-group.invalid','withheld-node-resource-group.invalid','withheld-cluster-name.invalid']:
    raise SystemExit('approved resource scope differs from installed configuration')
PYCODE
"$P5_PY" -B "$P5_CANDIDATE/scripts/p5/trusted_env.py"
export P4_CANDIDATE="$P5_CANDIDATE" P4_RUN_ROOT="$P5_CAMPAIGN_ROOT" P4_LIVE_PLAN="$P5_PLAN"
export P4_CLOCK_ANCHOR="$P5_CAMPAIGN_ROOT/clock-anchor.json"
py="$P5_PY"
helm="$HOME/.local/state/reliops/tools/helm-v4.3.1/helm"
t0=$("$py" -c 'import json,sys; print(int(json.load(open(sys.argv[1]))["wall"]))' "$P4_CLOCK_ANCHOR")
# P4/P6 callers keep their 1800-second default. Only a validated P5 plan opts in.
P4_STARTUP_SECONDS=$("$P5_PY" -I -B -c 'import json,sys;sys.path.insert(0,sys.argv[1]);from publication_policy import seconds;print(seconds(json.load(open(sys.argv[2]))))' "$P5_CANDIDATE/scripts/p5" "$P5_PLAN")
source "$P5_CANDIDATE/scripts/p4/preflight.sh"
p4_startup_seconds() { printf '%s\n' "$P4_STARTUP_SECONDS"; }
p4_before_start() {
  "$P5_PY" -I -B -c 'import json,sys;sys.path.insert(0,sys.argv[1]);import task_budget,pathlib;p=pathlib.Path(sys.argv[2]);v=json.loads(p.read_bytes());task_budget.before_start(v,p,pathlib.Path(sys.argv[3])) if "task_budget" in v or v.get("managed_lifecycle",{}).get("version")=="p5-managed-lifecycle-v2" else None' "$P5_CANDIDATE/scripts/p5" "$P5_PLAN" "$P5_CAMPAIGN_ROOT"
}
p4_before_gate_b() {
  "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/m2_doc_cleanup.py" "$P5_PLAN" "$P5_CAMPAIGN_ROOT"
}
p4_before_api_access() {
  "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/m2_access_route.py" "$P5_PLAN" "$P5_CAMPAIGN_ROOT"
}
p4_validate_exec_auth() {
  "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/trusted_env.py" exec-auth
}
version=$("$P5_PY" -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$P5_PLAN")
if [[ "$version" == p5-execution-plan-v7 ]]; then
  p4_user_credentials() {
    local code=0
    local args=(az aks get-credentials --subscription "$SUBSCRIPTION_ID" --resource-group "$RESOURCE_GROUP" --name "$CLUSTER_NAME" --file "$KUBECONFIG" --overwrite-existing)
    "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/startup_accounting.py" intent "${args[@]}"
    p4_run credentials 60 "${args[@]}" || code=$?
    "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/startup_accounting.py" result "$code"
    return "$code"
  }
fi
case "$mode" in
  A)
    "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/m2_access_route.py" "$P5_PLAN" "$P5_CAMPAIGN_ROOT" --preflight
    "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/collect_readiness.py" --existing-root ;;
  start) p4_start_and_gate_b ;;
  refresh)
    [[ "$P4_STARTUP_SECONDS" == 2700 ]]
    P4_RUN_ROOT="$P5_CAMPAIGN_ROOT/prospective-startup/application"
    mkdir "$P4_RUN_ROOT"
    cp "$P5_CAMPAIGN_ROOT/prospective-startup/aks-before.json" "$P4_RUN_ROOT/aks-running.json"
    p4_gate_b_reads "$((t0+P4_STARTUP_SECONDS))"
    "$py" -B "$P4_CANDIDATE/scripts/p4/preflight.py" B "$P4_LIVE_PLAN" "$P4_RUN_ROOT" > "$P4_RUN_ROOT/gate-b.json"
    [[ $(p4_now) -lt $((t0+P4_STARTUP_SECONDS)) ]] ;;

  stop)
    version=$("$P5_PY" -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$P5_PLAN")
    if [[ "$version" == p5-execution-plan-v6 || "$version" == p5-execution-plan-v7 ]]; then
      "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/prospective_stop.py"
    elif [[ "$version" == p5-execution-plan-v4 || "$version" == p5-execution-plan-v5 ]]; then
      "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/stop_v2.py"
    else
      bash "$P5_CANDIDATE/scripts/p4/stop.sh" "$P5_CAMPAIGN_ROOT" "$P5_PLAN" "$t0"
    fi ;;
  *) exit 2 ;;
esac
