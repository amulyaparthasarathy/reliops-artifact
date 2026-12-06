"""Synthetic external transports for the real fixture, scoped gateway, and independent graders.

Run only in a loopback-only network namespace. No provider, real operator credential,
kubectl, kubelogin, or cloud service is used. Role files, clocks, and journals are real.
"""

from contextlib import contextmanager, ExitStack
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
import ssl
import subprocess
import tempfile
from threading import Thread
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import urllib3
from kubernetes import client

from fixture_transport_cluster import ClusterAPI, PLURALS, encoded
from fixture_transport_store import module


class ScopedAPI(ClusterAPI):
    def authorized(self, token, ns, resource, name, verb, group):
        if token not in self.tokens:
            return False
        owner, account, uid, bound, bound_uid, expiry = self.tokens[token]
        if owner != ns or expiry <= time.time() or any(self.rows.get((ns, kind, key), {}).get('metadata', {}).get('uid') != value
                for kind, key, value in [('ServiceAccount', account, uid), ('Pod', bound, bound_uid)]):
            return False
        for binding in self.list(ns, ['RoleBinding']):
            if not any(subject == dict(kind='ServiceAccount', name=account, namespace=ns) for subject in binding['subjects']):
                continue
            role = self.rows[ns, 'Role', binding['roleRef']['name']]
            if any(resource in rule['resources'] and verb in rule['verbs'] and group in rule['apiGroups'] and
                   ('resourceNames' not in rule or name in rule['resourceNames']) for rule in role['rules']):
                return True
        return False

    def handle(self, method, path, header, body):
        url = urlsplit(path)
        match = re.fullmatch(r'(?:/api/v1|/apis/([a-z0-9.]+)/v1)/namespaces/([^/]+)/([^/]+)(?:/([^/]+))?(/proxy/tcp)?', url.path)
        if not match:
            return 404, {}
        group, ns, plural, name, proxy = match.groups()
        verb = 'patch' if method == 'PATCH' else ('get' if name else 'list')
        if not header.startswith('Bearer ') or not self.authorized(header[7:], ns, plural + ('/proxy' if proxy else ''), name, verb, group or ''):
            return 403, {'kind': 'Status', 'status': 'Failure', 'reason': 'Forbidden'}
        if proxy:
            from reliops.gateway import helper

            helper_module = module(Path(helper.__file__))
            helper_module.socket = SimpleNamespace(create_connection=lambda address, timeout: self.pod_socket(ns, address, timeout))
            config = self.rows[ns, 'ConfigMap', name]['data']
            assert config['helper.py'] == Path(helper.__file__).read_text()
            return 200, helper_module.probe(json.loads(config['bindings.json']), '/tcp?' + url.query)
        kind = next(kind for kind, spelling in PLURALS.items() if spelling == plural)
        if method == 'PATCH':
            assert kind == 'Service' and name and body
            try:
                return 200, self.patch_service(ns, name, json.loads(body))
            except ValueError:
                return 409, {'kind': 'Status', 'reason': 'Conflict'}
        if name:
            row = self.rows.get((ns, kind, name))
            return (200, row) if row else (404, {})
        items = self.list(ns, [kind])
        query = parse_qs(url.query, strict_parsing=True)
        assert set(query) <= {'limit', 'labelSelector'}
        if 'labelSelector' in query:
            key, val = query['labelSelector'][0].split('=')
            items = [row for row in items if row['metadata']['labels'].get(key) == val]
        assert len(items) <= int(query['limit'][0])
        return 200, dict(kind=kind + 'List', apiVersion=(group + '/' if group else '') + 'v1', metadata={}, items=items)


