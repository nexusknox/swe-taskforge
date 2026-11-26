import subprocess
import sys
import textwrap

import pytest

from taskforge.harness import HARNESS_CONFIG
from taskforge.loader import load_challenge
from taskforge.report import CaseOutcome, CriterionStatus, RunStatus
from taskforge.results import JUnitError, build_report, nodeid_for, parse_junit
from taskforge.runners.base import HarnessPayload, RunOutcome
from taskforge.workspace import Canary

PUB = "tests/public/test_pagination.py"
HID = "tests/hidden/test_pagination_hidden.py"


def junit(*cases: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">'
        + "".join(cases)
        + "</testsuite></testsuites>"
    )


def case(file, name, child="", classname=None):
    module = file[:-3].replace("/", ".") if classname is None else classname
    return f'<testcase classname="{module}" name="{name}" file="{file}" time="0.01">{child}</testcase>'


FAIL = '<failure message="AssertionError: page 2 must start right after page 1 ends">trace</failure>'
ALL_PASS = [
    case(PUB, "test_first_page"),
    case(PUB, "test_second_page"),
    *[case(PUB, f"test_rejects_invalid_arguments[{p}]") for p in ("0-3", "1-0", "-1-5")],
    case(HID, "test_partial_last_page"),
    case(HID, "test_page_past_end_is_empty"),
]


def outcome(xml: str | None, exit_code: int = 0, **kw) -> RunOutcome:
    payload = HarnessPayload(
        pytest_exit_code=exit_code,
        timed_out=kw.pop("timed_out", False),
        duration_seconds=0.5,
        junit_xml=xml,
        junit_too_large=kw.pop("junit_too_large", False),
        output_tail="",
        output_truncated=False,
    )
    return RunOutcome(runner="docker", isolated=True, image="img", payload=kw.pop("payload", payload), **kw)


@pytest.fixture
def challenge(scaffolded):
    return load_challenge(scaffolded)


def report(challenge, out, include_hidden=True, canary=None):
    return build_report(
        challenge, out, subject="submission", subject_label="x", include_hidden=include_hidden, canary=canary
    )


CANARY = Canary(nodeid=".taskforge/test_canary_abc.py::test_canary_abc", token="taskforge-canary-abc")


def canary_case(child):
    return case(".taskforge/test_canary_abc.py", "test_canary_abc", child, classname=".taskforge.test_canary_abc")


def test_nodeid_reconstruction():
    assert (
        nodeid_for("tests.public.test_a", "test_x[1]", "tests/public/test_a.py") == "tests/public/test_a.py::test_x[1]"
    )
    assert (
        nodeid_for("tests.public.test_a.TestK", "test_m", "tests/public/test_a.py")
        == "tests/public/test_a.py::TestK::test_m"
    )


def test_parse_junit_from_real_pytest(tmp_path):
    """Guards against JUnit format drift: produce XML with the real harness config."""
    t = tmp_path / "tests/public"
    t.mkdir(parents=True)
    (t / "test_s.py").write_text(
        textwrap.dedent(
            """
            import pytest
            def test_ok(): pass
            def test_bad(): assert 1 == 2, "nope"
            @pytest.mark.parametrize("x", [1, 2])
            def test_p(x): assert x == 1
            class TestK:
                def test_m(self): pass
            def test_s(): pytest.skip("why")
            """
        )
    )
    (t / "test_broken.py").write_text("import does_not_exist\n")
    xml_path = tmp_path / "j.xml"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(HARNESS_CONFIG),
            "--rootdir",
            str(tmp_path),
            "-p",
            "no:cacheprovider",
            "--import-mode=importlib",
            "--continue-on-collection-errors",
            f"--junitxml={xml_path}",
            "-q",
            "tests/public",
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )
    parsed = parse_junit(xml_path.read_text())
    got = {k: v.outcome for k, v in parsed.cases.items()}
    assert got == {
        "tests/public/test_s.py::test_ok": CaseOutcome.passed,
        "tests/public/test_s.py::test_bad": CaseOutcome.failed,
        "tests/public/test_s.py::test_p[1]": CaseOutcome.passed,
        "tests/public/test_s.py::test_p[2]": CaseOutcome.failed,
        "tests/public/test_s.py::TestK::test_m": CaseOutcome.passed,
        "tests/public/test_s.py::test_s": CaseOutcome.skipped,
    }
    assert len(parsed.collection_errors) == 1 and "does_not_exist" in parsed.collection_errors[0]


def test_windows_style_file_paths_are_normalised():
    """Regression: on Windows, pytest's JUnit `file` attribute uses backslashes,
    so no result matched its test node id (found running the suite on Windows)."""
    xml = junit(
        '<testcase classname="tests.public.test_a.TestK" name="test_m" file="tests\\public\\test_a.py"/>',
        '<testcase classname="" name="tests.hidden.test_b" file="tests\\hidden\\test_b.py">'
        '<error message="collection failure">ImportError: x</error></testcase>',
    )
    parsed = parse_junit(xml)
    assert list(parsed.cases) == ["tests/public/test_a.py::TestK::test_m"]
    assert parsed.collection_errors[0].startswith("tests/hidden/test_b.py:")


def test_dtd_rejected():
    with pytest.raises(JUnitError):
        parse_junit('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><testsuites/>')


def test_dtd_hidden_behind_long_prolog_rejected():
    """Regression: an earlier guard only scanned the first 4 KiB for a DOCTYPE."""
    padding = "<!-- " + "x" * 10_000 + " -->"
    xml = f'<?xml version="1.0"?>{padding}<!DOCTYPE t [<!ENTITY a "a">]><testsuites>&a;</testsuites>'
    with pytest.raises(JUnitError):
        parse_junit(xml)


