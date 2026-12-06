#!/usr/bin/env python3
"""Render two harmless equivalent TCP/HTTP servers and a ClusterIP Service."""
import argparse
import yaml
from manifests import IMAGE

parser = argparse.ArgumentParser()
parser.add_argument("namespace")
parser.add_argument("owner")
args = parser.parse_args()
if not args.namespace.startswith("p3-"):
    raise SystemExit("opaque P3 namespace required")
owner = {"reliops-owner": args.owner}
code = '''import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"healthy canary")
    def log_message(self, *args): pass
print("connection healthy port 8080; password=HARMLESS_CANARY", flush=True)
print("current application diagnostic line", flush=True)
for port in (8080,8081):
    threading.Thread(target=HTTPServer(("0.0.0.0",port),Handler).serve_forever,daemon=True).start()
threading.Event().wait()
'''
docs = [{"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": args.namespace, "labels": owner}}]
for name in ("canary", "canary-equivalent"):
    labels = owner | {"app": name, "app.kubernetes.io/name": name}
    docs.append({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": args.namespace, "labels": owner},
        "spec": {"replicas": 1, "selector": {"matchLabels": {"app": name}}, "template": {
            "metadata": {"labels": labels}, "spec": {"automountServiceAccountToken": False,
                "containers": [{"name": "canary", "image": IMAGE, "imagePullPolicy": "Always", "command": ["python3", "-c", code],
                    "ports": [{"name": "tcp", "containerPort": 8080}, {"name": "alternate", "containerPort": 8081}],
                    "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "runAsNonRoot": True,
                        "runAsUser": 10001, "capabilities": {"drop": ["ALL"]}, "seccompProfile": {"type": "RuntimeDefault"}},
                    "resources": {"requests": {"cpu": "10m", "memory": "32Mi", "ephemeral-storage": "16Mi"},
                        "limits": {"cpu": "100m", "memory": "64Mi", "ephemeral-storage": "32Mi"}}}]}}}})
docs.append({"apiVersion": "v1", "kind": "Service", "metadata": {"name": "canary", "namespace": args.namespace, "labels": owner},
             "spec": {"type": "ClusterIP", "selector": {"app": "canary"}, "ports": [{"name": "tcp", "port": 8080, "targetPort": 8080}]}})
print(yaml.safe_dump_all(docs, sort_keys=False))
