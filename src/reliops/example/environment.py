"""Small in-memory Service and Pod, following the P3/P4 synthetic fixtures."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import secrets

from reliops.gateway.contract import Binding, digest


def binding(capability):
    now = datetime.now(UTC)
    return Binding(
        experiment_id="p6-development-v1", execution_profile="p6-openrouter-a-v2",
        actor="model_actor", session_id="synthetic_session", initialization_id="synthetic_init",
        episode_id="example_" + secrets.token_hex(8), namespace="example-local",
        phase="agent_diagnostic", time_floor=now.isoformat(),
        expires_at=(now + timedelta(minutes=2)).isoformat(),
        capability_sha256=digest(capability.encode()), precondition_key=secrets.token_hex(32),
        public_label_keys=["app"], prohibited_labels=[{"app": "database"}],
        helper_namespace="example-helper", helper_name="diagnostic",
        resources={
            "svc": dict(kind="Service", name="service", uid="svc-uid", role="stateless",
                        labels={}, ports={"tcp": 8080}, mutable=True),
            "pod": dict(kind="Pod", name="backend", uid="pod-uid", role="stateless",
                        labels={"app": "backend"}, address="192.0.2.1", containers=["app"],
                        ports={"tcp": 8080}),
        },
    )


class LocalAPI:
    retries = 0

    def __init__(self):
        self.service = {
            "kind": "Service", "metadata": {"name": "service", "uid": "svc-uid", "resourceVersion": "1"},
            "spec": {"type": "ClusterIP", "selector": {"app": "backend"},
                     "ports": [{"name": "tcp", "port": 8080, "targetPort": 31001}]},
        }
        self.pod = {
            "kind": "Pod", "metadata": {"name": "backend", "uid": "pod-uid", "labels": {"app": "backend"}},
            "spec": {"containers": [{"name": "app", "ports": [{"containerPort": 8080}]}]},
            "status": {"phase": "Running", "podIP": "192.0.2.1", "containerStatuses": [
                {"name": "app", "ready": True, "restartCount": 0, "state": {"running": {}}}]},
        }

    @property
    def destination(self):
        return self.service["spec"]["ports"][0]["targetPort"]

    def begin(self, deadline):
        self.deadline = deadline

    def get(self, resource):
        return deepcopy({"Service": self.service, "Pod": self.pod}[resource.kind])

    def listing(self, kind, query):
        if kind != "EndpointSlice" or query != {"labelSelector": "kubernetes.io/service-name=service"}:
            raise ValueError("unexpected synthetic read")
        return [{"metadata": {"ownerReferences": [{"uid": "svc-uid"}]},
                 "endpoints": [{"addresses": ["192.0.2.1"], "targetRef": {"name": "backend", "uid": "pod-uid"},
                                "conditions": {"ready": True}}],
                 "ports": [{"name": "tcp", "port": self.destination, "protocol": "TCP"}]}], False

    def diagnostic(self, target, port_ref):
        return dict(profile="tcp", target=target, port_ref=port_ref, uid="pod-uid",
                    address="192.0.2.1", result="reachable")

    def patch(self, resource, operations):
        meta = self.service["metadata"]
        expected = [{"op": "test", "path": "/metadata/" + key, "value": meta[key]}
                    for key in ("uid", "resourceVersion")]
        change = operations[-1]
        if (resource.uid != meta["uid"] or operations[:-1] != expected or
                (change["op"], change["path"]) != ("add", "/spec/ports/0/targetPort")):
            raise ValueError("unexpected synthetic patch")
        self.service["spec"]["ports"][0]["targetPort"] = change["value"]
        meta["resourceVersion"] = str(int(meta["resourceVersion"]) + 1)
        return deepcopy(self.service)
