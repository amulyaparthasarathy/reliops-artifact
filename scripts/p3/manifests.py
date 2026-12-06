#!/usr/bin/env python3
"""Render task-owned namespaced RBAC/helper/NetworkPolicy; never applies it.
Helper ingress permits only the observed AKS Konnectivity tunnel Pod labels on
TCP/8080. Node exceptions remain; live peer evidence is required.
"""
import argparse
import json
import pathlib
import yaml
from reliops.gateway.contract import Binding
from reliops.gateway import helper

IMAGE = "docker.io/library/python:3.12.12-alpine3.22@sha256:848ba4413eb897e225159b8fc1b02094576cbae4aa73fc13142608ae2c8c0e32"

def rbac(b, owner, account):
    names = lambda kind: sorted(r.name for r in b.resources.values() if r.kind == kind)
    rules = [{"apiGroups": [group], "resources": [resource], "resourceNames": names(kind), "verbs": ["get"]}
             for kind, group, resource in (("Pod", "", "pods"), ("Service", "", "services"), ("Deployment", "apps", "deployments")) if names(kind)]
    rules += [{"apiGroups": [""], "resources": ["pods/log"], "resourceNames": names("Pod"), "verbs": ["get"]},
              {"apiGroups": [""], "resources": ["events"], "verbs": ["list"]},
              {"apiGroups": ["discovery.k8s.io"], "resources": ["endpointslices"], "verbs": ["list"]}]
    mutations = [r.name for r in b.resources.values() if r.mutable]
    if b.observation_contract == "p5-common-v1":
        rules += [{"apiGroups": [group], "resources": [resource], "verbs": ["list"]}
                  for group, resource in (("", "pods"), ("apps", "deployments"))]
    if mutations:
        rules.append({"apiGroups": [""], "resources": ["services"], "resourceNames": mutations, "verbs": ["patch"]})
    def grant(namespace, name, rules):
        meta = {"namespace": namespace, "name": name, "labels": {"reliops-owner": owner}}
        return [{"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": meta, "rules": rules},
                {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": meta,
                 "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": name},
                 "subjects": [{"kind": "ServiceAccount", "name": account, "namespace": b.helper_namespace}]}]
    return grant(b.namespace, account+"-read", rules) + grant(b.helper_namespace, account+"-proxy", [
        {"apiGroups": [""], "resources": ["pods/proxy"], "resourceNames": [b.helper_name], "verbs": ["get"]}])


def diagnostic(b, owner, bindings, denied_targets=()):
    labels = {"reliops-owner": owner, "reliops-role": "diagnostic", "reliops-helper": b.helper_name}
    meta = {"name": b.helper_name, "namespace": b.helper_namespace, "labels": labels}
    context = {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "runAsNonRoot": True,
               "runAsUser": 10001, "capabilities": {"drop": ["ALL"]}, "seccompProfile": {"type": "RuntimeDefault"}}
    container = {"name": "tcp", "image": IMAGE, "imagePullPolicy": "Always", "command": ["python3", "/code/helper.py", "/code/bindings.json"],
                 "ports": [{"name": "tcp", "containerPort": 8080, "protocol": "TCP"}], "securityContext": context,
                 "resources": {"requests": {"cpu": "10m", "memory": "32Mi", "ephemeral-storage": "16Mi"},
                               "limits": {"cpu": "100m", "memory": "64Mi", "ephemeral-storage": "32Mi"}},
                 "volumeMounts": [{"name": "code", "mountPath": "/code", "readOnly": True}]}
    egress = []
    for reference, target in bindings.items():
        if target["ports"] and reference not in denied_targets:
            public_labels = b.resources[reference].labels
            if not public_labels:
                raise ValueError("target has no public workload labels")
            egress.append({"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": b.namespace}},
                                    "podSelector": {"matchLabels": public_labels}}],
                           "ports": [{"protocol": "TCP", "port": p} for p in sorted(set(target["ports"].values()))]})
    # Omitting a target's rule is insufficient when another selector covers it.
    for reference in denied_targets:
        target_labels = b.resources[reference].labels
        for rule in egress:
            allowed = rule["to"][0]["podSelector"]["matchLabels"]
            if all(target_labels.get(k) == v for k, v in allowed.items()) and any(
                    p["port"] in bindings[reference]["ports"].values() for p in rule["ports"]):
                raise ValueError("negative target overlaps an allowed egress rule")
    return [{"apiVersion": "v1", "kind": "ConfigMap", "metadata": meta,
             "data": {"helper.py": pathlib.Path(helper.__file__).read_text(), "bindings.json": json.dumps(bindings)}},
            {"apiVersion": "v1", "kind": "Pod", "metadata": meta,
             "spec": {"automountServiceAccountToken": False, "restartPolicy": "Never", "activeDeadlineSeconds": 3600,
                      "containers": [container], "volumes": [{"name": "code", "configMap": {"name": b.helper_name}}]}},
            {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": meta,
             "spec": {"podSelector": {"matchLabels": labels}, "policyTypes": ["Ingress", "Egress"], "ingress": [{"from": [
                 {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
                  "podSelector": {"matchLabels": {"app": "konnectivity-agent", "component": "tunnel",
                                                   "kubernetes.azure.com/managedby": "aks"}}}],
                 "ports": [{"protocol": "TCP", "port": 8080}]}], "egress": egress}}]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binding", type=pathlib.Path)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--helper", action="store_true")
    parser.add_argument("--deny-target", action="append", default=[], help="P3 canary egress negative control only")
    args = parser.parse_args()
    b = Binding.model_validate(json.loads(args.binding.read_text()))
    docs = rbac(b, args.owner, args.account)
    if args.helper:
        bindings = {ref: {"uid": r.uid, "address": r.address, "ports": r.ports} for ref, r in b.resources.items()
                    if r.kind == "Pod" and r.role == "stateless" and r.address and r.ports}
        if args.deny_target and not b.namespace.startswith("p3-"):
            raise SystemExit("negative controls only on disposable P3 resources")
        if not set(args.deny_target) <= set(bindings):
            raise SystemExit("negative control target missing")
        docs += diagnostic(b, args.owner, bindings, args.deny_target)
    print(yaml.safe_dump_all(docs, sort_keys=False))


if __name__ == "__main__":
    main()
