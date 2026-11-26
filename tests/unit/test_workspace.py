import os
import stat

import pytest

from taskforge.loader import load_challenge
from taskforge.workspace import (
    IntakeLimits,
    SubmissionRejected,
    build_workspace,
    collect_submission,
    reference_overlay,
)

EDITABLE = ["src/pkg/**"]


def make_submission(root, files):
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    return root


def test_only_editable_files_are_accepted(tmp_path):
    sub = make_submission(
        tmp_path,
        {
            "src/pkg/a.py": "A=1",
            "src/pkg/sub/b.py": "B=2",
            "tests/public/test_x.py": "def test(): pass",
            "README.md": "hi",
        },
    )
    overlay, intake = collect_submission(sub, EDITABLE)
    assert sorted(overlay) == ["src/pkg/a.py", "src/pkg/sub/b.py"]
    assert sorted(intake.ignored) == ["README.md", "tests/public/test_x.py"]
    assert intake.rejected == []


@pytest.mark.parametrize(
    "name",
    [
        "conftest.py",
        "sitecustomize.py",
        "usercustomize.py",
        "evil.pth",
        "pytest.ini",
        "pyproject.toml",
        "mod.pyc",
        "x.so",
    ],
)
def test_auto_loaded_files_rejected_even_if_editable(tmp_path, name):
    sub = make_submission(tmp_path, {f"src/pkg/{name}": "x"})
    overlay, intake = collect_submission(sub, EDITABLE)
    assert overlay == {}
    assert [r.path for r in intake.rejected] == [f"src/pkg/{name}"]


def test_symlinks_rejected(tmp_path):
    sub = make_submission(tmp_path, {"src/pkg/a.py": "A=1"})
    os.symlink("/etc/passwd", sub / "src/pkg/passwd.py")
    os.symlink("/etc", sub / "src/pkg/etc")
    overlay, intake = collect_submission(sub, EDITABLE)
    assert list(overlay) == ["src/pkg/a.py"]
    assert sorted(r.path for r in intake.rejected) == ["src/pkg/etc", "src/pkg/passwd.py"]


def test_oversized_file_rejected(tmp_path):
    sub = make_submission(tmp_path, {"src/pkg/big.py": "x" * 2000, "src/pkg/ok.py": "y"})
    overlay, intake = collect_submission(sub, EDITABLE, IntakeLimits(max_file_bytes=1000))
    assert list(overlay) == ["src/pkg/ok.py"]
    assert intake.rejected[0].path == "src/pkg/big.py"


def test_total_size_limit_rejects_whole_submission(tmp_path):
    sub = make_submission(tmp_path, {f"src/pkg/m{i}.py": "x" * 600 for i in range(5)})
    with pytest.raises(SubmissionRejected):
        collect_submission(sub, EDITABLE, IntakeLimits(max_file_bytes=1000, max_total_bytes=2000))


def test_noise_dirs_skipped(tmp_path):
    sub = make_submission(
        tmp_path, {"src/pkg/__pycache__/a.cpython-313.pyc": "x", ".git/config": "x", "src/pkg/a.py": "a"}
    )
    overlay, _ = collect_submission(sub, EDITABLE)
    assert list(overlay) == ["src/pkg/a.py"]


def test_submission_must_be_directory(tmp_path):
    f = tmp_path / "file.py"
    f.write_text("x")
    with pytest.raises(SubmissionRejected):
        collect_submission(f, EDITABLE)


def test_workspace_layout(scaffolded):
    ch = load_challenge(scaffolded)
    with build_workspace(ch, reference_overlay(ch)) as ws:
        root = ws.path
        assert (root / "src/sample_challenge/pagination.py").read_text() == (
            scaffolded / "reference/src/sample_challenge/pagination.py"
        ).read_text()
        assert (root / "tests/public/test_pagination.py").is_file()
        assert (root / "tests/hidden/test_pagination_hidden.py").is_file()
        assert ws.test_paths == ["tests/public", "tests/hidden", ".taskforge"]
        canary_file = root / ws.canary.nodeid.split("::")[0]
        assert ws.canary.token in canary_file.read_text()
        if os.name == "posix":  # Windows has no POSIX permission bits (always reports 0o777)
            mode = stat.S_IMODE(os.stat(root).st_mode)
            assert mode == 0o755  # readable by the sandbox user
    assert not root.exists()  # cleaned up


def test_public_only_workspace_has_no_hidden_tests(scaffolded):
    ch = load_challenge(scaffolded)
    with build_workspace(ch, None, include_hidden=False) as ws:
        assert not (ws.path / "tests/hidden").exists()
        assert ws.test_paths == ["tests/public", ".taskforge"]


def test_overlay_cannot_replace_tests(scaffolded, tmp_path):
    ch = load_challenge(scaffolded)
    fake = tmp_path / "t.py"
    fake.write_text("def test_pass(): pass\n")
    with pytest.raises(ValueError, match="reserved"):
        build_workspace(ch, {"tests/hidden/test_pagination_hidden.py": fake})


def test_canary_is_unique_per_workspace(scaffolded):
    ch = load_challenge(scaffolded)
    with build_workspace(ch) as a, build_workspace(ch) as b:
        assert a.canary.token != b.canary.token


def test_canary_can_be_disabled(scaffolded):
    ch = load_challenge(scaffolded)
    with build_workspace(ch, with_canary=False) as ws:
        assert ws.canary is None and ".taskforge" not in ws.test_paths