@contextmanager
def tls_endpoint(api, temp):
    class Handler(BaseHTTPRequestHandler):
        def reply(self):
            size = int(self.headers.get('Content-Length', 0))
            assert size <= 16384
            status, value = api.handle(self.command, self.path, self.headers.get('Authorization', ''), self.rfile.read(size))
            api.calls.append((self.command, self.path, status))
            raw = encoded(value)
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_PATCH = reply

        def log_message(self, *args):
            pass

    cert, key = temp / 'test-ca.crt', temp / 'test-tls.key'
    subprocess.run(['openssl', 'req', '-x509', '-config', '/dev/null', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=fixture.invalid', '-addext', 'subjectAltName=IP:127.0.0.1', '-keyout', key, '-out', cert],
                   check=True, capture_output=True, timeout=20)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'https://127.0.0.1:{server.server_port}', cert
        finally:
            server.shutdown()
            thread.join(timeout=5)


@contextmanager
def fixture_transport(installed_record, app_rows):
    import fixture_cycle
    import fixture_gateway
    import run_runtime

    assert [name for _, name in socket.if_nameindex()] == ['lo'], 'use the loopback-only export test environment'
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        api = ScopedAPI(installed_record, app_rows, temp)
        endpoint, cert = stack.enter_context(tls_endpoint(api, temp))
        real_run, real_command = subprocess.run, run_runtime.command

        def run(argv, **kwargs):
            if argv[0] == 'kubectl':
                return api.kubectl(argv, **kwargs)
            assert Path(argv[0]).name not in ('az', 'kubectl', 'kubelogin')
            return real_run(argv, **kwargs)

        def translate(address, ca):
            url = urlsplit(address)
            assert url.scheme == 'https' and url.netloc in (installed_record['api_binding']['fqdn'], installed_record['api_binding']['fqdn'] + ':443')
            assert hashlib.sha256(Path(ca).read_bytes()).hexdigest() == installed_record['api_binding']['ca_sha256']
            return endpoint + url.path

        class Pool(urllib3.PoolManager):
            def __init__(self, *, ca_certs, cert_reqs):
                assert cert_reqs == 'CERT_REQUIRED'
                self.source_ca = ca_certs
                super().__init__(ca_certs=str(cert), cert_reqs=cert_reqs)

            def request(self, method, url, **kwargs):
                return super().request(method, translate(url, self.source_ca), **kwargs)

        def command(runtime, role, entry, mounts=()):
            argv = real_command(runtime, role, entry, mounts)
            if (role, entry) == ('gateway', 'reliops.gateway.server'):
                directory, = [source for source, dest, writable in mounts if dest == '/config' and not writable]
                settings = json.loads((directory / 'connection.json').read_bytes())
                settings['endpoint'] = translate(settings['endpoint'], directory / 'ca.crt')
                connection = temp / 'test-connection.json'
                connection.write_bytes(encoded(settings))
                start = argv.index('/runtime/bin/python3')
                argv[start:start] = ['--ro-bind', str(connection), '/config/connection.json', '--ro-bind', str(cert), '/config/ca.crt']
            return argv

        def remove(kind):
            def delete(sdk, name, namespace, *, body, _request_timeout):
                return api.delete(namespace, kind, name, body)
            return delete

        def delete_namespace(sdk, name, *, body, _request_timeout):
            return api.delete(None, 'Namespace', name, body)

        def patch_service(sdk, name, ns, body, *, _request_timeout):
            return api.patch_service(ns, name, body)

        for obj, name, implementation in [
                (subprocess, 'run', run), (fixture_cycle.config, 'load_kube_config', lambda **options: None),
                (run_runtime, 'command', command), (fixture_gateway, 'urllib3', SimpleNamespace(PoolManager=Pool, Timeout=urllib3.Timeout)),
                (client.CoreV1Api, 'delete_namespace', delete_namespace), (client.CoreV1Api, 'patch_namespaced_service', patch_service),
                (client.CoreV1Api, 'delete_namespaced_pod', remove('Pod')),
                (client.CoreV1Api, 'delete_namespaced_service_account', remove('ServiceAccount')),
                (client.RbacAuthorizationV1Api, 'delete_namespaced_role_binding', remove('RoleBinding')),
                (client.AppsV1Api, 'delete_namespaced_deployment', remove('Deployment'))]:
            stack.enter_context(patch.object(obj, name, implementation))
        yield api
