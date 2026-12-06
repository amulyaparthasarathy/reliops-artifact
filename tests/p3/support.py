import copy
import secrets
from datetime import datetime, timedelta, timezone
from reliops.gateway.contract import Binding, digest
from reliops.gateway.kube import APIError

CAP = "synthetic-capability-" + "x" * 40


def binding(episode="ep_test", phase="p3_validation"):
    return Binding.model_validate({
        "experiment_id": "p3", "session_id": "session_test", "initialization_id": "init_test",
        "episode_id": episode, "namespace": "p3-test", "actor": "deterministic_client", "phase": phase,
        "time_floor": (datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat(),
        "expires_at": (datetime.now(timezone.utc)+timedelta(minutes=30)).isoformat(),
        "capability_sha256": digest(CAP.encode()), "precondition_key": secrets.token_hex(32),
        "public_label_keys": ["app", "app.kubernetes.io/name"],
        "prohibited_labels": [{"app": "database"}, {"app": "diagnostic"}],
        "helper_namespace": "p3-helper", "helper_name": "diagnostic",
        "resources": {
            "svc": {"kind": "Service", "name": "service", "uid": "svc-uid", "role": "stateless", "labels": {}, "ports": {"tcp": 8080}, "mutable": True},
            "pod": {"kind": "Pod", "name": "app-pod", "uid": "pod-uid", "role": "stateless", "labels": {"app": "app"}, "ports": {"tcp": 8080}, "containers": ["app"], "address": "10.240.1.2"},
            "deploy": {"kind": "Deployment", "name": "app", "uid": "deploy-uid", "role": "stateless", "labels": {"app": "app"}, "ports": {"tcp": 8080}}
        }})


class FakeAPI:
    def __init__(self):
        meta = {"name": "service", "uid": "svc-uid", "resourceVersion": "1",
                "annotations": {"hidden-treatment": "CANARY"}, "managedFields": ["CANARY"]}
        self.service = {"kind": "Service", "metadata": meta, "spec": {"type": "ClusterIP", "selector": {"app": "app"},
            "ports": [{"name": "tcp", "port": 8080, "targetPort": 8080}]}}
        self.pod = {"kind": "Pod", "metadata": {"name": "app-pod", "uid": "pod-uid", "labels": {"app": "app", "hidden-treatment": "CANARY"}},
                    "spec": {"containers": [{"name": "app", "env": [{"name": "TOKEN", "value": "CANARY"}], "ports": [{"containerPort": 8080}]}]},
                    "status": {"phase": "Running", "podIP": "10.240.1.2", "hostIP": "CANARY"}}
        self.deployment = {"kind": "Deployment", "metadata": {"name": "app", "uid": "deploy-uid", "labels": {"app": "app"}},
                           "spec": {"replicas": 1, "template": {"spec": self.pod["spec"]}}, "status": {"readyReplicas": 1}}
        self.patches, self.gets, self.retries = 0, 0, 0
        self.mode = "ok"
        self.log_text = "connection refused port 8080\npassword=CANARY\nheldout answer CANARY"

    def begin(self, deadline, **raw_options):
        self.raw_options = raw_options
        self.deadline = deadline
        self.retries = 0

    def get(self, resource):
        self.gets += 1
        return copy.deepcopy({"Service": self.service, "Pod": self.pod, "Deployment": self.deployment}[resource.kind])

    def patch(self, resource, patch):
        self.patches += 1
        if self.mode == "race":
            self.service["metadata"]["resourceVersion"] = "2"
        if self.mode == "timeout":
            raise TimeoutError()
        if patch[1]["value"] != self.service["metadata"]["resourceVersion"]:
            raise APIError(409)
        change = patch[-1]
        if change["path"] == "/spec/selector":
            self.service["spec"]["selector"] = change["value"]
        else:
            self.service["spec"]["ports"][0]["targetPort"] = change["value"]
        self.service["metadata"]["resourceVersion"] = str(int(self.service["metadata"]["resourceVersion"]) + 1)
        if self.mode == "applied_timeout":
            raise TimeoutError()
        return copy.deepcopy(self.service)

    def listing(self, kind, query=None):
        if kind == "Event":
            return [{"involvedObject": {"uid": "pod-uid"}, "eventTime": datetime.now(timezone.utc).isoformat(),
                     "message": "connection refused\ntoken=CANARY", "reason": "Unreachable"},
                    {"involvedObject": {"uid": "hidden"}, "message": "CANARY"}], False
        return [{"metadata": {"ownerReferences": [{"uid": "svc-uid"}]},
                 "endpoints": [{"addresses": ["10.240.1.2"], "targetRef": {"uid": "pod-uid", "name": "app-pod"},
                                "conditions": {"ready": True}, "nodeName": "CANARY"}],
                 "ports": [{"name": "tcp", "port": 8080, "protocol": "TCP"}]}], False

    def logs(self, *args):
        return self.log_text

    def diagnostic(self, target, port_ref):
        return {"profile": "tcp", "target": target, "port_ref": port_ref, "uid": "pod-uid", "address": "10.240.1.2", "result": "reachable", "private": "CANARY"}
