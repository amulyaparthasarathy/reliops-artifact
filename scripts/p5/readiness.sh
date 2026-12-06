#!/usr/bin/env bash
set -euo pipefail
umask 077
root=${P5_CAMPAIGN_ROOT:?}
plan=${P5_PLAN:?}
: "${P5_PY:?}" "${P5_CANDIDATE:?}"
"$P5_PY" -B "$P5_CANDIDATE/scripts/p5/trusted_env.py"
mkdir -m 700 "$root"
source "$HOME/.local/state/reliops/azure/config.sh"
"$P5_PY" -B "$P5_CANDIDATE/scripts/p5/trusted_env.py"
"$P5_PY" -B - "$plan" "$SUBSCRIPTION_ID" "$TENANT_ID" "$RESOURCE_GROUP" "$NODE_RESOURCE_GROUP" "$CLUSTER_NAME" <<'CHECK'
import json,sys
p=json.load(open(sys.argv[1]))
assert sys.argv[2]==p['subscription_id'] and sys.argv[3]==p['tenant_id']
assert sys.argv[4:]==['withheld-resource-group.invalid','withheld-node-resource-group.invalid','withheld-cluster-name.invalid']
CHECK
exec 9> "$HOME/.local/state/reliops/azure/operation.lock"
flock -n 9
exec 8> "$HOME/.local/state/reliops/azure/p4-live.lock"
flock -n 8
exec "$P5_PY" -B "$P5_CANDIDATE/scripts/p5/collect_readiness.py" --existing-root --standalone
