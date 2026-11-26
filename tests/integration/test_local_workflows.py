"""Integration tests that need no Docker (trusted author code only)."""

from __future__ import annotations

import shutil
import subprocess
import sys

from taskforge.export import export_challenge
from taskforge.loader import discover_challenges, load_challenge
from taskforge.runners import LocalRunner
from taskforge.verify import verify_challenge
from tests.conftest import CHALLENGES_DIR

ALL_CHALLENGES = discover_challenges(CHALLENGES_DIR)


def test_at_least_three_challenges_ship():
    assert {p.name for p in ALL_CHALLENGES} >= {"auth-tenant-rbac", "api-client-retries", "order-pricing-rules"}


def test_exported_bundle_is_reproducible_for_candidates(tmp_path):
    """The bundle's public tests run with plain pytest: failing on the starter,
    passing once the reference fix is applied. (Runs trusted author code locally.)"""
    ch = load_challenge(CHALLENGES_DIR / "api-client-retries")
    bundle = tmp_path / "bundle"
    export_challenge(ch, bundle)

    def run_public() -> int:
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/public"],
            cwd=bundle,
            capture_output=True,
            check=False,
        ).returncode

    assert run_public() == 1
    shutil.copytree(ch.reference_dir, bundle, dirs_exist_ok=True)
    assert run_public() == 0


def test_template_challenge_verifies_with_local_runner(scaffolded):
    """Author workflow without Docker: the explicitly-unsafe local runner on
    trusted, freshly scaffolded code."""
    report = verify_challenge(load_challenge(scaffolded), LocalRunner())
    assert report.solvable, [c for c in report.checks if not c.ok]
    assert report.runner.isolated is False
