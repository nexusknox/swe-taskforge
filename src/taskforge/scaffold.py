"""``taskforge new``: scaffold a challenge from a template."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .models import SLUG_RE

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
PLACEHOLDER_DIR = "__package__"


def available_templates() -> list[str]:
    return sorted(p.name for p in TEMPLATES_DIR.iterdir() if (p / "challenge.yaml").is_file())


def scaffold_challenge(challenge_id: str, title: str, dest_root: Path, template: str = "python-module") -> Path:
    if not re.match(SLUG_RE, challenge_id):
        raise ValueError(f"invalid challenge id {challenge_id!r}: use lowercase letters, digits and dashes")
    if template not in available_templates():
        raise ValueError(f"unknown template {template!r}; available: {', '.join(available_templates())}")
    if not (5 <= len(title) <= 120) or '"' in title or "\n" in title:
        raise ValueError("title must be 5-120 characters without double quotes or newlines")
    package = challenge_id.replace("-", "_")
    if not package.isidentifier() or package[0].isdigit():
        raise ValueError(f"challenge id {challenge_id!r} does not map to a valid Python package name")

    dest = Path(dest_root) / challenge_id
    if dest.exists():
        raise FileExistsError(f"{dest} already exists")

    src_root = TEMPLATES_DIR / template
    replacements = {"__ID__": challenge_id, "__TITLE__": title, "__PACKAGE__": package}
    created: list[Path] = []
    try:
        for src in sorted(src_root.rglob("*")):
            if src.is_dir() or "__pycache__" in src.parts:
                continue
            rel = src.relative_to(src_root).as_posix().replace(PLACEHOLDER_DIR, package)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            text = src.read_text(encoding="utf-8")
            for key, value in replacements.items():
                text = text.replace(key, value)
            target.write_text(text, encoding="utf-8")
            created.append(target)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return dest
