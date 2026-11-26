"""Build the candidate-facing bundle: starter + public tests + instructions.

The bundle must never contain hidden tests or the reference solution. After
copying, every exported file is hashed and compared against hidden tests and
against reference files that differ from the starter; any match aborts the
export and removes the partial output.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from .loader import Challenge
from .paths import iter_tree
from .workspace import WORKSPACE_TESTS

CANDIDATE_PYTEST_INI = """\
# Convenience config for running the public tests locally.
# The grader ignores this file and uses its own configuration.
[pytest]
pythonpath = {pythonpath}
addopts = --import-mode=importlib
python_files = test_*.py
"""


class ExportLeakError(RuntimeError):
    pass


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_tree(src: Path, dest: Path) -> None:
    for rel, path in iter_tree(src):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{src}/{rel} is not a regular file")
        if "__pycache__" in rel.split("/"):
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def render_instructions(challenge: Challenge) -> str:
    spec = challenge.spec
    lines = [
        f"# {spec.title}",
        "",
        f"**Difficulty:** {spec.difficulty.value} · **Categories:** "
        f"{', '.join(c.value for c in spec.categories)} · **Estimated time:** {spec.estimated_minutes} min",
        "",
        spec.description.strip(),
        "",
        "## Requirements",
        "",
    ]
    lines += [f"- **{r.id}.** {r.text.strip()}" for r in spec.requirements]
    if spec.constraints:
        lines += ["", "## Constraints", ""]
        lines += [f"- {c.strip()}" for c in spec.constraints]
    lines += [
        "",
        "## Acceptance criteria",
        "",
        "Your submission is graded against these criteria. The Tests column says whether a "
        "criterion is checked by the public tests in this bundle, by hidden tests that are "
        "not included, or by both (mixed).",
        "",
        "| ID | Criterion | Tests |",
        "|----|-----------|-------|",
    ]
    for c in spec.acceptance_criteria:
        lines.append(f"| {c.id} | {c.title} | {c.visibility} |")
    lines += [
        "",
        "## Files you may change",
        "",
        "Only files matching these patterns are taken from your submission; "
        "everything else (including tests) is replaced with the original:",
        "",
    ]
    lines += [f"- `{p}`" for p in spec.editable_paths]
    lines += [
        "",
        "## Running the public tests",
        "",
        "```bash",
        "python -m pytest tests/public",
        "```",
        "",
        "Python 3.11+ and pytest are required. No third-party packages are needed.",
        "",
    ]
    return "\n".join(lines)


def export_challenge(challenge: Challenge, out_dir: Path) -> list[str]:
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"{out_dir} exists and is not empty")
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        _copy_tree(challenge.starter_dir, out_dir)
        _copy_tree(challenge.public_tests_dir, out_dir / WORKSPACE_TESTS["public"])
        pythonpath = list(challenge.spec.environment.python_path)
        if challenge.support_dir is not None:
            _copy_tree(challenge.support_dir, out_dir / WORKSPACE_TESTS["support"])
            pythonpath.append(WORKSPACE_TESTS["support"])
        (out_dir / "CHALLENGE.md").write_text(render_instructions(challenge), encoding="utf-8")
        (out_dir / "pytest.ini").write_text(
            CANDIDATE_PYTEST_INI.format(pythonpath=" ".join(pythonpath)), encoding="utf-8"
        )

        starter_by_path = {rel: _sha(p) for rel, p in iter_tree(challenge.starter_dir)}
        # Empty files (e.g. __init__.py) carry no content and are skipped.
        secret: dict[str, str] = {
            _sha(p): f"hidden/{rel}" for rel, p in iter_tree(challenge.hidden_tests_dir) if p.stat().st_size
        }
        for rel, p in iter_tree(challenge.reference_dir):
            digest = _sha(p)
            # Secret = any reference file that *changes* the starter at its own path.
            if p.stat().st_size and starter_by_path.get(rel) != digest:
                secret[digest] = f"reference/{rel}"
        exported = [rel for rel, _ in iter_tree(out_dir)]
        for rel in exported:
            digest = _sha(out_dir / rel)
            if digest in secret:
                raise ExportLeakError(f"exported {rel} is identical to {secret[digest]}")
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return exported
