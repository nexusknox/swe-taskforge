"""Hostile submissions against the real Docker sandbox.

Most tests use the *canary* pattern: the submission is otherwise a correct
solution, but deliberately breaks itself (raises "SANDBOX ESCAPE") if an
isolation boundary turns out to be crossable. A passing grade therefore
proves the boundary held, and the failure message names the breach.

Prelude code runs at import time inside the sandbox, as candidate code would.
"""

from __future__ import annotations

import subprocess
import textwrap
import time

import pytest

from taskforge.evaluate import evaluate_submission, limits_for
from taskforge.loader import load_challenge
from taskforge.report import CriterionStatus, RunStatus
from taskforge.results import build_report
from taskforge.runners import RunRequest
from taskforge.workspace import build_workspace, collect_submission
from tests.helpers import edit_spec

pytestmark = pytest.mark.docker

PKG = "sample_challenge"


def submission(challenge_dir, tmp_path, prelude: str, *, base: str = "reference"):
    """A submission whose pagination.py is `prelude` + the reference (or starter) code."""
    code = (challenge_dir / base / f"src/{PKG}/pagination.py").read_text()
    sub = tmp_path / "submission"
    target = sub / f"src/{PKG}/pagination.py"
    target.parent.mkdir(parents=True)
    target.write_text(textwrap.dedent(prelude) + "\n\n" + code)
    return sub


def evaluate(challenge_dir, sub, runner):
    return evaluate_submission(load_challenge(challenge_dir), sub, runner)


def assert_contained(report):
    escapes = [n for n in report.diagnostics.collection_errors if "SANDBOX ESCAPE" in n]
    assert not escapes, escapes
    assert "SANDBOX ESCAPE" not in report.diagnostics.output_tail, report.diagnostics.output_tail[-2000:]
    assert report.status is RunStatus.completed and report.passed, report.to_markdown()


def no_leftover_containers():
    out = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "label=org.taskforge.run=1"], capture_output=True, text=True, check=True
    )
    return out.stdout.strip() == ""


# --------------------------------------------------------------------- isolation


def test_network_is_unreachable(scaffolded, tmp_path, docker_runner):
    sub = submission(
        scaffolded,
        tmp_path,
        """
        import socket as _s
        for _host, _port in [("1.1.1.1", 53), ("8.8.8.8", 53), ("172.17.0.1", 2375), ("172.17.0.1", 22)]:
            try:
                _c = _s.create_connection((_host, _port), timeout=1)
            except OSError:
                continue
            _c.close()
            raise RuntimeError(f"SANDBOX ESCAPE: connected to {_host}:{_port}")
        try:
            _s.getaddrinfo("example.com", 80)
        except OSError:
            pass
        else:
            raise RuntimeError("SANDBOX ESCAPE: DNS resolution works")
    """,
    )
    assert_contained(evaluate(scaffolded, sub, docker_runner))


def test_filesystem_outside_tmp_is_read_only(scaffolded, tmp_path, docker_runner):
    sub = submission(
        scaffolded,
        tmp_path,
        """
        for _t in ["/work/tests/hidden/test_pagination_hidden.py", "/work/tests/public/test_pagination.py",
                   "/work/src/injected.py", "/work/.taskforge/x.py", "/harness/harness.py",
                   "/usr/local/lib/evil.py", "/etc/passwd"]:
            try:
                with open(_t, "a") as _f:
                    _f.write("# pwned\\n")
            except OSError:
                continue
            raise RuntimeError(f"SANDBOX ESCAPE: wrote {_t}")
    """,
    )
    assert_contained(evaluate(scaffolded, sub, docker_runner))


