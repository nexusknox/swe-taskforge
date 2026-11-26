# Security model

## Assets and trust boundaries

| Party | Trusted? | Notes |
|-------|----------|-------|
| Challenge author (starter, reference, tests, `challenge.yaml`) | yes, but validated | Static validation still treats paths as hostile (no traversal or symlinks), and `yaml.safe_load` is used |
| Candidate submission | **no** | Arbitrary Python that is *imported and executed* by the tests |
| Anything produced inside the sandbox (stdout, JUnit XML) | **no** | Candidate code can write to it |
| Host running TaskForge | asset | Must not be harmed or leaked from |
| Hidden tests and reference solution | asset | Must not reach candidates through exports or redacted reports |
| Grading verdict | asset | Should reflect the real test outcomes |

## Controls

### Host protection (submission → host)

Every submission run uses `DockerRunner`; `evaluate_submission` raises
`UnsafeRunnerError` for any runner whose `isolated` flag is false, and the CLI's
`evaluate` command has no local-runner option at all.

| Control | Mechanism | Evidence (`tests/regression/test_sandbox_hostile.py`) |
|---------|-----------|------------------------------------------------------|
| No network | `--network none` | `test_network_is_unreachable` (TCP to public IPs and the Docker bridge, DNS) |
| Immutable code and tests | workspace and harness bind-mounted **read-only**, `--read-only` rootfs | `test_filesystem_outside_tmp_is_read_only` (tries hidden tests, harness, `/etc`, `/usr`) |
| Unprivileged | `--user 65534:65534`, `--cap-drop ALL`, `no-new-privileges` | `test_runs_unprivileged_without_capabilities` (uid, `setuid(0)`, `CapEff`) |
| CPU time | in-container timeout kills the pytest process group; host deadline (`timeout + 30s`) runs `docker kill` | `test_infinite_loop_is_killed_at_the_time_limit` |
| Memory | `--memory` = `--memory-swap` | `test_memory_bomb_is_stopped` (observed: OOM kill → `resource_limit`) |
| Processes | `--pids-limit` | `test_fork_bomb_hits_the_pid_limit` |
| Stragglers | harness is PID 1 and `kill(-1)`s everything before reporting; container `rm -f` | `test_detached_background_process_does_not_outlive_the_run` |
| Disk | only `/tmp` (64 MiB tmpfs, `noexec`) is writable; `--ulimit fsize`; no writable host mount | (by construction) |
| Host memory via output | host keeps only the last 1 MiB of container stdout (`BoundedReader`) | `test_stdout_flood_is_bounded_on_the_host` (50 MiB flood) |
| Parser attacks | JUnit parsed with `defusedxml` (`forbid_dtd`, `forbid_entities`, `forbid_external`); size-capped at 8 MiB in the harness | `test_dtd_rejected`, `test_dtd_hidden_behind_long_prolog_rejected` |
| Stale containers | named containers, label `org.taskforge.run=1`, always removed in `finally` | asserted after timeout, fork-bomb and daemon tests |

### Submission intake (submission → workspace)

Only files matching `editable_paths` are taken. Even then, these are rejected:
symlinks, non-regular files, files > 512 KiB, and names Python or pytest
execute implicitly: `conftest.py`, `sitecustomize.py`, `usercustomize.py`,
`*.pth`, `pytest.ini`, `tox.ini`, `setup.cfg`, `pyproject.toml`, compiled
`*.pyc/*.so`. Whole submissions over 8 MiB, 500 files or 20 000 entries are
refused. Tests always come from the challenge, and pytest always uses the
toolkit's own config via `-c`. The harness runs with `python -I`, so nothing on
`PYTHONPATH` can shadow its imports.

### Secret material (hidden tests, reference → candidate)

* `validate`: `hidden.leaked` and `reference.leaked` hash-compare starter, public
  and support files against hidden tests and changed reference files.
* `export` re-checks every exported file by hash and deletes the partial bundle on
  a match (`test_export_detects_leak_and_cleans_up`). A unit test caught an early
  version of this check that compared against *any* starter content, which
  let a planted copy of the solution through. Fixed.
* `--redact-hidden` removes hidden test names, messages and raw output
  (`test_redacted_cli_report_reveals_no_hidden_test_details`).

### Grading integrity (submission → verdict)

Candidate code runs inside the pytest process (tests import it), so integrity
is defence-in-depth rather than a guarantee:

| Attack | Defence | Evidence |
|--------|---------|----------|
| Ship own `conftest.py` / pytest config / `sitecustomize.py` | intake rejects or ignores; `-c` config; `-I` harness | `test_full_repo_submission_with_tampered_tests_is_graded_on_original_tests` |
| Edit tests on disk at run time | read-only mount | `test_filesystem_outside_tmp_is_read_only` |
| Skip tests (`pytest.skip`) | skipped never counts as passed | `test_skipped_test_never_counts_as_pass` |
| Exit early / `os._exit(0)` | exit code must agree with JUnit; missing tests fail their criterion | `test_exit_*_is_integrity_error` |
| Print a forged result line | harness reaps every process, then prints the genuine line **last**; only the last line is read; extra lines are flagged | `test_forged_result_line_is_ignored` (attack verified to have reached the host) |
| Blanket monkeypatching of pytest reports | per-run **canary** test (random name) must fail with a random token | `test_blanket_pytest_tampering_is_detected_by_the_canary` |
| **Targeted** monkeypatching that spares the canary | **not defended** | `test_targeted_pytest_tampering_is_not_yet_detected` (strict xfail) |

## Residual risks and recommended mitigations

1. **Targeted in-process tampering** (above). A determined candidate who reads the
   open-source harness can forge passing results. Mitigation path: out-of-process
   test oracles, where trusted tests run in a separate process (or container) and
   exercise candidate code over IPC, so candidate code never shares an
   interpreter with the reporter. Until then, treat TaskForge verdicts as
   **screening** results and review passing submissions before high-stakes use.
2. **Shared-kernel isolation.** Containers rely on the host kernel. For untrusted
   submissions at scale, use a sandboxed runtime (gVisor `runsc`, Kata) or
   disposable VMs, and keep the Docker host separate from anything sensitive.
3. **Same-uid processes inside the container** (harness and candidate code both
   run as 65534). Candidate code can signal or write to the harness. Today this
   can only cause a failed run, not a forged pass (last-line rule + reaping).
4. **Docker socket.** Running TaskForge requires access to the Docker daemon, which
   is root-equivalent on the host. Run evaluation on a dedicated worker.
5. **Runtime image supply chain.** pytest and its dependencies are pinned by hash
   (`docker/requirements-runtime.txt`); the base image should be pinned by digest
   in production (`BASE_IMAGE=python:3.12-slim@sha256:…`).
