"""Only process handles obtained directly from Popen can enter the supervisor."""

import json
import secrets
import select
import subprocess
import sys

import httpx

from .catalog import artifact


class Unavailable(RuntimeError):
    pass


class Service:
    def __init__(self, app, version, limit, simulate_failure=False):
        self.manifest = artifact(app, version)
        self.limit = limit
        mode = "unhealthy" if simulate_failure else "normal"
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-m",
                "cloudstation.service",
                app,
                str(version),
                mode,
                str(limit),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.identity = dict(
            app=app, version=version, pid=self.process.pid, sha256=self.manifest["sha256"]
        )
        try:
            self._key = secrets.token_hex(24)
            self.process.stdin.write((self._key + "\n").encode("ascii"))
            self.process.stdin.flush()
            if not select.select([self.process.stdout], [], [], 8)[0]:
                raise Unavailable("startup timeout")
            self.port = int(self.process.stdout.readline(16))
            if type(self.port) is not int or not 1024 <= self.port <= 65535:
                raise Unavailable("invalid service port")
        except BaseException:
            self.close()
            raise
        finally:
            self.process.stdout.close()

    def get(self, path):
        if path not in ("/health", "/sample") or self.process.poll() is not None:
            raise Unavailable("service unavailable")
        try:
            with httpx.Client(trust_env=False, timeout=2, follow_redirects=False) as c:
                with c.stream(
                    "GET", f"http://127.0.0.1:{self.port}{path}", headers={"X-Instance": self._key}
                ) as response:
                    if response.status_code != 200:
                        raise Unavailable("unhealthy service")
                    buf = bytearray()
                    for chunk in response.iter_bytes():
                        buf.extend(chunk)
                        if len(buf) > 2048:
                            raise Unavailable("response exceeded bound")
                    body = json.loads(buf)
            field = "items" if self.identity["app"] == "catalog" else "outlook"
            expected = (
                {"healthy": True}
                if path == "/health"
                else {field: self.manifest["entries"][: self.limit]}
            )
            if body != self.identity | expected or self.process.poll() is not None:
                raise Unavailable("service identity or payload mismatch")
            return body
        except (ValueError, httpx.HTTPError) as error:
            raise Unavailable("invalid service response") from error

    def close(self):
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
