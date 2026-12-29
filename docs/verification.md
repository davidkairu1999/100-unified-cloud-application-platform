# Verification

Follow the [installation steps](../README.md), including the editable install for child interpreters, then run in the checkout root.

```sh
.venv/bin/ruff check cloudstation tests scripts
.venv/bin/ruff format --check cloudstation tests scripts
.venv/bin/pytest --cov=cloudstation --cov-branch --cov-report=term-missing
.venv/bin/python -m pip check
.venv/bin/python -m pip_audit -r requirements-dev.txt --require-hashes --disable-pip
TMPDIR="$PWD/.scratch/build-temp" .venv/bin/python -m build --no-isolation
.venv/bin/python scripts/verify_wheel.py
```

The demo uses the same parser and control plane as the interactive console. A parent sends fixed commands to a real CLI process, checks each response, waits for exit and starts another CLI against the same private SQLite folder. Seven child generations include the rejected candidate. The final unavailable route is intentional and must increment the error counter. The evidence retains observation history, latencies and process IDs without instance keys.

Tests exercise all four artifacts, competing confirmations, stale plans, real process loss, recovery, a controlled interruption after the applying checkpoint, digest mismatch, malformed commands, unknown storage and narrow terminal layouts. A twelve-request workload has a generous fifteen-second limit for detecting severe regressions. The exercise measures one machine, with no throughput or uptime claim. Coverage includes only instrumented pytest code. Child-process execution is verified independently through responses and cleanup receipts.

## Recorded authoring verification — 2026-12-28 (America/New_York)

The full quality runner passed Ruff lint and format, pytest, dependency consistency, hash-locked dependency audit, source/wheel builds, and a clean installed-wheel real runtime demonstration.

- Tests: 47 collected, 0 failures, 0 errors, 0 skipped.
- Statements: 514/573 (89.70%).
- Branches: 156/192 (81.25%).
- Combined coverage: 87.58%.
- Dependency audit: 47 distributions, 0 known findings at audit time.
- Direct actual runtime: PASS; 11 named scenario checks, reported separately from pytest cases.
- Clean installed wheel: real network/process demonstration passed from outside the source tree; temporary environment removed.
- Scoped cleanup: every recorded direct and installed-runtime cleanup condition passed.

Measurements: [quality.json](quality.json), [direct runtime](runtime.json), [installed runtime](installed-runtime.json), and [captured demonstration](demo.txt). The two runtime executions are repeated verification, not distinct feature or test-case counts. Their timings are measurements of a tiny synthetic demonstration, not throughput or scalability benchmarks.

This authoring evidence is distinct from Linux GitHub Actions. The batch release checkpoint records the matching published SHA and successful CI run. Source fingerprints cover program, tests, runtime scripts and dependency/CI configuration; report sealing happens afterward. The authoring archive hash describes the archive built during that gate, before these measured reports were sealed. CI builds the published documentation too. Dependency audit coverage does not constitute a complete native-library or infrastructure security assessment. Personal documentation review, code walkthrough and independent practice remain pending.
