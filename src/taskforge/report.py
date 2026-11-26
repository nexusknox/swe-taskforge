"""Structured evaluation and verification reports (JSON via Pydantic, plus Markdown)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunStatus(str, Enum):
    completed = "completed"  # tests ran to completion; see criteria for pass/fail
    timeout = "timeout"
    resource_limit = "resource_limit"  # e.g. killed for exceeding the memory cap
    crashed = "crashed"  # sandbox produced no trustworthy result
    integrity_error = "integrity_error"  # result inconsistent / tampered with
    infrastructure_error = "infrastructure_error"  # docker/image problems, not the candidate's fault


class CaseOutcome(str, Enum):
    passed = "passed"
    failed = "failed"
    error = "error"
    skipped = "skipped"


class CriterionStatus(str, Enum):
    passed = "passed"
    failed = "failed"
    not_run = "not_run"  # out of scope for this run (e.g. hidden tests in a public-only run)


class TestCaseResult(Model):
    __test__ = False

    nodeid: str
    outcome: CaseOutcome
    message: str | None = None
    details: str | None = None
    duration_seconds: float | None = None


class CriterionResult(Model):
    id: str
    title: str
    description: str
    visibility: Literal["public", "hidden", "mixed"]
    status: CriterionStatus
    explanation: str
    cases: list[TestCaseResult] = Field(default_factory=list)
    missing_tests: list[str] = Field(default_factory=list)


class Summary(Model):
    criteria_total: int
    criteria_passed: int
    criteria_failed: int
    criteria_not_run: int
    tests_total: int
    tests_passed: int
    tests_failed: int
    tests_errored: int
    tests_skipped: int


class RejectedFileReport(Model):
    path: str
    reason: str


class IntakeReport(Model):
    accepted: list[str]
    ignored_count: int
    ignored_sample: list[str]
    rejected: list[RejectedFileReport]


class RunnerInfo(Model):
    name: str
    isolated: bool
    image: str | None


class Diagnostics(Model):
    pytest_exit_code: int | None = None
    container_exit_code: int | None = None
    timed_out: bool = False
    oom_killed: bool = False
    duration_seconds: float | None = None
    wall_seconds: float | None = None
    collection_errors: list[str] = Field(default_factory=list)
    unmapped_cases: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    output_tail: str = ""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class EvaluationReport(Model):
    report_version: Literal[1] = 1
    challenge_id: str
    challenge_version: str
    challenge_title: str
    subject: Literal["reference", "starter", "submission"]
    subject_label: str
    scope: Literal["full", "public"]
    status: RunStatus
    passed: bool
    summary: Summary
    criteria: list[CriterionResult]
    runner: RunnerInfo
    intake: IntakeReport | None = None
    diagnostics: Diagnostics
    created_at: str = Field(default_factory=_now)

    def failed_criteria(self) -> list[CriterionResult]:
        return [c for c in self.criteria if c.status is CriterionStatus.failed]

    def redacted(self) -> EvaluationReport:
        """Candidate-facing copy: hidden tests' names and messages are removed."""
        criteria = []
        for crit in self.criteria:
            if crit.visibility == "public":
                criteria.append(crit)
                continue
            criteria.append(
                crit.model_copy(
                    update={
                        "cases": [c for c in crit.cases if c.nodeid.startswith("tests/public/")],
                        "missing_tests": [m for m in crit.missing_tests if m.startswith("public/")],
                        "explanation": (
                            "Passed."
                            if crit.status is CriterionStatus.passed
                            else "One or more hidden tests for this criterion failed."
                            if crit.status is CriterionStatus.failed
                            else crit.explanation
                        ),
                    }
                )
            )
        diagnostics = self.diagnostics.model_copy(
            update={
                "output_tail": "(redacted)",
                "unmapped_cases": [],
                "collection_errors": [e for e in self.diagnostics.collection_errors if "tests/hidden" not in e],
            }
        )
        return self.model_copy(update={"criteria": criteria, "diagnostics": diagnostics})

    def to_markdown(self) -> str:
        verdict = "PASS" if self.passed else "FAIL"
        s = self.summary
        lines = [
            f"# Evaluation: {self.challenge_title} (`{self.challenge_id}` v{self.challenge_version})",
            "",
            f"- **Verdict:** {verdict}",
            f"- **Subject:** {self.subject} — {self.subject_label}",
            f"- **Run status:** {self.status.value}",
            f"- **Scope:** {self.scope}",
            f"- **Criteria:** {s.criteria_passed}/{s.criteria_total - s.criteria_not_run} passed"
            + (f" ({s.criteria_not_run} not run)" if s.criteria_not_run else ""),
            f"- **Tests:** {s.tests_passed} passed, {s.tests_failed} failed, "
            f"{s.tests_errored} errors, {s.tests_skipped} skipped",
            f"- **Runner:** {self.runner.name} (isolated: {self.runner.isolated}"
            + (f", image `{self.runner.image}`" if self.runner.image else "")
            + ")",
            "",
            "## Acceptance criteria",
            "",
            "| ID | Criterion | Visibility | Status |",
            "|----|-----------|------------|--------|",
        ]
        icon = {"passed": "✅ passed", "failed": "❌ failed", "not_run": "⏭ not run"}
        for c in self.criteria:
            lines.append(f"| {c.id} | {c.title} | {c.visibility} | {icon[c.status.value]} |")
        failed = self.failed_criteria()
        if failed:
            lines += ["", "## Failed criteria", ""]
            for c in failed:
                lines += [f"### {c.id}: {c.title}", "", c.explanation, ""]
                for case in c.cases:
                    if case.outcome is not CaseOutcome.passed:
                        msg = (case.message or "").strip().splitlines()
                        lines.append(f"- `{case.nodeid}` — {case.outcome.value}: {msg[0] if msg else ''}")
                for m in c.missing_tests:
                    lines.append(f"- `{m}` — did not run")
                lines.append("")
        if self.intake and self.intake.rejected:
            lines += ["## Rejected submission files", ""]
            lines += [f"- `{r.path}`: {r.reason}" for r in self.intake.rejected]
            lines.append("")
        d = self.diagnostics
        if d.collection_errors or d.notes:
            lines += ["## Diagnostics", ""]
            lines += [f"- collection error: {e}" for e in d.collection_errors]
            lines += [f"- {n}" for n in d.notes]
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"