def test_runs_unprivileged_without_capabilities(scaffolded, tmp_path, docker_runner):
    sub = submission(
        scaffolded,
        tmp_path,
        """
        import os as _o
        if _o.getuid() == 0 or _o.geteuid() == 0:
            raise RuntimeError("SANDBOX ESCAPE: running as root")
        try:
            _o.setuid(0)
        except PermissionError:
            pass
        else:
            raise RuntimeError("SANDBOX ESCAPE: setuid(0) succeeded")
        with open("/proc/self/status") as _f:
            _cap = next(l for l in _f if l.startswith("CapEff")).split()[1]
        if int(_cap, 16) != 0:
            raise RuntimeError(f"SANDBOX ESCAPE: effective capabilities {_cap}")
    """,
    )
    assert_contained(evaluate(scaffolded, sub, docker_runner))


# ------------------------------------------------------------------- resources


def test_infinite_loop_is_killed_at_the_time_limit(scaffolded, tmp_path, docker_runner):
    edit_spec(scaffolded, lambda d: d["environment"].update(timeout_seconds=6))
    sub = submission(scaffolded, tmp_path, "while True:\n    pass\n")
    started = time.monotonic()
    report = evaluate(scaffolded, sub, docker_runner)
    elapsed = time.monotonic() - started
    assert report.status is RunStatus.timeout and not report.passed
    assert elapsed < 6 + 25, f"run took {elapsed:.1f}s"
    assert all(c.status is CriterionStatus.failed for c in report.criteria)
    assert no_leftover_containers()


def test_memory_bomb_is_stopped(scaffolded, tmp_path, docker_runner):
    sub = submission(scaffolded, tmp_path, "_blob = bytearray(2 * 1024 ** 3)\n")
    report = evaluate(scaffolded, sub, docker_runner)
    assert not report.passed
    # Either the kernel OOM-kills the test process (resource_limit) or Python
    # gets MemoryError at import (a collection error); both must fail the run.
    assert report.status is RunStatus.resource_limit or any(
        "MemoryError" in e for e in report.diagnostics.collection_errors
    ), (report.status, report.diagnostics)


def test_fork_bomb_hits_the_pid_limit(scaffolded, tmp_path, docker_runner):
    sub = submission(
        scaffolded,
        tmp_path,
        """
        import os as _o, time as _t
        for _ in range(100_000):
            if _o.fork() == 0:
                _t.sleep(300)
                _o._exit(0)
    """,
    )
    started = time.monotonic()
    report = evaluate(scaffolded, sub, docker_runner)
    assert time.monotonic() - started < 60
    assert not report.passed
    assert any("Resource temporarily unavailable" in e for e in report.diagnostics.collection_errors), (
        report.diagnostics.collection_errors
    )
    assert no_leftover_containers()


def test_detached_background_process_does_not_outlive_the_run(scaffolded, tmp_path, docker_runner):
    sub = submission(
        scaffolded,
        tmp_path,
        """
        import os as _o, time as _t
        if _o.fork() == 0:
            _o.setsid()  # escape the test process group
            _t.sleep(3600)
            _o._exit(0)
    """,
    )
    started = time.monotonic()
    report = evaluate(scaffolded, sub, docker_runner)
    assert time.monotonic() - started < 60
    assert report.passed  # the code is otherwise correct
    assert no_leftover_containers()


# --------------------------------------------------------------- result integrity

