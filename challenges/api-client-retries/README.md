# api-client-retries — author notes (not shipped to candidates)

**Domain:** third-party payments API integration (Stripe-like): idempotency,
retry policy, rate limiting, cursor pagination.

## Seeded defects

| Criterion | Defect in `starter/src/payclient/client.py` | Consequence |
|-----------|---------------------------------------------|-------------|
| AC3 | `Idempotency-Key` generated **inside** the retry loop. | A timeout after the server committed causes a second, distinct charge (the hidden `COMMIT_THEN_TIMEOUT` scenario shows two charges on the server). |
| AC4 | `RETRYABLE_STATUS` is defined but never used: every non-2xx is retried. | Declined cards (402), 404s and validation errors are retried 4 times and surface as `RetriesExhausted`. |
| AC5 | Backoff ignores `Retry-After`. | Client keeps hammering a rate-limited API. |
| AC6 | `while page["has_more"]: yield page; fetch next` drops the final page (and single-page results entirely). | Incomplete exports. |

AC1 (request shape, auth, parsing) and AC2 (input validation) pass on the starter.

## Test design

* `support/payfake.py` is an in-memory fake *server*, not a mock: it enforces
  auth, deduplicates by `Idempotency-Key`, pages with opaque cursors, and
  returns extra fields and lower-case currencies like the real API.
* Faults are scripted (`api.script(...)`), including "commit, then lose the
  response", the case that makes idempotency matter.
* Time and randomness are injected (`sleep=Recorder()`, `key_factory=counter_keys()`),
  so tests are deterministic and never actually sleep.
* `transport.py` and `errors.py` are not editable: they are the published contract.

## Hidden tests guard against

* special-casing 402 instead of implementing the retry policy;
* honouring `Retry-After` without the cap, or with a case-sensitive header lookup;
* fixing multi-page listings but not single/empty/exactly-full pages;
* retry logic that duplicates items when a page fetch is retried.
