# Design decisions

Short records of the choices that shape TaskForge, with the alternatives considered.

## D1. CLI + library, no web service (yet)

**Decision:** ship a library with an argparse CLI. No FastAPI service, no database.
**Why:** every core operation (validate, verify, evaluate, export) is a pure function
over files and returns a Pydantic report. A service adds auth, queues, persistence
and a larger attack surface without making grading more correct. The report models
are already JSON-serialisable, so a service can wrap them later.
**Trade-off:** no multi-user submission tracking.

## D2. Tests map to criteria, explicitly and exhaustively

**Decision:** each test node belongs to exactly one acceptance criterion;
unmapped tests are a validation error.
**Why:** this makes pass/fail objective and explainable per requirement, and stops
tests from being silently ignored by grading. Alternative considered: score by
percentage of tests passed. Rejected because it rewards many trivial tests and
explains nothing.

## D3. Verification proves the starter fails *for the intended reason*

**Decision:** expected-broken criteria must fail via assertion failures, optionally
matching a message regex; all other criteria must pass on the starter.
**Why:** "the starter fails" is too weak. It is satisfied by an import error or a
broken fixture. While authoring `order-pricing-rules`, this check flagged a test
whose failure message didn't describe the defect, and `reference_passes`
caught a bug in the first reference solution.

## D4. Docker for every untrusted run; local runner is opt-in and author-only

**Decision:** `evaluate` cannot use the local runner; `verify` can only with
`--unsafe-local`. Alternatives: nsjail/bubblewrap (lighter, but less portable to
CI and developer laptops), gVisor (stronger, recommended as a runtime in
[SECURITY.md](SECURITY.md), compatible with this design since it is a Docker runtime).

## D5. Harness inside the container; pytest as a child process

**Decision:** a stdlib-only harness runs as PID 1 (`python -I`), runs pytest as a
child, enforces the timeout, reaps all processes, and prints one result line last.
**Why:** it keeps the exit code and timeout enforcement outside the candidate's
interpreter, bounds output, and needs no writable host mount. The alternative
considered, a writable bind-mounted `/out` for the JUnit file, was rejected
because a submission could fill the host disk through it.
The harness is mounted from the installed package, so changing it needs no image rebuild.

## D6. One generic runtime image; challenges mounted at run time

**Decision:** the image contains only Python and hash-locked pytest. Challenge
code and tests are bind-mounted read-only.
**Why:** one image to build, scan and pin. **Trade-off:** challenges cannot
declare third-party dependencies yet; the three shipped challenges deliberately
use only the standard library. A future `environment.requirements` could build
per-challenge layers from hash-locked wheels, using the same offline pattern as
`build_runtime_image.sh`.

## D7. Offline, reproducible image builds

**Decision:** wheels are downloaded on the host with `--require-hashes` and
installed into the image with `--no-index`.
**Why:** the build step needs no network, and the runtime is bit-for-bit
reproducible apart from the base image. This also made development possible in an
environment without Docker Hub access (`make_offline_base_image.sh`).

## D8. Canary test against blanket result tampering

**Decision:** every run includes a randomly named test that must fail with a random token.
**Why:** cheap, catches the most obvious in-process attack (patching pytest
reports to "passed"), and adds no burden to authors.
**Known limit:** a targeted attack can spare the canary. This is documented and
pinned by a strict-xfail test rather than hidden.

## D9. YAML definitions validated by strict Pydantic models

**Decision:** `yaml.safe_load` + `extra="forbid"` models with cross-field validation.
**Why:** human-friendly authoring with machine-checked structure. A misspelt key is
an error, not silently ignored.
