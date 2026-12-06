"""Explicit scoped Kubernetes client; no kubeconfig, plugins, env discovery or retries.

Use the official client's TLS pool directly so errors and successful bodies both
have bounded streaming reads. All paths/methods come from trusted methods below.
"""
import pathlib
import time
from urllib.parse import urlencode, urlsplit
from kubernetes import client
from urllib3 import Timeout
from urllib3.exceptions import HTTPError
from .contract import RAW_LIMIT, Strict, decode, encode

# Engineering transport capacity for the full native P5-v2 workload inventory.
# Public payload, request/page/time limits and every other operation stay fixed.
P5_WORKLOAD_RAW_LIMIT = 512 * 1024


def endpoint_slice(row, binding, service):
    """P5 native boundary: only an identified owned empty slice may use null arrays.

    Return a copy; the raw response remains sealed unchanged. Collection
    completeness and bound Pod membership are checked by the caller.
    """
    def need(value):
        if not value:
            raise ValueError('invalid or unowned native EndpointSlice')
    need(isinstance(row, dict) and row.get('kind') == 'EndpointSlice' and
         row.get('apiVersion') == 'discovery.k8s.io/v1')
    meta = row.get('metadata')
    need(isinstance(meta, dict))
    need(all(isinstance(meta.get(k), str) and meta[k] for k in ('name', 'uid')) and
         meta.get('namespace') == binding.namespace and not meta.get('deletionTimestamp'))
    labels, owners = meta.get('labels'), meta.get('ownerReferences')
    need(isinstance(labels, dict) and labels.get('kubernetes.io/service-name') == service.name and
         isinstance(owners, list) and len(owners) == 1 and isinstance(owners[0], dict))
    owner = owners[0]
    need(owner.get('apiVersion') == 'v1' and owner.get('kind') == 'Service' and
         owner.get('name') == service.name and owner.get('uid') == service.uid)
    need(row.get('addressType') in ('IPv4', 'IPv6'))
    need('endpoints' in row and 'ports' in row)
    endpoints, ports = row['endpoints'], row['ports']
    need(endpoints is None or isinstance(endpoints, list))
    if endpoints is None:
        endpoints = []
    need(isinstance(ports, list) or (ports is None and not endpoints))
    if ports is None:
        ports = []
    for port in ports:
        need(isinstance(port, dict) and
             (port.get('port') is None or type(port['port']) is int and 1 <= port['port'] <= 65535) and
             port.get('protocol') in ('TCP', 'UDP', 'SCTP') and
             (port.get('name') is None or isinstance(port['name'], str)))
    for endpoint in endpoints:
        need(isinstance(endpoint, dict) and isinstance(endpoint.get('addresses'), list) and
             endpoint['addresses'] and all(isinstance(x, str) and x for x in endpoint['addresses']))
        ref, conditions = endpoint.get('targetRef'), endpoint.get('conditions')
        need(isinstance(ref, dict) and ref.get('kind') == 'Pod' and
             ref.get('namespace') == binding.namespace and
             all(isinstance(ref.get(k), str) and ref[k] for k in ('name', 'uid')) and
             isinstance(conditions, dict) and
             (conditions.get('ready') is None or type(conditions['ready']) is bool))
    return dict(row, endpoints=endpoints, ports=ports)


class Connection(Strict):
    endpoint: str
    ca_file: str
    token_file: str
    expires_at: str


class APIError(RuntimeError):
    def __init__(self, status=0):
        self.status = status
        super().__init__(f"Kubernetes request failed ({status})")


class RawLimit(RuntimeError):
    pass


