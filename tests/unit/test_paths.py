import os

import pytest

from taskforge.paths import UnsafePathError, glob_match, iter_tree, normalize_rel_path, safe_join, validate_glob


@pytest.mark.parametrize(
    "raw,expected",
    [("src/a.py", "src/a.py"), ("./src/./a.py", "src/a.py"), ("a", "a"), ("src/pkg/", "src/pkg")],
)
def test_normalize_accepts_relative_paths(raw, expected):
    assert normalize_rel_path(raw) == expected


@pytest.mark.parametrize("raw", ["", "  ", "/etc/passwd", "../x", "src/../../x", "a\\b", "a\x00b", ".", "./"])
def test_normalize_rejects_unsafe_paths(raw):
    with pytest.raises(UnsafePathError):
        normalize_rel_path(raw)


@pytest.mark.parametrize(
    "path,pattern,expected",
    [
        ("src/pkg/a.py", "src/**", True),
        ("src/a.py", "src/**", True),
        ("src", "src/**", False),
        ("srcx/a.py", "src/**", False),
        ("src/pkg/a.py", "src/*.py", False),  # '*' never crosses '/'
        ("src/a.py", "src/*.py", True),
        ("conftest.py", "**/conftest.py", True),
        ("a/b/conftest.py", "**/conftest.py", True),
        ("a/b/c.py", "a/**/c.py", True),
        ("a/c.py", "a/**/c.py", True),
        ("a/b/c.pyx", "a/**/c.py", False),
        ("src/a1.py", "src/a?.py", True),
        ("src/a.py", "src/a?.py", False),
        ("src/a+b.py", "src/a+b.py", True),  # regex metacharacters are literal
    ],
)
def test_glob_semantics(path, pattern, expected):
    assert glob_match(path, pattern) is expected


@pytest.mark.parametrize("pattern", ["src/**.py", "/abs/**", "../x/*", "src/[ab].py"])
def test_invalid_globs_rejected(pattern):
    with pytest.raises(UnsafePathError):
        validate_glob(pattern)


def test_safe_join_blocks_symlink_escape(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(tmp_path)
    assert safe_join(root, "a/b.py") == (root / "a/b.py").resolve()
    with pytest.raises(UnsafePathError):
        safe_join(root, "link/secret")


def test_iter_tree_reports_symlinks_without_following(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "d/f.txt").write_text("x")
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")
    os.symlink(outside, tmp_path / "dirlink")
    os.symlink(tmp_path / "d/f.txt", tmp_path / "filelink")
    rels = [rel for rel, _ in iter_tree(tmp_path)]
    assert rels == ["d/f.txt", "dirlink", "filelink"]
    assert not any("secret" in r for r in rels)
