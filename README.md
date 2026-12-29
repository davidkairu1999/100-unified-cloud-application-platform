# Cloudstation · Project 100

Run two small HTTP applications from one local terminal. Preview a deployment, promote a candidate, inspect the route, reject a failing version and roll back. The console shows desired and observed versions separately. All traffic stays on IPv4 loopback.

## Install and start

Use a fresh checkout with Python 3.12 on macOS or Linux.

```sh
mkdir -p .scratch/build-temp evidence
python3.12 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements-dev.txt
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
.venv/bin/python -I scripts/demo.py
.venv/bin/cloudstation
```

## Operator exercise

These plan IDs apply to a new board. Use the actual ID and check the application, artifact digest, version, failure setting and item limit before each confirmation.

```text
deploy catalog 1
confirm 1
deploy forecast 1 1
confirm 2
route catalog
route forecast
deploy catalog 2
confirm 3
drill catalog 1
confirm 4
incidents
rollback catalog
confirm 5
status
quit
```

Start the console again in the same directory. Reconciliation starts fresh processes for the last verified running targets. Inspect the desired and observed versions, then shut down explicitly.

```text
route catalog
history
stop catalog
confirm 6
stop forecast
confirm 7
quit
```

Quit or EOF reaps owned children. A confirmed stop also changes the desired state for future sessions. The demo uses its own temporary directory, reaps both controllers and deletes only that temporary board. To preserve a stopped session before starting over, move .scratch/cloudstation to a new unused location within the checkout. Use `mv -n .scratch/cloudstation .scratch/saved-session` only when that destination is absent.

[Architecture](docs/architecture.md) · [Testing](docs/verification.md) · [Study guide](docs/learning-guide.md) · [Report](docs/project-report.md)
