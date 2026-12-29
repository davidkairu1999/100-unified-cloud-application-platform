"""Run the real operator CLI twice and inspect its actual HTTP results."""

import json
import os
import platform
import selectors
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager


@contextmanager
def session(directory, sessions):
    # The subprocess runs only an installed, fixed package entrypoint.
    with subprocess.Popen(
        [sys.executable, "-I", "-m", "cloudstation", "--json"],
        cwd=directory,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:

        def call(command=None):
            if command:
                process.stdin.write(command + "\n")
                process.stdin.flush()
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                if not selector.select(25):
                    raise TimeoutError("CLI response")
            return json.loads(process.stdout.readline(256000))

        try:
            assert call() == {"controller": process.pid}
            yield call
        finally:
            try:
                receipt = call("quit")
                assert process.wait(8) == 0 and receipt["reaped"]
                sessions.append(receipt | dict(controller=process.pid))
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(4)


def run(root):
    began = time.monotonic()
    checks = {}
    sessions = []

    def verify(name, passed):
        if not passed:
            raise RuntimeError(name)
        checks[name] = True

    scratch = root / ".scratch"
    if scratch.resolve() != scratch.absolute() or scratch.is_symlink():
        raise ValueError("redirected demo workspace")
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="platform-") as directory:
        with session(directory, sessions) as call:
            before = call("status")
            verify(
                "registered_apps_and_artifacts",
                len(before["artifacts"]) == 4 and set(before["apps"]) == {"catalog", "forecast"},
            )
            first = call("deploy catalog 1")
            other = call("deploy forecast 1 1")
            verify(
                "preview_without_side_effects",
                first["state"] == other["state"] == "preview"
                and all(a["observed"] == "stopped" for a in call("status")["apps"].values()),
            )
            installed = call("confirm 1")
            verify(
                "operator_confirmation_and_duplicate",
                installed == call("confirm 1")
                and installed["state"] == call("confirm 2")["state"] == "committed",
            )
            catalog = call("route catalog")
            forecast = call("route forecast")
            initial = call("status")
            verify(
                "two_healthy_services_and_real_routes",
                catalog["items"] == ["marker", "pencil"]
                and forecast["outlook"] == ["clear"]
                and catalog["pid"] != forecast["pid"]
                and all(
                    x["requests"] == 1 and x["observed"] == "healthy"
                    for x in initial["apps"].values()
                ),
            )
            call("deploy catalog 2")
            call("confirm 3")
            second = call("route catalog")
            verify("healthy_promotion", second["version"] == 2 and second["items"][-1] == "ruler")
            call("drill catalog 1")
            failed = call("confirm 4")
            verify(
                "unhealthy_candidate_rejected",
                failed["state"] == "rejected"
                and call("route catalog") == second
                and len(call("incidents")) == 1,
            )
            undo = call("rollback catalog")
            restored = call("confirm 5")
            verify(
                "rollback_to_verified_version",
                undo["version"] == 1
                and restored["state"] == "committed"
                and call("route catalog")["items"] == catalog["items"],
            )
            history = call("history")
        with session(directory, sessions) as call:
            status = call("status")
            after = call("route catalog")
            after2 = call("route forecast")
            verify(
                "controller_restart_and_reconciliation",
                call("history") == history
                and after["version"] == 1
                and after2["outlook"] == forecast["outlook"]
                and after["items"] == catalog["items"]
                and status["apps"]["catalog"]["requests"] == 4
                and all(x["observed"] == "healthy" for x in status["apps"].values()),
            )
            verify("receipt_replayed_after_restart", call("confirm 5") == restored)
            for n, app in enumerate(("catalog", "forecast"), 6):
                call("stop " + app)
                assert call(f"confirm {n}")["state"] == "committed"
            verify("stopped_route_fails_closed", "error" in call("route catalog"))
            final = call("status")
            samples = [e["ms"] for e in final["log"] if e["kind"] == "request"]
            verify(
                "persisted_metrics_and_incidents",
                final["apps"]["catalog"]["errors"] == 1
                and len(samples) == 8
                and all(x >= 0 for x in samples)
                and len(call("incidents")) == 2,
            )
    cleanup = dict(
        controllers_exited=len(sessions) == 2,
        all_owned_services_reaped=all(s["reaped"] for s in sessions),
        temporary_control_data_removed=not os.path.exists(directory),
    )
    return dict(
        status="PASS",
        python=platform.python_version(),
        platform=platform.platform(),
        runtime_kind="Two actual CLI control processes and supervised HTTP applications",
        checks=checks,
        cleanup=cleanup,
        observed_seconds=time.monotonic() - began,
        sessions=sessions,
        first_routes=[catalog, forecast],
        promotion=second,
        after_restart=[after, after2],
        latency_ms=samples,
        final=final,
    )
