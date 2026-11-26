import shutil

import pytest

from taskforge.cli import main
from taskforge.evaluate import UnsafeRunnerError, evaluate_submission
from taskforge.export import ExportLeakError, export_challenge
from taskforge.loader import load_challenge
from taskforge.runners import LocalRunner
from taskforge.scaffold import scaffold_challenge


def test_export_contains_only_candidate_material(scaffolded, tmp_path):
    out = tmp_path / "bundle"
    files = export_challenge(load_challenge(scaffolded), out)
    assert "tests/public/test_pagination.py" in files
    assert "CHALLENGE.md" in files and "pytest.ini" in files
    assert not any(f.startswith("tests/hidden") for f in files)
    assert (out / "src/sample_challenge/pagination.py").read_text() == (
        scaffolded / "starter/src/sample_challenge/pagination.py"
    ).read_text()
    md = (out / "CHALLENGE.md").read_text()
    assert "AC2" in md and "src/sample_challenge/**" in md
    assert "test_partial_last_page" not in md  # hidden test names are not revealed


def test_export_detects_leak_and_cleans_up(scaffolded, tmp_path):
    # Bypass validation: plant the reference solution inside the starter.
    shutil.copy(
        scaffolded / "reference/src/sample_challenge/pagination.py",
        scaffolded / "starter/src/sample_challenge/solution_copy.py",
    )
    out = tmp_path / "bundle"
    with pytest.raises(ExportLeakError, match="reference"):
        export_challenge(load_challenge(scaffolded), out)
    assert not out.exists()


def test_export_refuses_non_empty_dir(scaffolded, tmp_path):
    (tmp_path / "bundle").mkdir()
    (tmp_path / "bundle/x").write_text("x")
    with pytest.raises(FileExistsError):
        export_challenge(load_challenge(scaffolded), tmp_path / "bundle")


@pytest.mark.parametrize("bad_id", ["Bad", "with_underscore", "-dash", "9lives"])
def test_scaffold_rejects_bad_ids(tmp_path, bad_id):
    with pytest.raises(ValueError):
        scaffold_challenge(bad_id, "Some title", tmp_path)


def test_scaffold_refuses_to_overwrite(scaffolded):
    with pytest.raises(FileExistsError):
        scaffold_challenge("sample-challenge", "Again title", scaffolded.parent)


def test_evaluate_refuses_unisolated_runner(scaffolded):
    with pytest.raises(UnsafeRunnerError):
        evaluate_submission(load_challenge(scaffolded), scaffolded / "starter", LocalRunner())


def test_cli_validate_exit_codes(scaffolded, capsys):
    assert main(["validate", str(scaffolded)]) == 0
    (scaffolded / "tests/public/test_pagination.py").write_text("def test_orphan():\n    pass\n")
    assert main(["validate", str(scaffolded)]) == 1
    assert "tests.unmapped" in capsys.readouterr().out


def test_cli_invalid_definition_exit_code(scaffolded, capsys):
    (scaffolded / "challenge.yaml").write_text("schema_version: 1\nid: sample-challenge\n")
    assert main(["verify", str(scaffolded)]) == 2
    assert "invalid challenge definition" in capsys.readouterr().err


def test_cli_local_runner_requires_explicit_opt_in(scaffolded, capsys):
    assert main(["verify", str(scaffolded), "--runner", "local"]) == 2
    assert "--unsafe-local" in capsys.readouterr().err


def test_cli_new_then_list(tmp_path, capsys):
    assert main(["new", "fresh-one", "--title", "Fresh challenge", "--dest", str(tmp_path)]) == 0
    assert main(["list", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "fresh-one" in out and "[ok]" in out


def test_cli_export_refuses_invalid_challenge(scaffolded, tmp_path):
    (scaffolded / "tests/public/test_pagination.py").write_text("def test_orphan():\n    pass\n")
    assert main(["export", str(scaffolded), str(tmp_path / "out")]) == 1
    assert not (tmp_path / "out").exists()