class Kubernetes:
    def __init__(self, connection, binding, raw_sink=None):
        from datetime import datetime, timezone
        url = urlsplit(connection.endpoint)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment:
            raise ValueError("explicit HTTPS API endpoint required")
        if datetime.fromisoformat(connection.expires_at) <= datetime.now(timezone.utc):
            raise ValueError("expired scoped credential")
        config = client.Configuration()
        config.host = connection.endpoint.rstrip("/")
        config.ssl_ca_cert = connection.ca_file
        config.verify_ssl = True
        config.proxy = None
        config.retries = 0
        token = pathlib.Path(connection.token_file).read_text().strip()
        if not token or any(c.isspace() for c in token):
            raise ValueError("missing or malformed scoped credential")
        # Use the generated client's named scheme. Its compatibility alias
        # resolves the token, but does not resolve an alias's prefix.
        config.api_key = {"BearerToken": token}
        config.api_key_prefix = {"BearerToken": "Bearer"}
        self.api = client.ApiClient(configuration=config)
        self.config = config
        self.binding = binding
        self.raw_sink = raw_sink
        self.deadline = 0
        self.remaining = RAW_LIMIT
        self.calls = 0
        self.retries = 0

    def access_review(self, review, timeout=(5, 10)):
        """Generated SSAR transport with status-only errors, never response headers."""
        try:
            return client.AuthorizationV1Api(self.api).create_self_subject_access_review(
                review, _request_timeout=timeout)
        except Exception as exc:
            # The pinned client can itself fail decoding a body-less TLS error.
            # Such transport failures have no authorization answer or HTTP status.
            status = getattr(exc, 'status', 0)
            raise APIError(status if type(status) is int else 0) from None

    def begin(self, deadline, *, raw_limit=RAW_LIMIT):
        if raw_limit != RAW_LIMIT and not (raw_limit == P5_WORKLOAD_RAW_LIMIT and
                                           self.binding.experiment_id in ('p5-development-v2','shared-a-development-v1','p7-development-v1','m2-development-v1','m2-doc-development-v1')):
            raise ValueError('raw-read envelope outside P5 workload authority')
        if self.raw_sink is not None and hasattr(self.raw_sink, "reserve"):
            self.raw_sink.reserve(raw_limit + 32768)
        self.deadline = deadline
        self.remaining = raw_limit
        self.calls = 0
        self.retries = 0

    def request(self, method, path, query=None, body=None, plain=False):
        if self.remaining <= 0 or self.calls >= 64:
            raise RawLimit("raw aggregate/call limit")
        attempts = 1 if method != "GET" else 2
        for attempt in range(attempts):
            seconds = self.deadline - time.monotonic()
            if seconds <= 0:
                raise TimeoutError("tool deadline")
            self.calls += 1
            response = None
            try:
                headers = {"Authorization": self.config.get_api_key_with_prefix("BearerToken"),
                           "Accept": "application/json", "Accept-Encoding": "identity"}
                if body is not None:
                    headers["Content-Type"] = "application/json-patch+json"
                response = self.api.rest_client.pool_manager.request(method,
                    self.config.host + path + ("?" + urlencode(query) if query else ""),
                    headers=headers, body=encode(body) if body is not None else None,
                    preload_content=False, retries=False, redirect=False,
                    timeout=Timeout(total=seconds, connect=min(5, seconds), read=seconds))
                raw = response.read(self.remaining + 1, decode_content=False)
                self.remaining -= len(raw)
                if self.remaining < 0:
                    raise RawLimit("raw aggregate limit; incomplete")
                if self.raw_sink:
                    self.raw_sink(method, path, response.status, raw)
                if response.status >= 300:
                    raise APIError(response.status)
                return raw.decode("utf-8", errors="replace") if plain else decode(raw)
            except APIError as exc:
                if method != "GET" or exc.status not in (429, 500, 502, 503, 504) or attempt + 1 >= attempts:
                    raise
                self.retries += 1
            except (OSError, TimeoutError) as exc:
                if method != "GET" or attempt + 1 >= attempts:
                    raise APIError(0) from exc
                self.retries += 1
            except HTTPError:
                raise APIError(0) from None
            finally:
                if response is not None:
                    response.close()
                    response.release_conn()
        raise APIError(0)

    def path(self, kind, name=""):
        prefixes = {"Service": "/api/v1", "Pod": "/api/v1", "Deployment": "/apis/apps/v1",
                    "EndpointSlice": "/apis/discovery.k8s.io/v1", "Event": "/api/v1"}
        plurals = {"Service": "services", "Pod": "pods", "Deployment": "deployments",
                   "EndpointSlice": "endpointslices", "Event": "events"}
        return f"{prefixes[kind]}/namespaces/{self.binding.namespace}/{plurals[kind]}" + ("/" + name if name else "")

    def get(self, resource):
        return self.request("GET", self.path(resource.kind, resource.name))

    def listing(self, kind, query=None):
        rows = []
        query = dict(query or {}, limit=50)
        version = {"Deployment": "apps/v1", "EndpointSlice": "discovery.k8s.io/v1",
                   "Pod": "v1", "Service": "v1", "Event": "v1"}[kind]
        for _ in range(4):
            raw = self.request("GET", self.path(kind), query)
            # Native typed lists omit item TypeMeta. Infer it only from the exact
            # requested/enveloped resource type, never from an arbitrary object.
            if raw.get("kind") != kind + "List" or raw.get("apiVersion") != version or not isinstance(raw.get("items"), list):
                raise ValueError("Kubernetes typed list differs from requested resource")
            for item in raw["items"]:
                if not isinstance(item, dict) or item.get("kind", kind) != kind or item.get("apiVersion", version) != version:
                    raise ValueError("conflicting Kubernetes list item type")
                rows.append(dict(item, kind=kind, apiVersion=version))
            metadata = raw.get("metadata", {})
            if kind == 'EndpointSlice' and self.binding.experiment_id in ('p5-development-v2','shared-a-development-v1','p7-development-v1','m2-development-v1','m2-doc-development-v1'):
                if not isinstance(raw.get('metadata'), dict):
                    raise ValueError('malformed native EndpointSlice list metadata')
                continuation = metadata.get('continue')
                remaining = metadata.get('remainingItemCount')
                if (continuation is not None and not isinstance(continuation, str) or
                        remaining is not None and (type(remaining) is not int or remaining < 0) or
                        remaining and not continuation):
                    raise ValueError('malformed or contradictory EndpointSlice pagination')
            continuation = metadata.get("continue")
            if not continuation:
                return rows, False
            query["continue"] = continuation
        return rows, True

    def logs(self, resource, container, since_time):
        return self.request("GET", self.path("Pod", resource.name) + "/log",
            {"container": container, "tailLines": 200, "sinceTime": since_time,
             "limitBytes": 32768, "timestamps": "true", "previous": "false"}, plain=True)

    def patch(self, resource, patch):
        return self.request("PATCH", self.path("Service", resource.name), body=patch)

    def diagnostic(self, target, port_ref):
        b = self.binding
        return self.request("GET", f"/api/v1/namespaces/{b.helper_namespace}/pods/{b.helper_name}/proxy/tcp",
                            {"profile": "tcp", "target": target, "port_ref": port_ref})
