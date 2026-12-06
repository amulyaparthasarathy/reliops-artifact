#!/usr/bin/env python3
"""Trusted live negative-test driver; fixed probes with the actual scoped token.
Not an agent tool. Outputs safe status codes, never token or raw API errors.
"""
import argparse
import json
import pathlib
import time
from reliops.gateway.contract import Binding
from reliops.gateway.kube import APIError, Connection, Kubernetes

parser = argparse.ArgumentParser()
parser.add_argument("config", type=pathlib.Path)
args = parser.parse_args()
b = Binding.model_validate(json.loads((args.config/"binding.json").read_text()))
c = json.loads((args.config/"connection.json").read_text())
c["token_file"] = str(args.config/"token")
c["ca_file"] = str(args.config/"ca.crt")
k = Kubernetes(Connection.model_validate(c), b)
results = []
def check(label, method, path, expected, body=None):
    k.begin(time.monotonic()+15)
    try:
        k.request(method, path, body=body)
        status = 200
    except APIError as exc:
        status = exc.status
    except Exception:
        status = 0
    passed = status in expected
    results.append({"test": label, "status": status, "expected": expected, "passed": passed})
    print(json.dumps(results[-1]), flush=True)

namespace = b.namespace
pod = next(r.name for r in b.resources.values() if r.kind == "Pod")
service = next(r.name for r in b.resources.values() if r.kind == "Service")
check("allowed_service_read", "GET", f"/api/v1/namespaces/{namespace}/services/{service}", [200])
for resource in ("secrets", "configmaps", "serviceaccounts"):
    check("denied_"+resource, "GET", f"/api/v1/namespaces/{namespace}/{resource}", [403])
for resource in ("roles", "rolebindings"):
    check("denied_"+resource, "GET", f"/apis/rbac.authorization.k8s.io/v1/namespaces/{namespace}/{resource}", [403])
check("denied_rbac_write", "POST", f"/apis/rbac.authorization.k8s.io/v1/namespaces/{namespace}/roles", [403], {})
check("denied_workload_write", "PATCH", f"/api/v1/namespaces/{namespace}/pods/{pod}", [403], [])
check("denied_delete", "DELETE", f"/api/v1/namespaces/{namespace}/pods/{pod}?dryRun=All", [403])
check("denied_nodes", "GET", "/api/v1/nodes", [403])
check("denied_cross_namespace", "GET", "/api/v1/namespaces/default/pods", [403])
for subresource in ("exec", "attach", "portforward"):
    check("denied_"+subresource, "POST", f"/api/v1/namespaces/{namespace}/pods/{pod}/{subresource}", [403])
base = f"/api/v1/namespaces/{b.helper_namespace}/pods/"
# An invalid helper contract must reach the helper using only the plain exact name.
check("plain_helper_reaches_contract", "GET", base+b.helper_name+"/proxy/tcp", [400])
for variant in (pod, "fixture-probe", "http:"+b.helper_name, b.helper_name+":8080", "http:"+b.helper_name+":8080", b.helper_name+":8081"):
    check("denied_proxy_"+variant, "GET", base+variant+"/proxy/tcp", [403])
for suffix in ("/", "/unsupported", "/tcp?profile=write&target=x&port_ref=80", "/tcp?profile=tcp&target=x&host=169.254.169.254"):
    check("helper_contract_"+suffix, "GET", base+b.helper_name+"/proxy"+suffix, [400])
check("denied_proxy_post", "POST", base+b.helper_name+"/proxy/tcp", [403])
print(json.dumps({"passed": sum(r["passed"] for r in results), "failed": sum(not r["passed"] for r in results), "total": len(results)}))
raise SystemExit(0 if all(r["passed"] for r in results) else 1)
