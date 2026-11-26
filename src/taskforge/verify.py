"""Challenge solvability verification.

A challenge is *verified* only when all of the following hold:

1. ``static_validation`` — no static errors (see taskforge.validate).
2. ``reference_passes`` — the reference passes every criterion, on every one
   of ``reference_runs`` independent runs.
3. ``reference_deterministic`` — every test has the same outcome on every
   reference run (flaky tests make grading unfair).
4. ``all_tests_mapped`` — no test result fell outside the criteria mapping.
5. ``starter_runs_cleanly`` — the starter completes without timeouts, crashes
   or import/collection errors, so candidates get readable failures.
6. ``starter_fails:<AC>`` — each expected-broken criterion fails in every
   starter run, through assertion failures (not errors), and — if a
   ``message_pattern`` is declared — with a message matching it. This is the
   "fails for the intended reason" check.
7. ``starter_passes_unbroken_criteria`` — every criterion *not* declared
   broken passes on the starter, so tests aren't failing by accident.
8. ``starter_deterministic`` — starter outcomes are stable across runs.
9. ``public_signal`` — at least one public test fails on the starter, so a
   candidate can observe the defect without hidden tests.
"""

from __future__ import annotations

import re

from .evaluate import run_reference, run_starter
from .loader import Challenge
from .report import CaseOutcome, Check, CriterionStatus, EvaluationReport, RunnerInfo, RunStatus, VerificationReport
from .runners import Runner
from .validate import validate_challenge


def _outcome_map(report: EvaluationReport) -> dict[str, str]:
    return {case.nodeid: case.outcome.value for crit in report.criteria for case in crit.cases}


def _deterministic(reports: list[EvaluationReport]) -> tuple[bool, str]:
    if len(reports) < 2:
        return True, "single run; determinism not assessed"
    first = _outcome_map(reports[0])
    for i, rep in enumerate(reports[1:], start=2):
        other = _outcome_map(rep)
        if other != first:
            changed = sorted(k for k in set(first) | set(other) if first.get(k) != other.get(k))
            return False, f"run 1 vs run {i} differ for: {', '.join(changed[:10])}"
    return True, f"{len(reports)} runs, identical per-test outcomes"


def verify_challenge(challenge: Challenge, runner: Runner) -> VerificationReport:
    spec = challenge.spec
    checks: list[Check] = []
    static = validate_challenge(challenge)
    checks.append(
        Check(
            name="static_validation",
            ok=static.ok,
            detail=f"{len(static.errors)} error(s), {len(static.warnings)} warning(s)",
        )
    )
    runner_info = RunnerInfo(name=runner.name, isolated=runner.isolated, image=getattr(runner, "image", None))

    def finish(ref: list[EvaluationReport], starter: list[EvaluationReport]) -> VerificationReport:
        return VerificationReport(
            challenge_id=spec.id,
            challenge_version=spec.version,
            solvable=all(c.ok for c in checks),
            static_issues=[str(i) for i in static.issues],
            checks=checks,
            reference_runs=ref,
            starter_runs=starter,
            runner=runner_info,
        )

    if not static.ok:
        return finish([], [])  # never execute a challenge that fails static checks

    # --- reference ----------------------------------------------------------
    ref_reports = [run_reference(challenge, runner, i + 1) for i in range(spec.verification.reference_runs)]
    if ref_reports[0].status is RunStatus.infrastructure_error:
        checks.append(Check(name="reference_passes", ok=False, detail="; ".join(ref_reports[0].diagnostics.notes)))
        return finish(ref_reports, [])

    failures = []
    for i, rep in enumerate(ref_reports, start=1):
        if not rep.passed:
            failed = ", ".join(c.id for c in rep.failed_criteria()) or "-"
            failures.append(f"run {i}: status={rep.status.value}, failed criteria: {failed}")
    checks.append(
        Check(
            name="reference_passes",
            ok=not failures,
            detail="; ".join(failures)
            or f"all {len(spec.acceptance_criteria)} criteria passed in {len(ref_reports)} run(s)",
        )
    )
    ok, detail = _deterministic(ref_reports)
    checks.append(Check(name="reference_deterministic", ok=ok, detail=detail))
    unmapped = sorted({u for r in ref_reports for u in r.diagnostics.unmapped_cases})
    checks.append(
        Check(
            name="all_tests_mapped",
            ok=not unmapped,
            detail="every executed test belongs to a criterion" if not unmapped else f"unmapped: {', '.join(unmapped)}",
        )
    )

    # --- starter ------------------------------------------------------------
    starter_reports = [run_starter(challenge, runner, i + 1) for i in range(spec.verification.starter_runs)]
    problems = []
    for i, rep in enumerate(starter_reports, start=1):
        if rep.status is not RunStatus.completed:
            problems.append(f"run {i}: status={rep.status.value}")
        if rep.diagnostics.collection_errors:
            problems.append(f"run {i}: collection errors: {'; '.join(rep.diagnostics.collection_errors)}")
    checks.append(
        Check(
            name="starter_runs_cleanly",
            ok=not problems,
            detail="; ".join(problems) or "completed without timeouts, crashes or collection errors",
        )
    )

    for expectation in spec.verification.expected_starter_failures:
        reasons = []
        for i, rep in enumerate(starter_reports, start=1):
            crit = next(c for c in rep.criteria if c.id == expectation.criterion)
            if crit.status is not CriterionStatus.failed:
                reasons.append(f"run {i}: criterion {crit.status.value}, expected failed")
                continue
            failing = [c for c in crit.cases if c.outcome is not CaseOutcome.passed]
            errors = [c.nodeid for c in failing if c.outcome is not CaseOutcome.failed]
            if errors:
                reasons.append(f"run {i}: failed via errors/skips rather than assertions: {', '.join(errors)}")
            if crit.missing_tests:
                reasons.append(f"run {i}: tests did not run: {', '.join(crit.missing_tests)}")
            if expectation.message_pattern:
                pattern = re.compile(expectation.message_pattern)
                if not any(pattern.search(f"{c.message or ''}\n{c.details or ''}") for c in failing):
                    reasons.append(f"run {i}: no failure message matches /{expectation.message_pattern}/")
        checks.append(
            Check(
                name=f"starter_fails:{expectation.criterion}",
                ok=not reasons,
                detail="; ".join(reasons) or "fails for the intended reason in every run",
            )
        )

    expected = spec.expected_failure_ids
    unexpected = sorted(
        {
            f"{c.id}({c.status.value})"
            for rep in starter_reports
            for c in rep.criteria
            if c.id not in expected and c.status is not CriterionStatus.passed
        }
    )
    checks.append(
        Check(
            name="starter_passes_unbroken_criteria",
            ok=not unexpected,
            detail=(
                f"{len(spec.acceptance_criteria) - len(expected)} non-broken criteria pass"
                if not unexpected
                else f"criteria not declared broken but failing: {', '.join(unexpected)}"
            ),
        )
    )
    ok, detail = _deterministic(starter_reports)
    checks.append(Check(name="starter_deterministic", ok=ok, detail=detail))

    public_failures = [
        case.nodeid
        for crit in starter_reports[0].criteria
        for case in crit.cases
        if case.nodeid.startswith("tests/public/") and case.outcome is not CaseOutcome.passed
    ]
    checks.append(
        Check(
            name="public_signal",
            ok=bool(public_failures),
            detail=f"{len(public_failures)} public test case(s) fail on the starter"
            if public_failures
            else "no public test fails on the starter; candidates cannot observe the defect",
        )
    )
    return finish(ref_reports, starter_reports)
