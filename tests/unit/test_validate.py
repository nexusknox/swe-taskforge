import os
import shutil

from taskforge.loader import load_challenge
from taskforge.validate import discover_test_nodes, validate_challenge
from tests.helpers import edit_spec


def codes(challenge_dir):
    result = validate_challenge(load_challenge(challenge_dir))
    return {i.code for i in result.issues}, result


def test_template_is_valid(scaffolded):
    found, result = codes(scaffolded)
    assert result.ok, result.issues
    assert found == set()


def test_discover_test_nodes():
    src = """
def test_a(): pass
def helper(): pass
async def test_async(): pass
class TestK:
    def test_m(self): pass
    def other(self): pass
class TestWithInit:
    def __init__(self): pass
    def test_never(self): pass
class Helper:
    def test_no(self): pass
"""
    assert discover_test_nodes(src) == {"test_a", "test_async", "TestK::test_m"}


def test_unmapped_test_is_an_error(scaffolded):
    with open(scaffolded / "tests/public/test_pagination.py", "a") as fh:
        fh.write("\n\ndef test_extra():\n    assert True\n")
    found, result = codes(scaffolded)
    assert "tests.unmapped" in found and not result.ok


def test_reference_to_missing_test(scaffolded):
    edit_spec(scaffolded, lambda d: d["acceptance_criteria"][0]["tests"].append("public/test_pagination.py::test_nope"))
    found, _ = codes(scaffolded)
    assert "criteria.unknown_test" in found


def test_reference_to_missing_file(scaffolded):
    edit_spec(scaffolded, lambda d: d["acceptance_criteria"][0]["tests"].append("hidden/test_missing.py::test_x"))
    found, _ = codes(scaffolded)
    assert "criteria.unknown_test_file" in found


def test_reference_outside_editable_paths_is_unsolvable(scaffolded):
    target = scaffolded / "reference/setup_helpers.py"
    target.write_text("X = 1\n")
    found, _ = codes(scaffolded)
    assert "reference.not_editable" in found


def test_reference_identical_to_starter(scaffolded):
    shutil.copy(
        scaffolded / "starter/src/sample_challenge/pagination.py",
        scaffolded / "reference/src/sample_challenge/pagination.py",
    )
    found, _ = codes(scaffolded)
    assert "reference.identical" in found


def test_hidden_test_leaked_into_starter(scaffolded):
    shutil.copy(scaffolded / "tests/hidden/test_pagination_hidden.py", scaffolded / "starter/notes.py")
    found, _ = codes(scaffolded)
    assert "hidden.leaked" in found


def test_symlinks_rejected(scaffolded):
    os.symlink("/etc/passwd", scaffolded / "starter/passwd")
    found, _ = codes(scaffolded)
    assert "tree.symlink" in found


def test_syntax_errors_reported(scaffolded):
    (scaffolded / "reference/src/sample_challenge/pagination.py").write_text("def broken(:\n")
    found, _ = codes(scaffolded)
    assert "source.syntax" in found


def test_starter_may_not_use_reserved_paths(scaffolded):
    (scaffolded / "starter/tests/hidden").mkdir(parents=True)
    (scaffolded / "starter/tests/hidden/x.py").write_text("y = 2\n")
    found, _ = codes(scaffolded)
    assert "starter.reserved_path" in found


def test_reference_cannot_ship_forbidden_names(scaffolded):
    (scaffolded / "reference/src/sample_challenge/conftest.py").write_text("x = 1\n")
    found, _ = codes(scaffolded)
    assert "reference.forbidden_name" in found


def test_unused_editable_pattern_warns(scaffolded):
    edit_spec(scaffolded, lambda d: d["editable_paths"].append("lib/**"))
    found, result = codes(scaffolded)
    assert "editable.unused" in found and result.ok


def test_reference_solution_leaked_into_starter(scaffolded):
    shutil.copy(
        scaffolded / "reference/src/sample_challenge/pagination.py",
        scaffolded / "starter/src/sample_challenge/solution_copy.py",
    )
    found, _ = codes(scaffolded)
    assert "reference.leaked" in found
