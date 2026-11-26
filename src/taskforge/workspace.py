"""Assemble the directory a test run executes in.

Layout of an assembled workspace (mounted read-only at ``/work`` in Docker)::

    <starter files>                 # always from the challenge, never the submission
    <editable files>                # overlaid from the reference or a submission
    tests/public/...                # from the challenge
    tests/hidden/...                # from the challenge (omitted for public-only runs)
    tests/support/...               # optional shared fakes/helpers

Submission intake rules (enforced here, documented in docs/SECURITY.md):

* Only files matching ``editable_paths`` are taken from a submission; anything
  else (including the candidate's own copy of the tests) is ignored.
* Symlinks, special files, oversized files and files Python or pytest would
  auto-load (``conftest.py``, ``sitecustomize.py``, ``*.pth``, pytest config
  files) are rejected even if they match ``editable_paths``.
* Overlay semantics: a submission can add or replace editable files but cannot
  delete starter files.
"""

from __future__ import annotations

import os
import secrets
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .loader import Challenge
from .paths import iter_tree, matches_any, normalize_rel_path, safe_join

WORKSPACE_TESTS = {"public": "tests/public", "hidden": "tests/hidden", "support": "tests/support"}
RESERVED_WORKSPACE_PREFIXES = (*WORKSPACE_TESTS.values(), ".taskforge")

