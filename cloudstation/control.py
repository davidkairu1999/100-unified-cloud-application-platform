"""Serial operator control plane. A confirmed plan ID is its idempotency key."""

import fcntl
import sqlite3
from pathlib import Path
from threading import RLock
from time import monotonic_ns

from .catalog import APPS, PINS, artifact
from .runtime import Service, Unavailable

PLAN_CAPACITY = 256
# At capacity each app has its current generation and at most one possible
# successor from an existing preview. The first commit makes all its peers stale.
MAX_PLANS = PLAN_CAPACITY + 2 * len(APPS)

SCHEMA = """
CREATE TABLE IF NOT EXISTS apps(
 name TEXT PRIMARY KEY, version INTEGER, n INTEGER, prior INTEGER, prior_n INTEGER,
 running INTEGER, generation INTEGER, requests INTEGER DEFAULT 0, errors INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS plans(
 id INTEGER PRIMARY KEY, app TEXT, action TEXT, generation INTEGER, version INTEGER,
 n INTEGER, digest TEXT, fault INTEGER, state TEXT, reason TEXT DEFAULT '',
 created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP,
 app TEXT, kind TEXT, detail TEXT, ms REAL);
"""


class Platform:
    def __init__(self, folder: Path):
        if folder.resolve() != folder.absolute() or folder.is_symlink():
            raise ValueError("redirected workspace")
        folder.mkdir(exist_ok=True, parents=True, mode=0o700)
        for name in (
            "owner.lock",
            "control.db",
            "control.db-journal",
            "control.db-wal",
            "control.db-shm",
        ):
            path = folder / name
            if path.is_symlink() or (
                path.exists() and (not path.is_file() or path.stat().st_nlink != 1)
            ):
                raise ValueError("unsafe database path")
        marker = folder / "owner.lock"
        if not marker.exists():
            if any(folder.iterdir()):
                raise ValueError("refusing unmarked workspace")
            with marker.open("x") as stream:
                stream.write("cloudstation.1")
        if marker.stat().st_size != 14 or marker.read_bytes() != b"cloudstation.1":
            raise ValueError("incorrect ownership marker")
        self.handle = marker.open("a")
        self.lock = RLock()
        self.live = {}
        self.children = []
        self.db = None
        try:
            fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.db = sqlite3.connect(folder / "control.db", timeout=2, check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.executescript(SCHEMA)
            with self.db:
                for app in APPS:
                    self.db.execute(
                        "INSERT OR IGNORE INTO apps(name,n,running,generation) VALUES(?,3,0,0)",
                        (app,),
                    )
                for row in self.db.execute("SELECT * FROM plans WHERE state='applying'").fetchall():
                    self._finish(row, "uncertain", "interrupted, last verified target retained")
            self.reconcile()
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _event(self, app, kind, detail, ms=None):
        self.db.execute(
            "INSERT INTO log(app,kind,detail,ms) VALUES(?,?,?,?)", (app, kind, detail, ms)
        )
        self.db.execute("DELETE FROM log WHERE id<=(SELECT MAX(id) FROM log)-512")

    def _app(self, name):
        if name not in APPS:
            raise ValueError("unknown app")
        return dict(self.db.execute("SELECT * FROM apps WHERE name=?", (name,)).fetchone())

    def _plan(self, pid):
        if type(pid) is not int or not 1 <= pid <= MAX_PLANS:
            raise ValueError("invalid plan")
        row = self.db.execute("SELECT * FROM plans WHERE id=?", (pid,)).fetchone()
        if not row:
            raise ValueError("unknown plan")
        return dict(row)

    def preview(self, app, action="deploy", version=None, limit=3, *, fault=False):
        with self.lock, self.db:
            current = self._app(app)
            if type(limit) is not int or limit not in (1, 2, 3) or type(fault) is not bool:
                raise ValueError("invalid setting")
            if action not in ("deploy", "start", "rollback", "stop"):
                raise ValueError("unknown action")
            if action != "deploy":
                if fault or version is not None:
                    raise ValueError("only deploy accepts a release")
                if action == "rollback":
                    version, limit = current["prior"], current["prior_n"]
                else:
                    version, limit = current["version"], current["n"]
            count = self.db.execute("SELECT COUNT(*) FROM plans").fetchone()[0]
            if action == "stop":
                if not current["running"]:
                    raise ValueError("application is already stopped")
                if count >= PLAN_CAPACITY:
                    pending = self.db.execute(
                        "SELECT id FROM plans WHERE app=? AND generation=? "
                        "AND action='stop' AND state='preview' ORDER BY id LIMIT 1",
                        (app, current["generation"]),
                    ).fetchone()
                    if pending:
                        return self._plan(pending["id"])
                # Shutdown must remain possible if the on-disk artifact is lost.
                last = self.db.execute(
                    "SELECT digest FROM plans WHERE app=? AND generation=? AND state='committed'",
                    (app, current["generation"] - 1),
                ).fetchone()
                if not last:
                    raise ValueError("missing deployment receipt")
                digest = last["digest"]
            elif count >= PLAN_CAPACITY:
                raise ValueError("plan capacity reached")
            else:
                digest = artifact(app, version)["sha256"]
            if count >= MAX_PLANS:
                raise ValueError("plan capacity reached")
            pid = self.db.execute(
                "INSERT INTO plans(app,action,generation,version,n,digest,fault,state) "
                "VALUES(?,?,?,?,?,?,?,'preview')",
                (app, action, current["generation"], version, limit, digest, int(fault)),
            ).lastrowid
            self._event(app, "preview", f"plan {pid} for {action}")
            return self._plan(pid)

    def _finish(self, plan, state, reason):
        self.db.execute("UPDATE plans SET state=?,reason=? WHERE id=?", (state, reason, plan["id"]))
        self._event(plan["app"], "operation", f"{plan['id']} {state} {reason}")
        if state in {"rejected", "uncertain"}:
            self._event(plan["app"], "incident", reason)
        return self._plan(plan["id"])

    def _candidate(self, app, version, limit, fault=False):
        if len(self.children) >= 512:
            raise Unavailable("child lifetime limit")
        child = Service(app, version, limit, fault)
        self.children.append(child.process)
        try:
            child.get("/health")
            child.get("/sample")
        except BaseException:
            child.close()
            raise
        return child

    def confirm(self, pid):
        """Called only on the explicit confirm operation. Retries return the saved result."""
        with self.lock:
            plan = self._plan(pid)
            if plan["state"] != "preview":
                return plan
            app = plan["app"]
            current = self._app(app)
            with self.db:
                if current["generation"] != plan["generation"]:
                    return self._finish(plan, "stale", "preview again after state change")
                self._finish(plan, "applying", "operator confirmed")
                if plan["action"] == "stop":
                    # No launch or validation is involved. An interrupted transaction
                    # leaves the same preview available, including a reserved stop.
                    self.db.execute(
                        "UPDATE apps SET running=0,generation=generation+1 WHERE name=?", (app,)
                    )
                    self._event(app, "health", "stopped")
                    receipt = self._finish(plan, "committed", f"stop v{plan['version']}")
            if plan["action"] == "stop":
                if app in self.live:
                    self.live[app].close()
                    del self.live[app]
                return receipt
            try:
                if artifact(app, plan["version"])["sha256"] != plan["digest"]:
                    raise ValueError("binding changed")
                candidate = self._candidate(app, plan["version"], plan["n"], bool(plan["fault"]))
            except (OSError, ValueError, Unavailable):
                with self.db:
                    self._event(app, "health", "candidate failed")
                    return self._finish(plan, "rejected", "candidate integrity or readiness failed")
            old = self.live.get(app)
            changed = (current["version"], current["n"]) != (plan["version"], plan["n"])
            previous = (
                (current["version"], current["n"])
                if changed
                else (current["prior"], current["prior_n"])
            )
            try:
                with self.db:
                    self.db.execute(
                        "UPDATE apps SET version=?, n=?, prior=?, prior_n=?, running=1, "
                        "generation=generation+1 WHERE name=?",
                        (plan["version"], plan["n"], *previous, app),
                    )
                    self._event(app, "health", "candidate verified")
                    receipt = self._finish(
                        plan, "committed", f"{plan['action']} v{plan['version']}"
                    )
            except BaseException:
                candidate.close()
                raise
            self.live[app] = candidate
            if old:
                old.close()
            return receipt

    def _healthy(self, app):
        service = self.live.get(app)
        if not service:
            return False
        try:
            service.get("/health")
        except Unavailable:
            return False
        return True

    def reconcile(self):
        with self.lock:
            for app in APPS:
                row = self._app(app)
                if not row["running"] or self._healthy(app):
                    continue
                old = self.live.pop(app, None)
                if old:
                    old.close()
                try:
                    child = self._candidate(app, row["version"], row["n"])
                except (Unavailable, ValueError, OSError):
                    with self.db:
                        self._event(app, "incident", "reconciliation failed, unroutable")
                else:
                    self.live[app] = child
                    with self.db:
                        self._event(app, "health", "restored verified target")

    def route(self, app):
        with self.lock:
            desired = self._app(app)
            start = monotonic_ns()
            failed = True
            try:
                if not desired["running"] or not self._healthy(app):
                    raise Unavailable("no healthy target")
                payload = self.live[app].get("/sample")
                if payload["version"] != desired["version"]:
                    raise Unavailable("unexpected release")
                failed = False
                return payload
            finally:
                elapsed = (monotonic_ns() - start) / 1_000_000
                with self.db:
                    self.db.execute(
                        "UPDATE apps SET requests=requests+1,errors=errors+? WHERE name=?",
                        (int(failed), app),
                    )
                    self._event(app, "request", "failed" if failed else "ok", elapsed)
                    if failed:
                        self._event(app, "incident", "request unavailable")

    def status(self):
        with self.lock, self.db:
            apps = {}
            for app in APPS:
                row = self._app(app)
                healthy = self._healthy(app)
                child = self.live.get(app)
                observed = (
                    "healthy" if healthy else ("unavailable" if row["running"] else "stopped")
                )
                self._event(app, "health", observed)
                apps[app] = row | dict(
                    observed=observed,
                    observed_version=(child.identity["version"] if healthy else None),
                    endpoint=f"127.0.0.1:{child.port}" if healthy else None,
                )
            plans = [dict(r) for r in self.db.execute("SELECT * FROM plans ORDER BY id DESC")]
            log = [dict(r) for r in self.db.execute("SELECT * FROM log ORDER BY id DESC")]
            return dict(apps=apps, plans=plans, log=log, artifacts=PINS.copy())

    def close(self):
        with self.lock:
            failures = []
            for child in list(self.live.values()):
                try:
                    child.close()
                except Exception as error:
                    failures.append(error)
            self.live.clear()
            if self.db is not None:
                self.db.close()
            self.handle.close()
            if failures:
                raise ExceptionGroup("child cleanup failed", failures)
