# Explain the last healthy deployment

A manifest identifies the bytes we expect. A plan is a preview of an intended change. Desired state is what should run after a restart. Observed state is the result of a real health probe. A receipt records the decision so a repeated confirmation can return its original outcome.

1. Read catalog.py and compare the Catalog v1 and v2 data. Predict the new response with limit 1. Why is the digest different even when the returned list is identical?
2. Read service.py and runtime.py. Follow one request through the private startup pipe, health check and HTTP response. Find where a wrong instance or bad digest is rejected.
3. Read control.py, starting at preview and confirm. Predict the result of two previews at the same generation confirmed in reverse order. Test the prediction in the console.
4. Read __main__.py and drill.py. Trace drill, rollback and the second controller through the stored receipts. Use the recorded demo to explain why process IDs can change while a configuration remains the same.
5. Debug test_interrupted_request_is_uncertain_and_no_silent_promotion. Break at the applying record. Confirm that a new controller restores the prior target before retrying the old ID.

Interview questions

* Which facts can SQLite guarantee about a separate process?
* What prevents two simultaneous confirmations from starting two releases?
* What would a silent failure between health and the data request look like in the counters?
* Why can a rollback fail even if the version worked yesterday?

**Reserved independent challenge:** Add a second isolated local application environment with independent routing, resources, version history and scoped teardown.

Personal documentation review, source walkthrough and independent practice remain pending.
