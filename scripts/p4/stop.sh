#!/usr/bin/env bash
# Explicit stop of a verified same-owner campaign, with independent readbacks.
set -euo pipefail
umask 077
root=${1:?private campaign root}
plan=${2:?private reviewed plan}
t0=${3:?campaign epoch}
# shellcheck source=/dev/null
source "$HOME/.local/state/reliops/azure/config.sh"
p4_now() {
  python3 "$(dirname -- "$0")/elapsed.py" now "$root/clock-anchor.json" || printf '%s\n' 922337203685477000
}
exec 7> "$root/stop.lock"
flock 7
[[ -e "$root/CLOSING" ]] || date -u +%Y-%m-%dT%H:%M:%SZ > "$root/CLOSING"
[[ ! -f "$root/STOPPED" ]] || exit 0
[[ ! -f "$root/CONCURRENCY_BLOCKED" ]] || { echo "Competing session: owner must resolve billable state" >&2; exit 1; }
attempt=$(mktemp -d "$root/stop-XXXXXXXX")
timeout 60 az ad signed-in-user show > "$attempt/user.json"
timeout 60 az monitor activity-log list --subscription "$SUBSCRIPTION_ID" -g "$RESOURCE_GROUP" --offset 3h --max-events 1000 > "$attempt/activity.json"
timeout 60 az aks show --subscription "$SUBSCRIPTION_ID" -g "$RESOURCE_GROUP" -n "$CLUSTER_NAME" > "$attempt/before.json"
python3 - "$plan" "$attempt" "$t0" <<'PY'
import datetime,hashlib,json,pathlib,sys
if not __debug__: raise SystemExit('Run ownership gates without Python optimization')
plan=json.loads(pathlib.Path(sys.argv[1]).read_text()); root=pathlib.Path(sys.argv[2]); read=lambda n:json.loads((root/n).read_text())
user=read('user.json')['id']; assert hashlib.sha256(user.encode()).hexdigest()==plan['user_object_id_sha256']
cluster=read('before.json'); assert cluster['name']=='withheld-cluster-name.invalid' and cluster['nodeResourceGroup']=='withheld-node-resource-group.invalid'
for event in read('activity.json'):
 stamp=datetime.datetime.fromisoformat(event['eventTimestamp'].replace('Z','+00:00')).timestamp()
 if stamp<float(sys.argv[3]) or event.get('resourceType',{}).get('value','').lower()!='microsoft.containerservice/managedclusters': continue
 claims=event.get('claims',{}); caller=claims.get('http://schemas.microsoft.com/identity/claims/objectidentifier',claims.get('oid'))
 assert caller==user, 'Foreign/unknown operator activity: fail closed; owner must resolve billable state'
PY
if [[ ! -f "$root/STOP_REQUESTED" ]]; then
  date -u +%Y-%m-%dT%H:%M:%SZ > "$root/STOP_REQUESTED"
  # A timeout/nonzero result may be accepted; never replay the lifecycle write.
  stop_result=0
  timeout 90 az aks stop --subscription "$SUBSCRIPTION_ID" -g "$RESOURCE_GROUP" -n "$CLUSTER_NAME" --no-wait > "$attempt/stop.stdout" 2> "$attempt/stop.stderr" || stop_result=$?
  printf '%s\n' "$stop_result" > "$attempt/stop.exit"
fi
for index in {1..80}; do
  [[ $(p4_now) -lt $((t0+7200)) ]]
  timeout 60 az aks show --subscription "$SUBSCRIPTION_ID" -g "$RESOURCE_GROUP" -n "$CLUSTER_NAME" > "$attempt/aks-$index.json"
  if jq -e '.powerState.code=="Stopped" and .provisioningState=="Succeeded"' "$attempt/aks-$index.json" > /dev/null; then break; fi
  [[ "$index" -lt 80 ]]
  sleep 15
done
# Separate reads, not just the successful stop request or its poll.
timeout 60 az aks show --subscription "$SUBSCRIPTION_ID" -g "$RESOURCE_GROUP" -n "$CLUSTER_NAME" > "$attempt/independent-aks.json"
timeout 60 az vmss list --subscription "$SUBSCRIPTION_ID" -g "$NODE_RESOURCE_GROUP" > "$attempt/independent-vmss.json"
jq -e '.powerState.code=="Stopped" and .provisioningState=="Succeeded"' "$attempt/independent-aks.json" > /dev/null
jq -e 'length==1 and .[0].sku.capacity==0' "$attempt/independent-vmss.json" > /dev/null
timeout 60 az resource list --subscription "$SUBSCRIPTION_ID" -g "$NODE_RESOURCE_GROUP" > "$attempt/retained-resources.json"
date -u +%Y-%m-%dT%H:%M:%SZ > "$root/STOPPED"