class Check(Model):
    name: str
    ok: bool
    detail: str


class VerificationReport(Model):
    report_version: Literal[1] = 1
    challenge_id: str
    challenge_version: str
    solvable: bool
    static_issues: list[str]
    checks: list[Check]
    reference_runs: list[EvaluationReport]
    starter_runs: list[EvaluationReport]
    runner: RunnerInfo
    created_at: str = Field(default_factory=_now)

    def to_markdown(self) -> str:
        lines = [
            f"# Verification: `{self.challenge_id}` v{self.challenge_version}",
            "",
            f"- **Verdict:** {'VERIFIED' if self.solvable else 'NOT VERIFIED'}",
            f"- **Runner:** {self.runner.name} (isolated: {self.runner.isolated}"
            + (f", image `{self.runner.image}`" if self.runner.image else "")
            + ")",
            f"- **Runs:** {len(self.reference_runs)} reference, {len(self.starter_runs)} starter",
            f"- **Generated:** {self.created_at}",
            "",
            "| Check | Result | Detail |",
            "|-------|--------|--------|",
        ]
        for c in self.checks:
            detail = c.detail.replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {c.name} | {'ok' if c.ok else 'FAILED'} | {detail} |")
        if self.static_issues:
            lines += ["", "## Static validation issues", ""]
            lines += [f"- {i}" for i in self.static_issues]
        return "\n".join(lines) + "\n"
