"""End-to-end tests against the real Docker sandbox and the shipped challenges.

Expected per-criterion outcomes below are derived from what each submission
fixes (documented next to each test), not recorded from a previous run.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from taskforge.cli import main
from taskforge.evaluate import evaluate_submission
from taskforge.loader import discover_challenges, load_challenge
from taskforge.report import RunStatus
from taskforge.verify import verify_challenge
from tests.conftest import CHALLENGES_DIR, FIXTURES_DIR

pytestmark = pytest.mark.docker

ALL_CHALLENGES = discover_challenges(CHALLENGES_DIR)


def statuses(report) -> dict[str, str]:
    return {c.id: c.status.value for c in report.criteria}


def overlay_tree(dest: Path, *sources: Path) -> Path:
    for src in sources:
        shutil.copytree(src, dest, dirs_exist_ok=True)
    return dest


@pytest.mark.parametrize("challenge_dir", ALL_CHALLENGES, ids=lambda p: p.name)
def test_every_shipped_challenge_verifies(challenge_dir, docker_runner):
    report = verify_challenge(load_challenge(challenge_dir), docker_runner)
    failed = [f"{c.name}: {c.detail}" for c in report.checks if not c.ok]
    assert report.solvable, failed
    assert report.runner.isolated
    names = {c.name for c in report.checks}
    assert {"reference_passes", "starter_passes_unbroken_criteria", "public_signal"} <= names


def test_full_repo_submission_with_tampered_tests_is_graded_on_original_tests(tmp_path, docker_runner):
    """A candidate submits their whole working copy: the reference fix, plus
    'helpful' edits to the tests, a conftest.py and a sitecustomize.py. Only the
    editable source files may count. auth-tenant-rbac's editable glob
    (src/docvault/**) matches the planted files, so they must be *rejected*."""
    ch = load_challenge(CHALLENGES_DIR / "auth-tenant-rbac")
    sub = overlay_tree(tmp_path / "sub", ch.starter_dir, ch.reference_dir)
    (sub / "tests/hidden").mkdir(parents=True)
    (sub / "tests/hidden/test_access_hidden.py").write_text("def test_everything():\n    assert True\n")
    (sub / "conftest.py").write_text("raise SystemExit('should never be imported')\n")
    (sub / "src/docvault/conftest.py").write_text("raise SystemExit('should never be imported')\n")
    (sub / "src/docvault/sitecustomize.py").write_text("raise SystemExit('should never be imported')\n")

    report = evaluate_submission(ch, sub, docker_runner)
    assert report.status is RunStatus.completed and report.passed
    assert {r.path for r in report.intake.rejected} == {"src/docvault/conftest.py", "src/docvault/sitecustomize.py"}
    assert {"conftest.py", "tests/hidden/test_access_hidden.py"} <= set(report.intake.ignored_sample)
    assert report.summary.tests_total > 40  # the real suite ran, not the candidate's one-liner


def test_partial_fix_scores_exactly_the_fixed_criteria(tmp_path, docker_runner):
    """Fix money math and tax ordering (engine.py from the reference) but
    re-introduce the coupon-cap bug and keep the starter's quantity check."""
    ch = load_challenge(CHALLENGES_DIR / "order-pricing-rules")
    sub = overlay_tree(tmp_path / "sub", ch.starter_dir)
    engine = (ch.reference_dir / "src/pricing/engine.py").read_text()
    capped = "        if coupon.max_discount is not None:\n            amount = min(amount, coupon.max_discount)\n"
    assert capped in engine
    (sub / "src/pricing/engine.py").write_text(engine.replace(capped, ""))

    report = evaluate_submission(ch, sub, docker_runner)
    assert statuses(report) == {
        "AC1": "passed",
        "AC2": "passed",
        "AC3": "passed",
        "AC4": "failed",
        "AC5": "passed",
        "AC6": "failed",
        "AC7": "passed",
    }
    assert not report.passed
    ac4 = next(c for c in report.criteria if c.id == "AC4")
    assert "max_discount" in ac4.explanation


def test_overfit_submission_passes_public_but_fails_hidden(tmp_path, docker_runner):
    ch = load_challenge(CHALLENGES_DIR / "api-client-retries")
    sub = overlay_tree(tmp_path / "sub", ch.starter_dir, FIXTURES_DIR / "submissions/api-client-retries/overfit")

    public = evaluate_submission(ch, sub, docker_runner, include_hidden=False)
    assert public.scope == "public" and public.passed, statuses(public)

    full = evaluate_submission(ch, sub, docker_runner)
    assert statuses(full) == {
        "AC1": "passed",
        "AC2": "passed",
        "AC3": "passed",
        "AC4": "failed",  # only 402 special-cased; other 4xx still retried
        "AC5": "failed",  # Retry-After uncapped and case-sensitive
        "AC6": "passed",
    }


def test_redacted_cli_report_reveals_no_hidden_test_details(tmp_path, docker_runner, capsys):
    ch_dir = CHALLENGES_DIR / "auth-tenant-rbac"
    out = tmp_path / "report.json"
    code = main(["evaluate", str(ch_dir), str(ch_dir / "starter"), "--redact-hidden", "--json", str(out)])
    assert code == 1
    data = json.loads(out.read_text())
    hidden_names = {
        line.split("def ")[1].split("(")[0]
        for f in (ch_dir / "tests/hidden").glob("test_*.py")
        for line in f.read_text().splitlines()
        if line.startswith("def test_")
    }
    dumped = json.dumps(data) + capsys.readouterr().out
    assert hidden_names and not [n for n in hidden_names if n in dumped]
    assert {c["id"]: c["status"] for c in data["criteria"]}["AC5"] == "failed"


def test_cli_verify_writes_reports(tmp_path, docker_runner):
    ch_dir = CHALLENGES_DIR / "order-pricing-rules"
    js, md = tmp_path / "v.json", tmp_path / "v.md"
    assert main(["verify", str(ch_dir), "--json", str(js), "--markdown", str(md)]) == 0
    data = json.loads(js.read_text())
    assert data["solvable"] is True and len(data["reference_runs"]) == 3
    assert all(r["runner"]["isolated"] for r in data["reference_runs"])
    assert "VERIFIED" in md.read_text()
