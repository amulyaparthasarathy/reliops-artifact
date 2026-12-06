"""Fixed standard-library TCP helper. No Kubernetes credential or general proxy."""
import argparse
import ipaddress
import json
import socket
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit


def probe(bindings, path):
    if len(path) > 1024:
        raise ValueError("invalid contract")
    parsed = urlsplit(path)
    if parsed.path != "/tcp" or parsed.scheme or parsed.netloc or parsed.fragment:
        raise ValueError("invalid contract")
    args = parse_qs(parsed.query, strict_parsing=True, keep_blank_values=True)
    if set(args) != {"profile", "target", "port_ref"} or any(len(v) != 1 for v in args.values()):
        raise ValueError("invalid contract")
    args = {k: v[0] for k, v in args.items()}
    if args["profile"] != "tcp" or args["target"] not in bindings:
        raise ValueError("invalid contract")
    target = bindings[args["target"]]
    if args["port_ref"] not in target["ports"]:
        raise ValueError("invalid contract")
    address = str(ipaddress.ip_address(target["address"]))
    port = target["ports"][args["port_ref"]]
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid contract")
    start = time.monotonic()
    try:
        with socket.create_connection((address, port), timeout=5):
            outcome = "reachable"
    except ConnectionRefusedError:
        outcome = "refused"
    except (TimeoutError, OSError):
        outcome = "unreachable"
    return {"profile": "tcp", "target": args["target"], "port_ref": args["port_ref"],
            "uid": target["uid"], "address": address, "result": outcome,
            "elapsed_seconds": round(time.monotonic() - start, 6),
            "meaning": "TCP reachability only"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "ReliOpsTCP"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def log_message(self, *args):
        pass

    def reply(self, code, value):
        data = json.dumps(value, sort_keys=True).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        print(json.dumps({"peer": self.client_address[0], "method": "GET"}), flush=True)
        try:
            if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length", "0") != "0":
                raise ValueError("body forbidden")
            self.reply(200, probe(self.server.bindings, self.path))
        except (ValueError, KeyError):
            self.reply(400, {"error": "invalid diagnostic contract"})

    def reject(self):
        self.reply(405, {"error": "method forbidden"})

    do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = do_CONNECT = do_TRACE = reject


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bindings")
    args = parser.parse_args()
    with open(args.bindings) as source:
        bindings = json.load(source)
    server = HTTPServer(("0.0.0.0", 8080), Handler)
    server.bindings = bindings
    server.serve_forever()


if __name__ == "__main__":
    main()
