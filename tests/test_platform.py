import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest

from cloudstation.__main__ import dispatch, render
from cloudstation.catalog import APPS, PINS, artifact
from cloudstation.control import Platform
from cloudstation.drill import run
from cloudstation.runtime import Service, Unavailable


@pytest.fixture
def station(tmp_path):
    with Platform(tmp_path / "state") as p:
        yield p
    assert all(child.returncode is not None for child in p.children)


@pytest.mark.parametrize("app", APPS)
@pytest.mark.parametrize("version", [1, 2])
def test_manifest_and_real_application(app, version):
    asset = artifact(app, version)
    assert asset["sha256"] == PINS[f"{app}-{version}.json"]
    svc = Service(app, version, 1)
    try:
        assert svc.get("/health")["healthy"]
        data = svc.get("/sample")
        assert len(data["items" if app == "catalog" else "outlook"]) == 1
        assert svc.process.pid == data["pid"]
        with httpx.Client(trust_env=False, timeout=2) as c:
            assert c.get(f"http://127.0.0.1:{svc.port}/sample").status_code == 403
        with pytest.raises(Unavailable):
            svc.get("/other")
    finally:
        svc.close()


@pytest.mark.parametrize(
    "line",
    [
        "deploy other 1",
        "deploy catalog 0",
        "deploy catalog 3",
        "deploy catalog 1 4",
        "deploy forecast 1 -1",
        "confirm 0",
        "confirm -1",
        "confirm 1",
        "confirm nine",
        "deploy catalog 1 1 1",
        "start catalog",
        "rollback forecast",
        "stop catalog",
        "route x",
        "EXEC x",
        "help x",
        "deploy ../other 1",
        "route https://example.invalid",
        "x" * 101,
        "€",
    ],
)
def test_disallowed_command_cannot_launch(station, line):
    with pytest.raises(ValueError):
        dispatch(station, line)
    assert station.children == [] and station.status()["plans"] == []


def test_true_controller_replacement_and_rollback(tmp_path):
    result = run(tmp_path)
    assert all(result["checks"].values()) and all(result["cleanup"].values())
    assert result["sessions"][0]["controller"] != result["sessions"][1]["controller"]
    assert len(result["sessions"][0]["children"]) == 5
    assert len(result["sessions"][1]["children"]) == 2
    assert all(row["observed"] == "stopped" for row in result["final"]["apps"].values())


def test_competing_confirmations_and_stale_plans(station):
    first = station.preview("catalog", version=1)
    later = station.preview("catalog", version=2)
    gate = Barrier(5, timeout=4)

    def confirm(_):
        gate.wait()
        return station.confirm(first["id"])

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(confirm, range(5)))
    assert all(r == results[0] for r in results)
    assert len(station.children) == 1 and station.confirm(later["id"])["state"] == "stale"
    assert station.route("catalog")["version"] == 1


def test_replacement_after_owned_process_loss(station):
    station.confirm(station.preview("forecast", version=2)["id"])
    old = station.live["forecast"].process
    old.kill()
    old.wait(3)
    with pytest.raises(Unavailable):
        station.route("forecast")
    assert station.status()["apps"]["forecast"]["observed"] == "unavailable"
    station.reconcile()
    new = station.route("forecast")
    assert new["pid"] != old.pid and new["version"] == 2
    station.reconcile()
    assert len(station.children) == 2


def test_corrupt_manifest_never_replaces_healthy_target(station, monkeypatch):
    station.confirm(station.preview("catalog", version=1)["id"])
    old = station.route("catalog")
    planned = station.preview("catalog", version=2)
    monkeypatch.setitem(PINS, "catalog-2.json", "0" * 64)
    assert station.confirm(planned["id"])["state"] == "rejected"
    assert len(station.children) == 1 and station.route("catalog") == old
    with pytest.raises(ValueError, match="hash"):
        station.preview("catalog", version=2)


def test_two_controllers_cannot_share_database(station, tmp_path):
    with pytest.raises(BlockingIOError):
        Platform(tmp_path / "state")
    assert station.status()["apps"]["catalog"]["observed"] == "stopped"


def test_interrupted_request_is_uncertain_and_no_silent_promotion(tmp_path, monkeypatch):
    folder = tmp_path / "control"
    with Platform(folder) as p:
        p.confirm(p.preview("forecast", version=1)["id"])
        plan = p.preview("forecast", version=2)

        def interrupt(*_):
            raise KeyboardInterrupt

        monkeypatch.setattr(p, "_candidate", interrupt)
        with pytest.raises(KeyboardInterrupt):
            p.confirm(plan["id"])
        assert p.status()["plans"][0]["state"] == "applying"
    with Platform(folder) as p:
        assert p.confirm(plan["id"])["state"] == "uncertain"
        assert p.route("forecast")["version"] == 1
        assert "interrupted" in dispatch(p, "incidents")[0]["detail"]


def test_unhealthy_candidate_cannot_receive_traffic(station):
    plan = dispatch(station, "drill catalog 2")
    assert plan["fault"]
    receipt = dispatch(station, "confirm 1")
    assert receipt["state"] == "rejected" and station.children[-1].poll() is not None
    assert not station.live
    assert dispatch(station, "history")[0] == receipt
    assert dispatch(station, "incidents")[0]["kind"] == "incident"


def test_rollback_restores_configuration_and_stop_is_persistent(station):
    for i, cmd in enumerate(
        (
            "deploy catalog 1 1",
            "deploy catalog 2 3",
            "rollback catalog",
            "stop catalog",
            "start catalog",
        ),
        1,
    ):
        dispatch(station, cmd)
        assert dispatch(station, f"confirm {i}")["state"] == "committed"
        if i == 4:
            assert dispatch(station, "reconcile")["apps"]["catalog"]["observed"] == "stopped"
    assert dispatch(station, "route catalog")["items"] == ["marker"]
    assert dispatch(station, "audit")


