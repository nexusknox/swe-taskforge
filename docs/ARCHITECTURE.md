# Architecture

TaskForge is a Python library with a thin CLI. Every stage is a plain function
over Pydantic models, so the same code paths serve the CLI, the tests and any
future service wrapper.

## Components

| Module | Responsibility | Executes untrusted code? |
|--------|----------------|--------------------------|
| `models.py` | Strict Pydantic schema for `challenge.yaml` (`extra="forbid"`), cross-field rules: requirement coverage, unique test→criterion mapping, ≥1 public test, valid regexes, confined paths | no |
| `paths.py` | Relative-path normalisation (no `..`, absolute, `\`, NUL), a precisely specified glob dialect, `safe_join`, symlink-reporting tree walk | no |
| `loader.py` | `yaml.safe_load` → `ChallengeSpec`; directory name must equal the id; size cap | no |
| `validate.py` | Filesystem checks (below). Test discovery via **AST**, never import | no |
| `workspace.py` | Submission intake rules; assembles the run directory; writes the per-run canary | no |
| `runners/docker.py` | Builds and runs the locked-down `docker run`; host-side deadline; OOM detection; bounded output capture; container cleanup | yes, isolated |
| `runners/local.py` | Same harness on the host, **no isolation**; author-only, opt-in | yes, unisolated |
| `harness/harness.py` | Runs *inside* the sandbox as PID 1 (`python -I`); runs pytest as a child with a sanitised env and the toolkit's own pytest config; reaps all processes; prints one result line | (hosts it) |
| `results.py` | Parses JUnit (defusedxml, DTDs forbidden), checks consistency and canary, maps cases → criteria, derives run status | no |
| `verify.py` | Solvability verification | via runner |
| `evaluate.py` | Runs reference/starter/submissions; refuses unisolated runners for submissions | via runner |
| `export.py` | Candidate bundle + hash-based leak check | no |
| `report.py` | `EvaluationReport` / `VerificationReport` models, Markdown rendering, redaction | no |
| `scaffold.py` | `taskforge new` from `templates/` | no |

## Data flow

```
challenge.yaml ─▶ loader ─▶ ChallengeSpec ─▶ validate (static)
                                   │
              ┌────────────────────┴──────────────────────┐
     reference overlay / starter / submission intake    tests (public, hidden, support)
              └──────────────▶ workspace (temp dir) ◀──────┘  + canary (.taskforge/test_canary_<nonce>.py)
                                   │  mounted read-only at /work
                                   ▼
                    DockerRunner ─▶ container: harness (PID 1) ─▶ pytest child
                                   │  stdout: … TASKFORGE-RESULT:<b64 json>   (last line wins)
                                   ▼
                    RunOutcome ─▶ results.build_report ─▶ EvaluationReport ─▶ JSON / Markdown / terminal
```

## Workspace layout

```
/work/<starter files>          editable files overlaid from reference or submission
/work/tests/public/            from the challenge
/work/tests/hidden/            from the challenge (omitted in --public-only runs)
/work/tests/support/           optional shared fakes, on PYTHONPATH
/work/.taskforge/test_canary_<nonce>.py
/harness/{harness.py,pytest.ini}   mounted read-only from the installed package
/tmp                            64 MiB tmpfs, the only writable path
```

Tests are collected with `--import-mode=importlib` (public and hidden files may
share basenames), `--continue-on-collection-errors` (one broken module doesn't
hide every other result), `-p no:cacheprovider`, and
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`.

## Static validation

`validate_challenge` reports issue codes (all tested in `tests/unit/test_validate.py`):

| Code | Meaning |
|------|---------|
| `layout.missing`, `layout.not_directory`, `starter.empty`, `reference.empty` | structural |
| `tree.symlink`, `tree.special_file` | challenge content must be regular files |
| `source.syntax` | Python sources must compile (via `compile()`, no execution) |
| `starter.reserved_path` | starter collides with `tests/public`, `tests/hidden`, `tests/support`, `.taskforge` |
| `reference.not_editable` | reference changes a file candidates may not change → **unsolvable as specified** |
| `reference.identical` | reference changes nothing |
| `reference.forbidden_name` | reference relies on a file type intake always strips |
| `hidden.leaked`, `reference.leaked` | starter/public/support contains a copy of a hidden test or of the solution |
| `criteria.unknown_test_file`, `criteria.unknown_test` | criterion references a test that does not exist |
| `tests.unmapped` | a test exists that no criterion references (it would be silently ungraded) |
| `editable.unused` (warning) | an editable pattern matches nothing |

## Verification

A challenge is VERIFIED only when every check passes:

1. **static_validation**: no static errors. If this fails, nothing is executed.
2. **reference_passes**: the reference passes every criterion in each of `reference_runs` runs.
3. **reference_deterministic**: identical per-test outcomes across reference runs.
4. **all_tests_mapped**: no executed test falls outside the criteria mapping.
5. **starter_runs_cleanly**: no timeout, crash or collection error on the starter, so candidates see readable failures.
6. **starter_fails:<AC>**: each expected-broken criterion fails in every starter run; its failing cases are assertion **failures** (not errors or skips); if `message_pattern` is set, some failure message matches it.
7. **starter_passes_unbroken_criteria**: every other criterion passes on the starter.
8. **starter_deterministic**.
9. **public_signal**: at least one public test fails on the starter.

Check 6 is the "fails for the intended reason" guarantee. While authoring
`order-pricing-rules` it caught a test whose failure message didn't describe
the defect. Check 2 caught a real bug in the first reference solution.

## Grading rules

* **Case**: passes iff JUnit records no `failure`, `error` or `skipped` child.
  Duplicate entries for one node (e.g. call + teardown) keep the worst outcome.
  Parametrised cases (`test_x[...]`) all belong to `test_x`.
* **Criterion**: `passed` iff every in-scope referenced test produced ≥1 case
  and all of them passed; `not_run` if all its tests are hidden in a public-only
  run; otherwise `failed`, with an explanation that names each failing case and
  its first message line, missing tests, and related collection errors.
* **Run status**, in precedence order: `infrastructure_error` (Docker/image
  problem) → `timeout` → `resource_limit` (OOM) → `crashed` (no harness result) →
  `integrity_error` (oversized/DTD JUnit, canary not failing, exit code
  inconsistent with JUnit) → `completed`.
* **Passed** iff status is `completed` and no criterion failed.

## Reports

`EvaluationReport` (JSON via Pydantic, Markdown via `to_markdown()`) contains
challenge/version, subject, scope, status, verdict, a summary, per-criterion
results with cases and explanations, runner/image, submission intake (accepted,
ignored sample, rejected with reasons) and diagnostics. `redacted()` produces a
candidate-facing copy without hidden test names, messages or raw output.
`VerificationReport` aggregates checks plus every underlying run report.