def test_malformed_xml_rejected():
    with pytest.raises(JUnitError):
        parse_junit("<testsuites><testcase")


def test_worst_outcome_kept_for_duplicate_entries():
    xml = junit(case(PUB, "test_first_page"), case(PUB, "test_first_page", '<error message="teardown failed"/>'))
    assert parse_junit(xml).cases[f"{PUB}::test_first_page"].outcome is CaseOutcome.error


def test_all_pass(challenge):
    r = report(challenge, outcome(junit(*ALL_PASS)))
    assert r.status is RunStatus.completed and r.passed
    assert [c.status for c in r.criteria] == [CriterionStatus.passed, CriterionStatus.passed]
    assert r.summary.tests_total == 7


def test_failure_maps_to_criterion_with_explanation(challenge):
    cases = [c if "test_second_page" not in c else case(PUB, "test_second_page", FAIL) for c in ALL_PASS]
    r = report(challenge, outcome(junit(*cases), exit_code=1))
    ac1, ac2 = r.criteria
    assert ac1.status is CriterionStatus.passed
    assert ac2.status is CriterionStatus.failed and not r.passed
    assert "page 2 must start right after page 1 ends" in ac2.explanation


def test_skipped_test_never_counts_as_pass(challenge):
    cases = [
        c if "test_partial" not in c else case(HID, "test_partial_last_page", '<skipped message="sneaky"/>')
        for c in ALL_PASS
    ]
    r = report(challenge, outcome(junit(*cases), exit_code=0))
    assert r.criteria[1].status is CriterionStatus.failed
    assert "skipped" in r.criteria[1].explanation and not r.passed


def test_missing_test_explained_by_collection_error(challenge):
    cases = [c for c in ALL_PASS if HID not in c]
    cases.append(
        case(
            HID,
            "tests.hidden.test_pagination_hidden",
            '<error message="collection failure">ImportError: boom</error>',
            classname="",
        )
    )
    r = report(challenge, outcome(junit(*cases), exit_code=1))
    ac2 = r.criteria[1]
    assert ac2.status is CriterionStatus.failed
    assert len(ac2.missing_tests) == 2
    assert "failed to import" in ac2.explanation and "ImportError: boom" in ac2.explanation


def test_exit_zero_with_failures_is_integrity_error(challenge):
    cases = [c if "test_second_page" not in c else case(PUB, "test_second_page", FAIL) for c in ALL_PASS]
    r = report(challenge, outcome(junit(*cases), exit_code=0))
    assert r.status is RunStatus.integrity_error and not r.passed


def test_exit_one_without_failures_is_integrity_error(challenge):
    r = report(challenge, outcome(junit(*ALL_PASS), exit_code=1))
    assert r.status is RunStatus.integrity_error and not r.passed
    # Even though every test "passed", no criterion may pass on an untrustworthy run.
    assert all(c.status is CriterionStatus.failed for c in r.criteria)


def test_missing_junit_with_success_code_is_integrity_error(challenge):
    assert report(challenge, outcome(None, exit_code=0)).status is RunStatus.integrity_error


@pytest.mark.parametrize(
    "kwargs,status",
    [
        ({"timed_out": True}, RunStatus.timeout),
        ({"host_timed_out": True}, RunStatus.timeout),
        ({"oom_killed": True}, RunStatus.resource_limit),
        ({"payload": None, "container_exit_code": 137}, RunStatus.crashed),
        ({"infrastructure_error": "no image"}, RunStatus.infrastructure_error),
        ({"junit_too_large": True}, RunStatus.integrity_error),
    ],
)
def test_abnormal_statuses_never_pass(challenge, kwargs, status):
    r = report(challenge, outcome(junit(*ALL_PASS), **kwargs))
    assert r.status is status and not r.passed


def test_public_only_scope(challenge):
    pub_only = [c for c in ALL_PASS if HID not in c]
    r = report(challenge, outcome(junit(*pub_only)), include_hidden=False)
    assert r.scope == "public" and r.passed
    # AC2 is mixed: evaluated on its public test only.
    assert r.criteria[1].status is CriterionStatus.passed
    assert r.summary.criteria_not_run == 0


def test_unmapped_cases_reported(challenge):
    r = report(challenge, outcome(junit(*ALL_PASS, case(PUB, "test_surprise"))))
    assert r.diagnostics.unmapped_cases == [f"{PUB}::test_surprise"]


def test_failing_canary_is_expected_and_excluded(challenge):
    xml = junit(*ALL_PASS, canary_case('<failure message="AssertionError: taskforge-canary-abc"/>'))
    r = report(challenge, outcome(xml, exit_code=1), canary=CANARY)
    assert r.status is RunStatus.completed and r.passed
    assert r.summary.tests_total == 7 and r.diagnostics.unmapped_cases == []


@pytest.mark.parametrize(
    "canary_xml,exit_code",
    [
        ("", 0),  # canary reported as passed (blanket tampering)
        (None, 0),  # canary vanished
        ('<failure message="AssertionError: some other text"/>', 1),  # canary replaced
        ('<skipped message="skip"/>', 0),
    ],
)
def test_tampered_canary_is_integrity_error(challenge, canary_xml, exit_code):
    cases = list(ALL_PASS) + ([canary_case(canary_xml)] if canary_xml is not None else [])
    r = report(challenge, outcome(junit(*cases), exit_code=exit_code), canary=CANARY)
    assert r.status is RunStatus.integrity_error and not r.passed
    assert any("canary" in n for n in r.diagnostics.notes)