FORBIDDEN_BASENAMES = frozenset(
    {
        "conftest.py",  # pytest auto-loads these as plugins
        "pytest.ini",
        "tox.ini",
        "setup.cfg",
        "pyproject.toml",
        "sitecustomize.py",  # the interpreter auto-imports these from sys.path
        "usercustomize.py",
    }
)
FORBIDDEN_SUFFIXES = (".pth", ".pyc", ".pyo", ".so", ".pyd")
SKIPPED_DIRS = frozenset({".git", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules"})


@dataclass(frozen=True)
class IntakeLimits:
    max_file_bytes: int = 512 * 1024
    max_total_bytes: int = 8 * 1024 * 1024
    max_accepted_files: int = 500
    max_scanned_entries: int = 20_000


class SubmissionRejected(Exception):
    """The submission as a whole cannot be evaluated (e.g. far too large)."""


@dataclass(frozen=True)
class RejectedFile:
    path: str
    reason: str


@dataclass
class Intake:
    accepted: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    rejected: list[RejectedFile] = field(default_factory=list)


def is_forbidden_submission_name(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name in FORBIDDEN_BASENAMES or name.endswith(FORBIDDEN_SUFFIXES)


def collect_submission(
    src: Path, editable_paths: list[str], limits: IntakeLimits | None = None
) -> tuple[dict[str, Path], Intake]:
    """Select the files of a submission directory that may enter a workspace."""
    limits = limits or IntakeLimits()
    src = Path(src)
    if src.is_symlink() or not src.is_dir():
        raise SubmissionRejected(f"submission must be a directory: {src}")

    intake = Intake()
    selected: dict[str, Path] = {}
    total = 0
    scanned = 0

    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        base = Path(dirpath)
        # Prune well-known noise directories; symlinked dirs are reported below.
        dirnames[:] = sorted(d for d in dirnames if d not in SKIPPED_DIRS)
        for name in sorted(filenames + [d for d in dirnames if (base / d).is_symlink()]):
            scanned += 1
            if scanned > limits.max_scanned_entries:
                raise SubmissionRejected(f"submission has more than {limits.max_scanned_entries} entries")
            path = base / name
            rel = path.relative_to(src).as_posix()
            try:
                normalize_rel_path(rel)
            except ValueError:
                intake.rejected.append(RejectedFile(rel, "unsafe path"))
                continue
            if not matches_any(rel, editable_paths):
                intake.ignored.append(rel)
                continue
            if path.is_symlink():
                intake.rejected.append(RejectedFile(rel, "symlinks are not accepted"))
                continue
            if not path.is_file():
                intake.rejected.append(RejectedFile(rel, "not a regular file"))
                continue
            if is_forbidden_submission_name(rel):
                intake.rejected.append(
                    RejectedFile(rel, "file type is auto-loaded by Python/pytest and never accepted")
                )
                continue
            size = path.stat().st_size
            if size > limits.max_file_bytes:
                intake.rejected.append(RejectedFile(rel, f"file exceeds {limits.max_file_bytes} bytes"))
                continue
            if total + size > limits.max_total_bytes:
                raise SubmissionRejected(f"accepted files exceed {limits.max_total_bytes} bytes in total")
            if len(selected) >= limits.max_accepted_files:
                raise SubmissionRejected(f"more than {limits.max_accepted_files} editable files")
            total += size
            selected[rel] = path
            intake.accepted.append(rel)
        dirnames[:] = [d for d in dirnames if not (base / d).is_symlink()]

    return selected, intake


def reference_overlay(challenge: Challenge) -> dict[str, Path]:
    """The reference solution as an overlay (trusted author content)."""
    overlay = {}
    for rel, path in iter_tree(challenge.reference_dir):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"reference/{rel} is not a regular file")
        overlay[rel] = path
    return overlay


def _copy_file(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    # copyfile writes a fresh regular file; never preserves links or modes.
    shutil.copyfile(src, dest, follow_symlinks=False)
    dest.chmod(0o644)


def _copy_tree(src: Path, dest: Path) -> None:
    for rel, path in iter_tree(src):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{src}/{rel} is not a regular file")
        if "__pycache__" in rel.split("/") or rel.endswith(".pyc"):
            continue
        _copy_file(path, safe_join(dest, rel))


CANARY_DIR = ".taskforge"


@dataclass(frozen=True)
class Canary:
    """A per-run test that MUST fail with ``token`` in its message.

    If the report says it passed (or it vanished), something rewrote test
    outcomes inside the sandbox, e.g. candidate code monkeypatching pytest's
    reporting. This detects *blanket* tampering; see docs/SECURITY.md for the
    residual risk of targeted tampering.
    """

    nodeid: str
    token: str


def _write_canary(root: Path) -> Canary:
    nonce = secrets.token_hex(8)
    token = f"taskforge-canary-{nonce}"
    name = f"test_canary_{nonce}"
    target = root / CANARY_DIR / f"{name}.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"def {name}():\n    raise AssertionError({token!r})\n", encoding="utf-8")
    target.chmod(0o644)
    return Canary(nodeid=f"{CANARY_DIR}/{name}.py::{name}", token=token)


class Workspace:
    """A temporary, assembled run directory. Use as a context manager."""

    def __init__(self, path: Path, test_paths: list[str], canary: Canary | None = None):
        self.path = path
        self.test_paths = test_paths
        self.canary = canary

    def cleanup(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)

    def __enter__(self) -> Workspace:
        return self

    def __exit__(self, *exc: object) -> None:
        self.cleanup()


def build_workspace(
    challenge: Challenge,
    overlay: dict[str, Path] | None = None,
    *,
    include_hidden: bool = True,
    with_canary: bool = True,
    parent_dir: Path | None = None,
) -> Workspace:
    path = Path(tempfile.mkdtemp(prefix=f"taskforge-{challenge.spec.id}-", dir=parent_dir))
    try:
        _copy_tree(challenge.starter_dir, path)
        for rel, src in (overlay or {}).items():
            if any(rel == p or rel.startswith(p + "/") for p in RESERVED_WORKSPACE_PREFIXES):
                raise ValueError(f"overlay file {rel} targets a reserved path")
            _copy_file(src, safe_join(path, rel))

        _copy_tree(challenge.public_tests_dir, path / WORKSPACE_TESTS["public"])
        test_paths = [WORKSPACE_TESTS["public"]]
        if include_hidden:
            _copy_tree(challenge.hidden_tests_dir, path / WORKSPACE_TESTS["hidden"])
            test_paths.append(WORKSPACE_TESTS["hidden"])
        if challenge.support_dir is not None:
            _copy_tree(challenge.support_dir, path / WORKSPACE_TESTS["support"])
        canary = _write_canary(path) if with_canary else None
        if canary is not None:
            test_paths.append(CANARY_DIR)

        # The sandbox user (uid 65534) must be able to read, never write; the
        # directory is additionally mounted read-only into the container.
        for dirpath, dirnames, _ in os.walk(path):
            os.chmod(dirpath, 0o755)  # noqa: S103
            for d in dirnames:
                os.chmod(os.path.join(dirpath, d), 0o755)  # noqa: S103
    except BaseException:
        shutil.rmtree(path, ignore_errors=True)
        raise
    return Workspace(path, test_paths, canary)
