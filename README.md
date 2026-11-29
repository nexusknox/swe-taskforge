# SWE TaskForge

[![CI](https://github.com/nexusknox/swe-taskforge/actions/workflows/ci.yml/badge.svg)](https://github.com/nexusknox/swe-taskforge/actions/workflows/ci.yml)

**Author, package, verify and grade realistic software-engineering challenges, with untrusted submissions always run inside a locked-down Docker sandbox.**

TaskForge treats a coding challenge as an engineering artifact that must be
*proven* correct before anyone attempts it:

* the **reference solution must pass** every acceptance criterion, repeatedly
  (flaky tests are detected);
* the **deliberately broken starter must fail for the intended reasons**: the
  declared-broken criteria fail through assertions whose messages match the
  intended defect, and every other criterion passes;
* every test belongs to exactly one **acceptance criterion**, so grading is
  objective and each failure is explained in terms of a requirement.

It ships with three verified challenges built around real defect classes:

| Challenge | Domain | Seeded defects |
|-----------|--------|----------------|
| [`auth-tenant-rbac`](challenges/auth-tenant-rbac) | HMAC bearer tokens, RBAC, multi-tenancy | prefix signature comparison, optional/off-by-one expiry, roles compared as strings, admin tenant bypass |
| [`api-client-retries`](challenges/api-client-retries) | Payments API integration | idempotency key regenerated per retry (double charges), retrying 4xx, ignoring `Retry-After`, last page dropped |
| [`order-pricing-rules`](challenges/order-pricing-rules) | Checkout pricing and validation | float money with half-even rounding, tax before discount, coupon cap ignored, `True`/0/negative quantities accepted |

## Quick start

Requirements: Python ≥ 3.11 and Docker.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
scripts/build_runtime_image.sh             # builds taskforge-runtime:latest (pytest pinned by hash)
taskforge doctor                           # checks Docker and the image

taskforge list                             # challenges and their validation status
taskforge validate challenges/*            # static checks, executes nothing
taskforge verify challenges/auth-tenant-rbac   # reference passes, starter fails as intended
taskforge export challenges/auth-tenant-rbac /tmp/bundle   # what a candidate receives
taskforge evaluate challenges/auth-tenant-rbac /path/to/submission --markdown report.md
```

No Docker Hub access? See [`scripts/make_offline_base_image.sh`](scripts/make_offline_base_image.sh),
which builds an equivalent base image from the host's Python (that is how this
repository was developed and tested).

## Commands

| Command | What it does | Executes code? |
|---------|--------------|----------------|
| `new <id> --title …` | Scaffold a challenge from a template that verifies out of the box | no |
| `validate <dirs…>` | Schema + filesystem checks (AST-level test mapping, leak detection, editable-path solvability) | no |
| `verify <dir>` | Solvability verification (see below); `--json` / `--markdown` reports | yes: Docker, or `--runner local --unsafe-local` for trusted author code |
| `evaluate <dir> <submission>` | Grade a submission; `--public-only`, `--redact-hidden` for candidate-facing output | **Docker only**; refuses to run otherwise |
| `export <dir> <out>` | Candidate bundle: starter, public tests, generated `CHALLENGE.md`; leak-checked | no |
| `list`, `doctor` | Inventory, environment check | no |

Exit codes: `0` success/pass, `1` failed verification/evaluation, `2` usage or environment error.

## How grading works

```
submission dir ──intake──▶ editable files only ──┐
challenge starter ───────────────────────────────┼──▶ workspace ──(read-only mount)──▶ Docker sandbox
public + hidden tests + per-run canary ──────────┘                                          │
                                                       harness (PID 1) runs pytest as a child
                                                                                            │
report ◀── criteria mapping ◀── JUnit (defusedxml) ◀── last result line, harness reaps all processes
```

* **Intake** keeps only files matching `editable_paths`; it rejects symlinks,
  oversized files, and files Python or pytest auto-load (`conftest.py`,
  `sitecustomize.py`, `*.pth`, pytest configs). Tests always come from the challenge.
* A test case passes only if JUnit shows no failure, error or **skip**. A
  criterion passes only if all of its tests ran and passed. A run passes only
  if its status is `completed` and every criterion passed.
* Timeouts, OOM kills, crashes and inconsistent evidence (exit code vs JUnit,
  a canary that didn't fail, multiple result lines) never pass. Each has its
  own status and an explanation.

Example (the unmodified `api-client-retries` starter, abridged):

```
  [PASS] AC1 Charges are created and fetched correctly (mixed)
  [FAIL] AC3 Retried charges are idempotent (mixed)
         2 of 4 test case(s) did not pass:
           - tests/public/test_client.py::test_retry_reuses_the_same_idempotency_key:
             AssertionError: every retry of one charge must send the same Idempotency-Key, got ['key-1', 'key-2']
           - tests/hidden/test_client_hidden.py::test_lost_response_creates_exactly_one_charge:
             AssertionError: a retried charge must not be created twice; server holds 2 charges
```

## Verification semantics

`taskforge verify` runs these checks and marks a challenge VERIFIED only if all pass
([details](docs/ARCHITECTURE.md#verification)):

`static_validation` · `reference_passes` (N runs) · `reference_deterministic` ·
`all_tests_mapped` · `starter_runs_cleanly` · `starter_fails:<AC>` per expected-broken
criterion (assertion failures, optional message regex) · `starter_passes_unbroken_criteria` ·
`starter_deterministic` · `public_signal` (candidates can observe the defect).

Generated reports for the shipped challenges are in [`docs/verification/`](docs/verification).

## Test suite (actual results)

Final run on 2026-11-27 in the development sandbox (Python 3.13, Docker 29.9, runtime image built from the offline base):

```
$ TASKFORGE_REQUIRE_DOCKER=1 pytest
166 passed, 1 xfailed in 49.19s
```

* **Unit (145):** schema, glob semantics, path safety, static validation, intake rules,
  workspace assembly, JUnit parsing (including JUnit generated by real pytest), status matrix,
  canary, redaction, export leak detection, CLI exit codes.
* **Integration (11):** every shipped challenge verifies in Docker; partial and overfit
  submissions score exactly the criteria they fix; tampered tests and planted
  `conftest.py`/`sitecustomize.py` are ignored or rejected; redacted reports leak no
  hidden test names; exported bundles run with plain pytest.
* **Regression, hostile submissions (11):** no network, read-only filesystem, unprivileged
  with no capabilities, infinite loop → `timeout`, 2 GiB allocation → `resource_limit`,
  fork bomb contained by the pid limit, detached processes reaped, 50 MiB stdout flood
  bounded, forged result line ignored, blanket pytest tampering detected by the canary.
  One **strict xfail** documents a known gap (targeted tampering; see below).

The non-Docker subset (148 tests at the time) also passed on Python 3.11 and 3.12. The
Windows fixes made after that run (`ee98ed4`, `39a7278`, `b6e4770`) added regression tests;
the non-Docker subset is now 151 tests (re-run on 2026-11-29, Python 3.13: 151 passed).

### Continuous integration

[GitHub Actions](.github/workflows/ci.yml) runs on every push to `main` and every pull request:

* **static-and-unit** (Python 3.11, 3.12, 3.13, 3.14): ruff, ruff format, mypy,
  `taskforge validate` on every challenge, and the non-Docker tests.
* **docker**: builds the runtime image from `python:3.12-slim`, runs `taskforge doctor`,
  the Docker tests with `TASKFORGE_REQUIRE_DOCKER=1`, and `taskforge verify` on every
  shipped challenge, uploading the verification reports as an artifact.

The first run to pass every job was on `725e4c3`. The run before it failed in the docker
job with `Permission denied` (exit 126): the shell scripts had been committed from Windows
without the executable bit. `725e4c3` restores the bit.

## Known limitations

* **Grading integrity vs in-process tampering.** Candidate code is imported by the
  tests, so it runs inside the pytest process and can rewrite test outcomes. The canary
  catches blanket tampering. Tampering that deliberately spares the canary is
  *not* detected (the strict-xfail regression test proves this). Closing the gap needs
  out-of-process test oracles; see [SECURITY.md](docs/SECURITY.md). The sandbox
  protects the **host** regardless.
* Python-only challenges; one runtime image for all challenges; no per-challenge
  third-party dependencies yet.
* Docker isolation is container-level (shared kernel). For hostile, high-volume use,
  run under gVisor/Kata or in disposable VMs.
* No HTTP API or persistence: TaskForge is a CLI/library by design (see [DECISIONS.md](docs/DECISIONS.md)).

## Documentation

* [Architecture](docs/ARCHITECTURE.md): components, data flow, verification and grading rules
* [Authoring guide](docs/AUTHORING.md): writing a challenge that verifies
* [Security model](docs/SECURITY.md): threat model, controls, evidence, residual risks
* [Design decisions](docs/DECISIONS.md): trade-offs and alternatives considered

## Layout

```
src/taskforge/          models, loader, validate, workspace, runners/, harness/, results,
                        verify, evaluate, export, scaffold, report, cli
src/taskforge/templates/python-module/   scaffold used by `taskforge new`
challenges/<id>/        challenge.yaml, starter/, reference/, tests/{public,hidden}/, support/, README.md (author notes)
docker/                 runtime.Dockerfile, hash-locked requirements
scripts/                build_runtime_image.sh, make_offline_base_image.sh
tests/                  unit/, integration/, regression/, fixtures/
```

## License

MIT
