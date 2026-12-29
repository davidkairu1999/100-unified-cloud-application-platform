# Operator, controller and applications

```text
Terminal or JSON lines
       │   preview → confirm plan ID
       ▼
SQLite control plane ── application targets, receipts, event window
       │
       ├── Catalog   ── GET /health → GET /sample → items
       └── Forecast  ── GET /health → GET /sample → outlook
```

## Trusted artifacts and configuration

The package includes four immutable JSON inputs under cloudstation/data. The Python catalog pins their exact SHA-256 digests. Each manifest specifies application, integer version, fixed route and bounded synthetic entries. Both controller and service validate the digest and schema. The trusted launcher accepts only the packaged module and one of the two fixed names and versions. Configurable output count is 1–3. The drill flag selects a known unhealthy mode. There are no commands, URLs or code uploads in a plan. Hashes detect changed data against a trusted package. They do not authenticate a replaced package.

Each service binds IPv4 127.0.0.1 with OS-assigned port zero and receives an ephemeral instance key from its supervisor on a private pipe and reports only the assigned port. The controller never persists that key. It uses a fixed path, no proxy, no redirects, a two-second network timeout and bounded responses. The PID, version, digest, application and exact data must match before acceptance. Health checks run on requests and status observations. The router is inside the operator process. No public gateway listens for client traffic.

## Transitions and recovery

A file lock excludes another controller. A reentrant lock serializes transitions, routes and observations within the process. The SQLite journal stores a generation, desired running flag, verified version/configuration and one prior target per app. Each plan has immutable target columns and mutable operation state. The integer plan ID doubles as a retry key for confirmation. Every successful transition advances the generation. An obsolete preview becomes stale.

1. Preview records the resolved target and digest without launching anything. For a launch, confirmation commits the applying state before touching the runtime.
2. A candidate has eight seconds to return its endpoint. Verify both health and the application response. A failed check closes the candidate, records an incident and retains the existing route.
3. Commit the new target and receipt together, change the live handle while still holding the lock, then close the replaced process. A stop commits an off target. A rollback previews the prior successful version **and** its configuration, then uses normal validation again.
4. After controller loss, an applying plan becomes uncertain. Inspect history before issuing another plan. Reconciliation creates fresh processes only for committed running targets. It never trusts a stored PID. On a failed restart it retains desired state and reports an unavailable route. It does not keep retrying in the background.

SQLite and a live OS process cannot commit atomically together. Loss after the durable commit but before routing may briefly interrupt access. This laboratory has a single host and no distributed consensus, remote control, cloud credentials, zero-downtime guarantee or hostile-tenant sandbox.

## Stopping a service safely

A stop targets the current running generation. Its preview displays the digest from that generation's committed receipt. It can therefore turn off a desired target even when the manifest has disappeared, the bytes are damaged or reconciliation could not start a process. Starting, promoting or rolling back still requires successful artifact verification.

Confirmation commits the off target and the stop receipt in one SQLite transaction before closing the owned child. An interruption inside that transaction preserves the preview for another confirmation. A committed stop remains off across controller restarts.

Ordinary previews stop at 256 plans. Four additional slots are reserved for shutdown. At capacity, a repeated stop preview returns the pending stop for the same application and generation. Each of the two applications may need one stop for its current generation and one more if an already previewed deployment wins the race. That deployment invalidates every competing preview for the previous generation. The ledger therefore stays bounded at 260 plans without blocking shutdown.

## Commands and observations

The [README](../README.md) includes a complete session. The JSON mode emits one controller greeting, one object or list per line of input, and a final child-cleanup receipt. It shares the human command parser. Use help for the grammar. Capture the ID from a preview and issue confirm ID. Commands are limited to 100 ASCII characters. The CLI accepts no external service addresses.

Status samples health and reports request and error counters per service. Route measures the full health probe plus data request with a monotonic timer. Audit retains the latest 512 events including health, incidents, elapsed milliseconds and operational changes. History lists persistent plan receipts outside that window. Incidents can age out. Rows use UTC SQLite timestamps.

A healthy session has up to two stable processes and one candidate. The session limits launched children to 512. Exit closes each owned stdin pipe, waits two seconds and escalates only against the captured child handle if needed. Children also observe pipe closure on controller loss. These controls cannot guarantee cleanup after OS failure.
