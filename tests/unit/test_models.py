import copy

import pytest
from pydantic import ValidationError

from taskforge.models import ChallengeSpec, TestRef

BASE = {
    "schema_version": 1,
    "id": "demo",
    "title": "Demo challenge",
    "version": "1.0.0",
    "difficulty": "beginner",
    "categories": ["debugging"],
    "estimated_minutes": 10,
    "summary": "A short summary.",
    "description": "A description that is long enough to satisfy the minimum length rule.",
    "requirements": [{"id": "R1", "text": "Does the thing correctly."}],
    "editable_paths": ["src/**"],
    "acceptance_criteria": [
        {
            "id": "AC1",
            "title": "Thing works",
            "description": "The thing works as described.",
            "requirements": ["R1"],
            "tests": ["public/test_a.py::test_one", "hidden/test_b.py::TestX::test_two"],
        }
    ],
    "verification": {"expected_starter_failures": [{"criterion": "AC1"}]},
}


def spec(**changes):
    data = copy.deepcopy(BASE)
    data.update(changes)
    return data


def errors_of(data) -> str:
    with pytest.raises(ValidationError) as info:
        ChallengeSpec.model_validate(data)
    return str(info.value)


def test_valid_spec_and_defaults():
    s = ChallengeSpec.model_validate(BASE)
    assert s.environment.timeout_seconds == 60
    assert s.environment.python_path == ["src"]
    assert s.layout.hidden_tests == "tests/hidden"
    assert s.acceptance_criteria[0].visibility == "mixed"
    assert s.expected_failure_ids == {"AC1"}


def test_unknown_fields_are_errors():
    assert "Extra inputs are not permitted" in errors_of(spec(timeout=5))


@pytest.mark.parametrize(
    "ref",
    [
        "public/test_a.py",  # no node
        "secret/test_a.py::test_x",  # bad suite
        "public/helper.py::test_x",  # not test_*.py
        "public/test_a.py::helper",  # not a test function
        "public/test_a.py::Helper::test_x",  # class must start with Test
        "public/../test_a.py::test_x",  # traversal
    ],
)
def test_bad_test_refs(ref):
    with pytest.raises(ValueError):
        TestRef.parse(ref)


def test_test_ref_nodeids():
    ref = TestRef.parse("hidden/sub/test_b.py::TestX::test_two")
    assert ref.nodeid == "tests/hidden/sub/test_b.py::TestX::test_two"
    assert str(ref) == "hidden/sub/test_b.py::TestX::test_two"


def test_requirement_must_be_covered():
    data = spec(requirements=[{"id": "R1", "text": "Does the thing."}, {"id": "R2", "text": "Does more things."}])
    assert "not covered" in errors_of(data)


def test_test_mapped_to_two_criteria_rejected():
    data = copy.deepcopy(BASE)
    second = copy.deepcopy(data["acceptance_criteria"][0])
    second["id"] = "AC2"
    data["acceptance_criteria"].append(second)
    assert "more than one criterion" in errors_of(data)


def test_public_test_required():
    data = copy.deepcopy(BASE)
    data["acceptance_criteria"][0]["tests"] = ["hidden/test_b.py::test_two"]
    assert "public test is required" in errors_of(data)


def test_expected_failure_must_reference_known_criterion():
    data = spec(verification={"expected_starter_failures": [{"criterion": "AC9"}]})
    assert "unknown criteria" in errors_of(data)


def test_message_pattern_must_compile():
    data = spec(verification={"expected_starter_failures": [{"criterion": "AC1", "message_pattern": "(unclosed"}]})
    assert "invalid regex" in errors_of(data)


@pytest.mark.parametrize(
    "field,value",
    [
        ("editable_paths", ["../outside/**"]),
        ("editable_paths", ["/abs/**"]),
        ("layout", {"starter": "../../etc"}),
        ("environment", {"python_path": ["/usr/lib"]}),
    ],
)
def test_paths_in_spec_are_confined(field, value):
    errors_of(spec(**{field: value}))


@pytest.mark.parametrize(
    "field,value",
    [
        ("environment", {"timeout_seconds": 1}),
        ("environment", {"memory_mb": 100000}),
        ("environment", {"pids_limit": 5}),
        ("id", "Bad_ID"),
        ("version", "1.0"),
        ("difficulty", "trivial"),
        ("categories", ["blockchain"]),
    ],
)
def test_field_constraints(field, value):
    errors_of(spec(**{field: value}))


def test_layout_dirs_distinct():
    assert "distinct" in errors_of(spec(layout={"public_tests": "tests", "hidden_tests": "tests"}))
