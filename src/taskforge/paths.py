"""Path safety helpers and a small, well-defined glob dialect.

Challenge definitions and submissions reference files by *relative POSIX paths*.
Every such path passes through :func:`normalize_rel_path` so that absolute
paths, ``..`` traversal, backslashes and NUL bytes are rejected before any
filesystem access happens.

Glob dialect (used for ``editable_paths``):

* ``*``  matches any run of characters within one path segment (not ``/``)
* ``?``  matches exactly one character within one segment
* ``**`` as a *whole segment* matches zero or more directories; as the final
  segment it matches everything below that directory.

We implement this ourselves instead of using :mod:`fnmatch` (where ``*``
crosses ``/``) or ``PurePath.full_match`` (Python 3.13+ only), because the
exact semantics matter: they decide which files a candidate may change.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path, PurePosixPath


class UnsafePathError(ValueError):
    """Raised when a path could escape its intended root."""


def normalize_rel_path(value: str) -> str:
    """Validate and normalise a relative POSIX path.

    >>> normalize_rel_path("src/./pkg/mod.py")
    'src/pkg/mod.py'
    """
    if not isinstance(value, str) or not value.strip():
        raise UnsafePathError("path must be a non-empty string")
    if "\x00" in value:
        raise UnsafePathError("path must not contain NUL bytes")
    if "\\" in value:
        raise UnsafePathError(f"path must use '/' separators: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute():
        raise UnsafePathError(f"path must be relative: {value!r}")
    if any(part == ".." for part in path.parts):
        raise UnsafePathError(f"path must not contain '..': {value!r}")
    normalised = path.as_posix()
    if normalised in ("", "."):
        raise UnsafePathError(f"path must name a file or directory: {value!r}")
    return normalised


def validate_glob(pattern: str) -> str:
    """Validate an editable-path glob and return it normalised."""
    normalised = normalize_rel_path(pattern)
    for segment in normalised.split("/"):
        if "**" in segment and segment != "**":
            raise UnsafePathError(f"'**' must be a whole path segment: {pattern!r}")
        if "[" in segment or "]" in segment:
            raise UnsafePathError(f"character classes are not supported: {pattern!r}")
    return normalised


def _translate_segment(segment: str) -> str:
    out = []
    for ch in segment:
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


@lru_cache(maxsize=512)
def compile_glob(pattern: str) -> re.Pattern[str]:
    segments = validate_glob(pattern).split("/")
    regex = []
    for index, segment in enumerate(segments):
        last = index == len(segments) - 1
        if segment == "**":
            regex.append(".+" if last else "(?:[^/]+/)*")
        else:
            regex.append(_translate_segment(segment) + ("" if last else "/"))
    return re.compile("".join(regex) + r"\Z", re.DOTALL)


def glob_match(path: str, pattern: str) -> bool:
    return compile_glob(pattern).match(path) is not None


def matches_any(path: str, patterns: Iterable[str]) -> bool:
    return any(glob_match(path, p) for p in patterns)


def safe_join(root: Path, rel: str) -> Path:
    """Join ``rel`` under ``root`` and guarantee the result stays inside it."""
    candidate = (root / normalize_rel_path(rel)).resolve()
    root_resolved = root.resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise UnsafePathError(f"{rel!r} escapes {root}")
    return candidate


def iter_tree(root: Path) -> list[tuple[str, Path]]:
    """List every entry below ``root`` as (relative posix path, path).

    Symlinks are *returned, not followed*, so callers can reject them.
    Directories are not returned, only non-directory entries.
    """
    entries: list[tuple[str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        # Symlinked directories appear in dirnames but are never descended into;
        # surface them as entries so callers can reject them explicitly.
        names = filenames + [d for d in dirnames if (base / d).is_symlink()]
        for name in names:
            path = base / name
            entries.append((path.relative_to(root).as_posix(), path))
    entries.sort()
    return entries
