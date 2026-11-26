from taskforge.report import (
    CaseOutcome,
    CriterionResult,
    CriterionStatus,
    Diagnostics,
    EvaluationReport,
    RunnerInfo,
    RunStatus,
    Summary,
    TestCaseResult,
)


def make_report() -> EvaluationReport:
    hidden_case = TestCaseResult(
        nodeid="tests/hidden/test_h.py::test_secret_edge_case", outcome=CaseOutcome.failed, message="expected 10, got 9"
    )
    public_case = TestCaseResult(nodeid="tests/public/test_p.py::test_visible", outcome=CaseOutcome.passed)
    return EvaluationReport(
        challenge_id="c",
        challenge_version="1.0.0",
        challenge_title="Challenge",
        subject="submission",
        subject_label="sub",
        scope="full",
        status=RunStatus.completed,
        passed=False,
        summary=Summary(
            criteria_total=2,
            criteria_passed=1,
            criteria_failed=1,
            criteria_not_run=0,
            tests_total=2,
            tests_passed=1,
            tests_failed=1,
            tests_errored=0,
            tests_skipped=0,
        ),
        criteria=[
            CriterionResult(
                id="AC1",
                title="Visible thing",
                description="d" * 10,
                visibility="public",
                status=CriterionStatus.passed,
                explanation="All tests passed.",
                cases=[public_case],
            ),
            CriterionResult(
                id="AC2",
                title="Edge cases",
                description="d" * 10,
                visibility="mixed",
                status=CriterionStatus.failed,
                explanation="1 of 2 failed: tests/hidden/test_h.py::test_secret_edge_case: expected 10, got 9",
                cases=[public_case, hidden_case],
            ),
        ],
        runner=RunnerInfo(name="docker", isolated=True, image="img"),
        diagnostics=Diagnostics(output_tail="secret output", collection_errors=["tests/hidden/test_h.py: boom"]),
    )


def test_redaction_hides_hidden_test_details():
    red = make_report().redacted()
    dumped = red.model_dump_json()
    assert "test_secret_edge_case" not in dumped
    assert "expected 10, got 9" not in dumped
    assert "secret output" not in dumped
    assert red.criteria[1].status is CriterionStatus.failed  # verdict preserved
    assert "test_visible" in dumped


def test_markdown_lists_failures():
    md = make_report().to_markdown()
    assert "**Verdict:** FAIL" in md
    assert "### AC2: Edge cases" in md
    assert "expected 10, got 9" in md


def test_json_round_trip():
    rep = make_report()
    assert EvaluationReport.model_validate_json(rep.model_dump_json()) == rep
