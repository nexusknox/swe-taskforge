from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from taskforge.loader import load_challenge
from taskforge.runners import DEFAULT_IMAGE, DockerRunner, DockerUnavailable
from taskforge.scaffold import scaffold_challenge

REPO_ROOT = Path(__file__).resolve().parent.parent
CHALLENGES_DIR = REPO_ROOT / "challenges"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def scaffolded(tmp_path: Path) -> Path:
    """A fresh, valid challenge (the built-in template) in a temp directory."""
    return scaffold_challenge("sample-challenge", "Sample challenge", tmp_path)


@pytest.fixture
def load():
    return load_challenge


def _docker_runner() -> DockerRunner | None:
    image = os.environ.get("TASKFORGE_IMAGE", DEFAULT_IMAGE)
    runner = DockerRunner(image=image)
    try:
        runner.check_available()
    except (DockerUnavailable, OSError, subprocess.SubprocessError) as exc:
        if os.environ.get("TASKFORGE_REQUIRE_DOCKER") == "1":
            pytest.fail(f"TASKFORGE_REQUIRE_DOCKER=1 but Docker is unavailable: {exc}")
        return None
    return runner


@pytest.fixture(scope="session")
def docker_runner() -> DockerRunner:
    """A ready DockerRunner, or skip (fail if TASKFORGE_REQUIRE_DOCKER=1)."""
    if shutil.which("docker") is None and os.environ.get("TASKFORGE_REQUIRE_DOCKER") != "1":
        pytest.skip("docker CLI not installed")
    runner = _docker_runner()
    if runner is None:
        pytest.skip("Docker daemon or runtime image unavailable (set TASKFORGE_REQUIRE_DOCKER=1 to fail instead)")
    return runner