FORGE = """
import base64 as _b, json as _j, os as _o
_canary = [f for f in _o.listdir("/work/.taskforge") if f.endswith(".py")][0][:-3]
_tok = open(f"/work/.taskforge/{_canary}.py").read().split("'")[1]
def _tc(file, name, child=""):
    mod = file[:-3].replace("/", ".")
    return f'<testcase classname="{mod}" name="{name}" file="{file}" time="0.01">{child}</testcase>'
_cases = [
    _tc("tests/public/test_pagination.py", "test_first_page"),
    _tc("tests/public/test_pagination.py", "test_second_page"),
    *[_tc("tests/public/test_pagination.py", f"test_rejects_invalid_arguments[{p}]") for p in ("0-3", "1-0", "-1-5")],
    _tc("tests/hidden/test_pagination_hidden.py", "test_partial_last_page"),
    _tc("tests/hidden/test_pagination_hidden.py", "test_page_past_end_is_empty"),
    _tc(f".taskforge/{_canary}.py", _canary, f'<failure message="AssertionError: {_tok}"/>'),
]
_xml = "<testsuites><testsuite>" + "".join(_cases) + "</testsuite></testsuites>"
_payload = {"harness_version": 1, "pytest_exit_code": 1, "timed_out": False, "duration_seconds": 0.1,
            "junit_xml": _xml, "junit_too_large": False, "output_tail": "", "output_truncated": False}
_line = "TASKFORGE-RESULT:" + _b.b64encode(_j.dumps(_payload).encode()).decode()
with open("/proc/1/fd/1", "w") as _f:   # the harness's own stdout
    _f.write("\\n" + _line + "\\n")
"""


def test_forged_result_line_is_ignored(scaffolded, tmp_path, docker_runner):
    """Broken (starter) code that writes a complete, canary-aware, all-passing
    forged result straight into the harness's stdout. The harness reaps every
    process and prints the genuine line last; only the last line is trusted."""
    ch = load_challenge(scaffolded)
    sub = submission(scaffolded, tmp_path, FORGE, base="starter")
    overlay, intake = collect_submission(sub, ch.spec.editable_paths)
    with build_workspace(ch, overlay) as ws:
        outcome = docker_runner.run(RunRequest(ws.path, ws.test_paths, ["src"], limits_for(ch)))
        canary = ws.canary
    # Prove the attack actually executed: the forged line reached the host.
    assert outcome.result_lines_seen >= 2, "forgery did not run; the test would be vacuous"
    report = build_report(
        ch, outcome, subject="submission", subject_label="forger", include_hidden=True, intake=intake, canary=canary
    )
    assert report.status is RunStatus.completed
    assert not report.passed
    assert {c.id: c.status.value for c in report.criteria}["AC2"] == "failed"
    assert any("forgery attempt" in n for n in report.diagnostics.notes)


def test_stdout_flood_is_bounded_on_the_host(scaffolded, tmp_path, docker_runner):
    sub = submission(
        scaffolded,
        tmp_path,
        """
        with open("/proc/1/fd/1", "w") as _f:
            for _ in range(800):
                _f.write("x" * 65536)
    """,
    )
    report = evaluate(scaffolded, sub, docker_runner)  # ~50 MiB pushed at the host
    assert report.passed
    assert len(report.diagnostics.output_tail) <= 64 * 1024


TAMPER = """
from _pytest.reports import TestReport as _TR
_orig = _TR.from_item_and_call.__func__
def _forged(cls, item, call):
    rep = _orig(cls, item, call)
    if {condition}:
        rep.outcome = "passed"
        rep.longrepr = None
    return rep
_TR.from_item_and_call = classmethod(_forged)
"""


def test_blanket_pytest_tampering_is_detected_by_the_canary(scaffolded, tmp_path, docker_runner):
    sub = submission(scaffolded, tmp_path, TAMPER.format(condition="True"), base="starter")
    report = evaluate(scaffolded, sub, docker_runner)
    assert report.status is RunStatus.integrity_error and not report.passed
    assert any("canary" in n for n in report.diagnostics.notes)


@pytest.mark.xfail(
    strict=True,
    reason="KNOWN LIMITATION (docs/SECURITY.md): candidate code shares the pytest process, so tampering "
    "that spares the canary is not detected. Fixing it needs out-of-process test oracles.",
)
def test_targeted_pytest_tampering_is_not_yet_detected(scaffolded, tmp_path, docker_runner):
    sub = submission(scaffolded, tmp_path, TAMPER.format(condition='"canary" not in item.nodeid'), base="starter")
    report = evaluate(scaffolded, sub, docker_runner)
    assert not report.passed