def test_reconciliation_fails_closed_on_unverified_bytes(tmp_path, monkeypatch):
    with Platform(tmp_path) as original:
        original.confirm(original.preview("catalog", version=1)["id"])
    monkeypatch.setitem(PINS, "catalog-1.json", "0" * 64)
    with Platform(tmp_path) as restored:
        assert not restored.live
        with pytest.raises(Unavailable):
            restored.route("catalog")
        assert len(dispatch(restored, "incidents")) == 2


def test_invalid_config(station):
    for name, values in [
        ("restart", {}),
        ("stop", {"version": 2}),
        ("deploy", {"limit": True}),
        ("deploy", {"version": False}),
        ("deploy", {"fault": "yes"}),
    ]:
        with pytest.raises(ValueError):
            station.preview("forecast", name, **values)


def test_linked_workspace_refused(tmp_path):
    (tmp_path / "alias").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        Platform(tmp_path / "alias")
    (tmp_path / "control.db").symlink_to(tmp_path / "other")
    with pytest.raises(ValueError):
        Platform(tmp_path)
    assert not (tmp_path / "other").exists()


def test_bounded_history_and_plan_limit(station):
    for _ in range(256):
        station.preview("catalog", version=1)
    with pytest.raises(ValueError, match="capacity"):
        station.preview("catalog", version=1)
    for _ in range(140):
        station.status()
    assert len(station.status()["log"]) == 512


@pytest.mark.parametrize("columns", [32, 52, 80, 132])
def test_operator_screen_wraps_and_shows_metrics(station, columns):
    report = station.status()
    assert "Try deploy" in render(report, columns)
    dispatch(station, "deploy catalog 2")
    with pytest.raises(Unavailable):
        dispatch(station, "route catalog")
    screen = render(station.status(), columns)
    assert "errors 1" in screen and "#1" in screen and "rollback" in screen
    assert max(map(len, screen.splitlines())) <= columns


def test_measured_bounded_route_batch(station):
    station.confirm(station.preview("catalog", version=1)["id"])
    start = time.monotonic()
    for _ in range(12):
        assert station.route("catalog")["items"] == ["marker", "pencil"]
    assert time.monotonic() - start < 15
    status = station.status()
    assert [r["detail"] for r in status["log"] if r["kind"] == "request"] == ["ok"] * 12


def test_arbitrary_existing_folder_refused(tmp_path):
    file = tmp_path / "control.db"
    file.write_bytes(b"unrelated")
    with pytest.raises(ValueError, match="unmarked"):
        Platform(tmp_path)
    assert file.read_bytes() == b"unrelated" and not (tmp_path / "owner.lock").exists()


def test_operator_console_in_fresh_process(tmp_path):
    import subprocess
    import sys

    completed = subprocess.run(
        [sys.executable, "-I", "-m", "cloudstation"],
        input=(
            "help\ndeploy catalog 1\nconfirm 1\nroute catalog\n"
            "history\nstatus\nincidents\naudit\nquit\n"
        ),
        cwd=tmp_path,
        check=True,
        timeout=20,
        capture_output=True,
        text=True,
    )
    for snippet in [
        "PLAN #1",
        "confirm 1",
        "COMMITTED",
        "HTTP 200",
        "marker",
        "Desired state saved",
    ]:
        assert snippet in completed.stdout


def test_operator_binding_and_drill_visibility(station):
    from cloudstation.__main__ import present

    plan = dispatch(station, "drill catalog 1")
    description = present(plan, 38)
    assert "DRILL" in description and "confirm 1" in description
    assert max(map(len, description.splitlines())) <= 38
    assert plan["digest"] in "".join(description.split())
    assert "No retained" in present([], 40)
    assert "offline" in present({"error": "offline"}, 40)
    assert "history" in present(dispatch(station, "help"), 40)
    assert "preview" in present(dispatch(station, "history"), 40)
    assert "health" in present(dispatch(station, "audit"), 40)
    assert "failed" in present(dispatch(station, "confirm 1"), 50)


@pytest.mark.parametrize("mode,expected", [("normal", 200), ("unhealthy", 503)])
def test_service_routes_and_parent_pipe_loss(mode, expected):
    import os
    import secrets
    from queue import Queue
    from types import SimpleNamespace

    from cloudstation.service import serve

    receive, send = os.pipe()
    ready = Queue(maxsize=1)
    secret = secrets.token_hex(24)
    args = SimpleNamespace(app="forecast", version=1, limit=1, mode=mode)
    with os.fdopen(receive, "rb") as signal, ThreadPoolExecutor(1) as pool:
        serving = pool.submit(serve, args, secret, signal, ready.put)
        try:
            port = ready.get(timeout=3)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=2) as c:
                assert c.get("/sample").status_code == 403
                c.headers["X-Instance"] = secret
                assert c.get("/health").status_code == expected
                assert c.get("/unknown").status_code == 404
                assert c.get("/sample").json()["outlook"] == ["clear"]
        finally:
            os.close(send)
        serving.result(3)


def test_command_stream_output_and_idempotency(tmp_path, monkeypatch, capsys):
    import io
    import json
    import sys

    from cloudstation.__main__ import main

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["cloudstation", "--json"])
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO("unknown\ndeploy forecast 2\nconfirm 1\nconfirm 1\nroute forecast\nquit\n"),
    )
    main()
    records = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert "error" in records[1]
    assert records[3] == records[4]
    assert records[5]["outlook"][-1] == "cloudy"
    assert records[-1]["reaped"] and len(records[-1]["children"]) == 1
    assert "secret" not in json.dumps(records)
