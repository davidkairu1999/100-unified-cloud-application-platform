"""Persistent shutdown is independent of new deployment admission and artifact health."""

import pytest

from cloudstation.catalog import APPS, PINS
from cloudstation.control import MAX_PLANS, PLAN_CAPACITY, Platform


def test_full_ledger_preserves_stop_slots_after_competing_deployments(tmp_path):
    folder = tmp_path / "state"
    with Platform(folder) as board:
        for name in APPS:
            board.confirm(board.preview(name, version=1)["id"])
        for _ in range(PLAN_CAPACITY - 2 * len(APPS)):
            board.preview("catalog", version=1)
        pending = {name: board.preview(name, version=2) for name in APPS}
        with pytest.raises(ValueError, match="capacity"):
            board.preview("catalog", version=1)

        # Both apps may have an older preview approved after the reserve is used.
        stops = {name: board.preview(name, "stop") for name in APPS}
        for name in APPS:
            assert board.preview(name, "stop") == stops[name]
            assert board.confirm(pending[name]["id"])["state"] == "committed"
            assert board.confirm(stops[name]["id"])["state"] == "stale"
            assert board.route(name)["version"] == 2
        for name in APPS:
            plan = board.preview(name, "stop")
            assert board.preview(name, "stop") == plan
            receipt = board.confirm(plan["id"])
            assert receipt["state"] == "committed"
            assert board.confirm(plan["id"]) == receipt
            with pytest.raises(ValueError, match="already stopped"):
                board.preview(name, "stop")
        assert len(board.status()["plans"]) == MAX_PLANS
        assert not board.live
        assert all(child.poll() is not None for child in board.children)
    with Platform(folder) as reopened:
        assert reopened.children == []
        assert all(not row["running"] for row in reopened.status()["apps"].values())


def test_damaged_artifact_allows_stop_without_bypassing_start_checks(tmp_path, monkeypatch):
    folder = tmp_path / "state"
    with Platform(folder) as board:
        deployed = board.confirm(board.preview("catalog", version=1)["id"])
        process = board.live["catalog"].process
        monkeypatch.setitem(PINS, "catalog-1.json", "0" * 64)
        stop = board.preview("catalog", "stop")
        assert stop["digest"] == deployed["digest"]
        assert board.confirm(stop["id"])["state"] == "committed"
        assert process.poll() is not None
        with pytest.raises(ValueError, match="hash"):
            board.preview("catalog", "start")
    with Platform(folder) as reopened:
        assert reopened.children == []
        assert reopened.status()["apps"]["catalog"]["observed"] == "stopped"


def test_stop_after_failed_reconciliation_retains_off_target(tmp_path, monkeypatch):
    folder = tmp_path / "state"
    with Platform(folder) as board:
        board.confirm(board.preview("forecast", version=1)["id"])
    with monkeypatch.context() as patch:
        patch.setitem(PINS, "forecast-1.json", "0" * 64)
        with Platform(folder) as unavailable:
            assert not unavailable.live
            assert unavailable.status()["apps"]["forecast"]["running"]
            plan = unavailable.preview("forecast", "stop")
            assert unavailable.confirm(plan["id"])["state"] == "committed"
    with Platform(folder) as restored:
        assert not restored.live
        assert not restored.status()["apps"]["forecast"]["running"]


def test_interrupted_stop_rolls_back_receipt_and_desired_state(tmp_path, monkeypatch):
    with Platform(tmp_path / "state") as board:
        board.confirm(board.preview("catalog", version=2)["id"])
        plan = board.preview("catalog", "stop")
        finish = board._finish

        def interrupt(row, state, reason):
            result = finish(row, state, reason)
            if state == "committed":
                raise KeyboardInterrupt
            return result

        with monkeypatch.context() as patch:
            patch.setattr(board, "_finish", interrupt)
            with pytest.raises(KeyboardInterrupt):
                board.confirm(plan["id"])
        assert board.status()["plans"][0] == plan
        assert board.route("catalog")["version"] == 2
        assert board.confirm(plan["id"])["state"] == "committed"
        assert not board.live
