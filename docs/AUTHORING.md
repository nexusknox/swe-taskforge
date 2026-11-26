# Authoring a challenge

## 1. Scaffold

```bash
taskforge new rate-limiter-bug --title "Fix the token-bucket rate limiter" --dest challenges
taskforge verify challenges/rate-limiter-bug      # the template verifies as-is
```

The template is a complete, working example (a pagination off-by-one). Replace
its code, tests and text with your own, re-running `validate` as you go.

## 2. Layout

```
challenges/<id>/
  challenge.yaml          # the definition (directory name must equal `id`)
  starter/                # what candidates receive: realistic code with deliberate defects
  reference/              # ONLY the files that change: overlaid onto the starter
  tests/public/           # shipped to candidates
  tests/hidden/           # never shipped; used for grading and verification
  support/                # optional: fakes/helpers importable by both suites (shipped)
  README.md               # author notes: seeded defects, rationale (not shipped)
```

## 3. `challenge.yaml` reference

```yaml
schema_version: 1
id: rate-limiter-bug               # lowercase slug, == directory name
title: "…"                          # 5–120 chars
version: 1.0.0                      # semver; bump when tests or code change
difficulty: intermediate            # beginner | intermediate | advanced | expert
categories: [reliability, debugging]  # see taskforge.models.Category
estimated_minutes: 45
summary: One line shown in listings.
description: |                       # the candidate-facing brief (≥ 50 chars)
  …
requirements:                       # R<n>; every requirement must be covered by ≥1 criterion
  - id: R1
    text: …
constraints: [ … ]                  # shown to candidates
editable_paths: ["src/pkg/**"]      # glob dialect: * within a segment, ** = any depth
acceptance_criteria:                # AC<n>; each test belongs to exactly one criterion
  - id: AC1
    title: …
    description: …
    requirements: [R1]
    tests:
      - public/test_x.py::test_name
      - hidden/test_y.py::TestClass::test_name
environment:                        # all optional
  python_path: [src]
  timeout_seconds: 60               # 5–900
  memory_mb: 512                    # 64–4096
  cpus: 1.0
  pids_limit: 128
  image: null                       # override the runtime image
layout:                             # all optional; defaults shown
  starter: starter
  reference: reference
  public_tests: tests/public
  hidden_tests: tests/hidden
  support: null                     # e.g. "support"
verification:
  reference_runs: 3                 # determinism check
  starter_runs: 2
  expected_starter_failures:        # ≥ 1
    - criterion: AC2
      message_pattern: "must round half-up"   # regex over failure message + traceback
```

## 4. Writing good tests

* **One criterion per behaviour, several tests per criterion.** Put the
  most direct check in `public/`, and the edge cases a shortcut fix would miss in
  `hidden/` (boundaries, other status codes, other page shapes).
* **Failure messages are the candidate's feedback.** Use assertion messages that
  state the rule (`"tax must be charged on the amount after the discount (80.00), got 10.00"`).
  `message_pattern` then pins that the starter fails *for that reason*.
* **Prefer assertion failures to errors.** Verification requires expected-broken
  criteria to fail via assertions. If the defect makes code raise the wrong
  exception, catch it and `pytest.fail(...)` with a message (see `expect_raises`
  in `challenges/auth-tenant-rbac/support/docvault_testkit.py`).
* **Never derive expected values from the reference.** Compute them from the
  written rules (by hand, or with an independent calculation), or the tests
  merely encode whatever the reference does.
* **Determinism:** inject clocks, sleep functions and ID/random factories; no
  real network (the sandbox has none) and no wall-clock time.
* **Unbroken criteria matter.** Criteria that pass on the starter pin behaviour a
  candidate must not break, and catch "fixes" that over-restrict.
* **Fakes over mocks** for integrations: a small in-memory server
  (`challenges/api-client-retries/support/payfake.py`) tests behaviour, not call sequences.

## 5. Iterate

```bash
taskforge validate challenges/<id>                            # fast, static
taskforge verify challenges/<id> --markdown /tmp/verify.md    # Docker
taskforge verify challenges/<id> --runner local --unsafe-local # no Docker; trusted code only
taskforge evaluate challenges/<id> challenges/<id>/starter     # see exactly what a candidate sees
taskforge export challenges/<id> /tmp/bundle && (cd /tmp/bundle && python -m pytest tests/public)
```

Common verification failures and what they mean:

| Check | Typical cause |
|-------|---------------|
| `reference_passes` | the reference is wrong, or a test's expected value is |
| `starter_fails:ACn` message mismatch | the starter fails, but the message doesn't describe the defect; improve the test message |
| `starter_fails:ACn` errors | the defect raises an exception; catch it and fail with a message |
| `starter_passes_unbroken_criteria` | a test of an "unbroken" criterion is coupled to a seeded defect; isolate it (e.g. `tax_rate: 0` when testing eligibility) |
| `public_signal` | only hidden tests catch the defect, so candidates get no feedback |
| `reference.not_editable` (static) | the reference touches a file outside `editable_paths` |
