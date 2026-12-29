"""Two packaged synthetic apps. Parent pipe closure ends the server even after controller loss."""

import argparse
import json
import os
import secrets
import select
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

from .catalog import APPS, artifact


def main():
    p = argparse.ArgumentParser()
    p.add_argument("app", choices=APPS)
    p.add_argument("version", type=int, choices=[1, 2])
    p.add_argument("mode", choices=["normal", "unhealthy"])
    p.add_argument("limit", type=int, choices=[1, 2, 3])
    args = p.parse_args()
    key = sys.stdin.buffer.readline(50)
    if len(key) != 49 or not key.endswith(b"\n"):
        raise ValueError("missing supervisor handshake")
    serve(args, key[:-1].decode("ascii"), sys.stdin, lambda port: print(port, flush=True))


def serve(args, secret, control, ready_callback):
    data = artifact(args.app, args.version)
    identity = dict(app=args.app, version=args.version, pid=os.getpid(), sha256=data["sha256"])

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(1)
            super().setup()

        def log_message(self, *_):
            return

        def do_GET(self):
            key = self.headers.get("X-Instance", "")
            if not key.isascii() or not secrets.compare_digest(key, secret):
                self.send_error(403)
                return
            code = 200
            if self.path == "/health":
                code = 200 if args.mode == "normal" else 503
                body = {"healthy": code == 200}
            elif self.path == "/sample":
                entries = data["entries"][: args.limit]
                body = {"items": entries} if args.app == "catalog" else {"outlook": entries}
            else:
                self.send_error(404)
                return
            raw = json.dumps(identity | body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        ready_callback(http.server_port)
        http.timeout = 0.3
        while True:
            ready = select.select([control, http], [], [], 0.5)[0]
            if control in ready:
                break
            if http in ready:
                http.handle_request()


if __name__ == "__main__":
    main()
