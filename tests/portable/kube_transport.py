"""A loopback-only Kubernetes transport; no kubeconfig or cluster discovery."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import ssl
import subprocess
from threading import Thread

from reliops.gateway.contract import Binding, digest


@contextmanager
def scoped_service(directory, namespace='synthetic-service'):
    token = secrets.token_urlsafe(32)
    capability = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(minutes=10)).isoformat()
    binding = Binding.model_validate({
        'experiment_id': 'm2-doc-development-v1', 'episode_id': 'episode_synthetic',
        'session_id': 'session_synthetic', 'initialization_id': 'init_synthetic', 'phase': 'agent_diagnostic',
        'actor': 'model_actor', 'execution_profile': 'm2-doc-six-condition-v1', 'observation_contract': 'p5-common-v1',
        'namespace': namespace, 'time_floor': now.isoformat(), 'expires_at': expires,
        'capability_sha256': digest(capability.encode()), 'precondition_key': secrets.token_hex(32),
        'public_label_keys': ['app'], 'prohibited_labels': [{'app': 'protected'}],
        'helper_namespace': namespace, 'helper_name': 'unrelated-helper', 'resources': {
            'svc': {'kind': 'Service', 'name': 'app', 'uid': 'synthetic-uid', 'role': 'stateless',
                    'labels': {'app': 'app'}, 'ports': {'rpc': 8080}, 'mutable': True}}})
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.command, self.path))
            if self.path != f'/api/v1/namespaces/{namespace}/services/app' or self.headers.get('Authorization') != 'Bearer ' + token:
                self.send_error(403)
                return
            response = {'apiVersion': 'v1', 'kind': 'Service', 'metadata': {
                'name': 'app', 'uid': 'synthetic-uid', 'namespace': namespace, 'resourceVersion': '2',
                'annotations': {'synthetic-internal': 'not-for-the-actor'}}, 'spec': {'type': 'ClusterIP',
                'selector': {'app': 'app'}, 'ports': [{'name': 'rpc', 'port': 8080, 'targetPort': 31001}]}}
            data = json.dumps(response).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    dirs = {name: directory / name for name in ('config', 'public', 'audit')}
    for path in dirs.values():
        path.mkdir(mode=0o700)
    cert, key = dirs['config'] / 'ca.crt', directory / 'loopback.key'
    subprocess.run(['openssl', 'req', '-x509', '-config', '/dev/null', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=fixture.invalid', '-addext', 'subjectAltName=IP:127.0.0.1',
                    '-keyout', str(key), '-out', str(cert)], check=True, timeout=20, capture_output=True)
    session = dict(binding.public(), capability=capability)
    (dirs['config'] / 'binding.json').write_text(binding.model_dump_json())
    (dirs['config'] / 'token').write_text(token)
    (dirs['public'] / 'session.json').write_text(json.dumps(session))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        (dirs['config'] / 'connection.json').write_text(json.dumps({
            'endpoint': 'https://127.0.0.1:' + str(server.server_port), 'expires_at': expires,
            'token_file': '/config/token', 'ca_file': '/config/ca.crt'}))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield dirs, session, binding, calls
        finally:
            server.shutdown()
            thread.join(timeout=5)
