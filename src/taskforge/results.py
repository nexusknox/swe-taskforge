"""Turn a raw :class:`RunOutcome` into an :class:`EvaluationReport`.

Grading rules (objective and documented):

* A test *case* passes only if JUnit records it with no failure/error/skip.
  Skipped tests count as **not passing**: a submission must not be able to
  earn credit by causing tests to skip.
* A *criterion* passes only if every test it references produced at least one
  case (parametrised tests produce several) and every such case passed.
  A referenced test that never ran (e.g. its module failed to import) fails
  the criterion with an explanation.
* A run *passes* only if its status is ``completed`` and every in-scope
  criterion passed.
* Inconsistent evidence (pytest exit code says success but JUnit shows
  failures, JUnit missing, oversized or containing DTDs) is an
  ``integrity_error``, which never passes.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as safe_fromstring

from .loader import Challenge
from .models import AcceptanceCriterion, TestRef
from .report import (
    CaseOutcome,
    CriterionResult,
    CriterionStatus,
    Diagnostics,
    EvaluationReport,
    IntakeReport,
    RejectedFileReport,
    RunnerInfo,
    RunStatus,
    Summary,
    TestCaseResult,
)
from .runners.base import RunOutcome
from .workspace import Canary, Intake

MAX_DETAIL_CHARS = 4000
_OUTCOME_RANK = {CaseOutcome.passed: 0, CaseOutcome.skipped: 1, CaseOutcome.failed: 2, CaseOutcome.error: 3}


class JUnitError(ValueError):
    pass


@dataclass
class ParsedRun:
    cases: dict[str, TestCaseResult]
    collection_errors: list[str]


def nodeid_for(classname: str, name: str, file: str) -> str:
    """Rebuild a pytest node id from JUnit (xunit1) attributes."""
    module = file[:-3].replace("/", ".") if file.endswith(".py") else file.replace("/", ".")
    middle = ""
    if classname.startswith(module + "."):
        middle = "::".join(classname[len(module) + 1 :].split(".")) + "::"
    return f"{file}::{middle}{name}"


def parse_junit(xml_text: str) -> ParsedRun:
    # The XML is written inside the sandbox, so candidate code can forge it:
    # parse with defusedxml and forbid DTDs entirely (no entity expansion).
    try:
        root = safe_fromstring(xml_text, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise JUnitError(f"JUnit XML must not contain a DTD or entities: {type(exc).__name__}") from exc
    except ET.ParseError as exc:
        raise JUnitError(f"malformed JUnit XML: {exc}") from exc

    cases: dict[str, TestCaseResult] = {}
    collection_errors: list[str] = []
    for tc in root.iter("testcase"):
        classname = tc.get("classname", "")
        name = tc.get("name", "")
        # pytest writes OS-native separators (backslashes on Windows); node ids use "/".
        file = tc.get("file", "").replace("\\", "/")
        children = {child.tag: child for child in tc}
        if classname == "" and "error" in children:
            err = children["error"]
            detail = (err.text or err.get("message") or "").strip()
            collection_errors.append(f"{file or name}: {_last_line(detail)}")
            continue
        if not file:
            raise JUnitError(f"testcase {classname}::{name} has no file attribute (xunit1 expected)")

        outcome, message, details = CaseOutcome.passed, None, None
        for tag, mapped in (
            ("error", CaseOutcome.error),
            ("failure", CaseOutcome.failed),
            ("skipped", CaseOutcome.skipped),
        ):
            if tag in children:
                outcome = mapped
                message = children[tag].get("message")
                details = (children[tag].text or "")[:MAX_DETAIL_CHARS] or None
                break
        nodeid = nodeid_for(classname, name, file)
        try:
            duration = float(tc.get("time", "0"))
        except ValueError:
            duration = None
        result = TestCaseResult(
            nodeid=nodeid, outcome=outcome, message=message, details=details, duration_seconds=duration
        )
        # A test can appear twice (e.g. passed call + teardown error): keep the worst.
        existing = cases.get(nodeid)
        if existing is None or _OUTCOME_RANK[outcome] > _OUTCOME_RANK[existing.outcome]:
            cases[nodeid] = result
    return ParsedRun(cases=cases, collection_errors=collection_errors)


def _last_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[-1].strip() if lines else "collection failed"


def _cases_for(ref: TestRef, cases: dict[str, TestCaseResult]) -> list[TestCaseResult]:
    base = ref.nodeid
    return [c for nid, c in cases.items() if nid == base or nid.startswith(base + "[")]


def _first_line(text: str | None) -> str:
    if not text:
        return ""
    stripped = text.strip().splitlines()
    return stripped[0] if stripped else ""


def _evaluate_criterion(
    crit: AcceptanceCriterion,
    cases: dict[str, TestCaseResult],
    collection_errors: list[str],
    include_hidden: bool,
    run_ok: bool,
    status: RunStatus,
) -> tuple[CriterionResult, set[str]]:
    in_scope = [r for r in crit.test_refs if include_hidden or r.suite == "public"]

    def result(
        status: CriterionStatus,
        explanation: str,
        cases: list[TestCaseResult] | None = None,
        missing: list[str] | None = None,
    ) -> CriterionResult:
        return CriterionResult(
            id=crit.id,
            title=crit.title,
            description=crit.description,
            visibility=crit.visibility,
            status=status,
            explanation=explanation,
            cases=cases or [],
            missing_tests=missing or [],
        )

    if not in_scope:
        return result(CriterionStatus.not_run, "Hidden tests were not run."), set()

    matched: list[TestCaseResult] = []
    missing: list[str] = []
    used: set[str] = set()
    for ref in in_scope:
        found = _cases_for(ref, cases)
        if not found:
            missing.append(str(ref))
        matched.extend(found)
        used.update(c.nodeid for c in found)

    failing = [c for c in matched if c.outcome is not CaseOutcome.passed]
    if run_ok and not failing and not missing:
        return result(CriterionStatus.passed, "All tests passed.", matched), used

    parts: list[str] = []
    if not run_ok:
        parts.append(f"The test run did not complete normally (status: {status.value}).")
    if failing:
        parts.append(f"{len(failing)} of {len(matched)} test case(s) did not pass:")
        for c in failing:
            reason = _first_line(c.message) or c.outcome.value
            if c.outcome is CaseOutcome.skipped:
                reason = f"skipped ({reason}); skipped tests never count as passing"
            parts.append(f"  - {c.nodeid}: {reason}")
    if missing:
        parts.append(f"{len(missing)} referenced test(s) produced no result: {', '.join(missing)}.")
        related = [e for e in collection_errors if any(f"tests/{m.split('::')[0]}" in e for m in missing)]
        if related:
            parts.append("Likely cause — test module failed to import: " + "; ".join(related))
    return result(CriterionStatus.failed, "\n".join(parts), matched, missing), used


def _intake_report(intake: Intake | None) -> IntakeReport | None:
    if intake is None:
        return None
    return IntakeReport(
        accepted=sorted(intake.accepted),
        ignored_count=len(intake.ignored),
        ignored_sample=sorted(intake.ignored)[:20],
        rejected=[RejectedFileReport(path=r.path, reason=r.reason) for r in intake.rejected],
    )


def build_report(
    challenge: Challenge,
    outcome: RunOutcome,
    *,
    subject: str,
    subject_label: str,
    include_hidden: bool,
    intake: Intake | None = None,
    canary: Canary | None = None,
) -> EvaluationReport:
    spec = challenge.spec
    diag = Diagnostics(
        container_exit_code=outcome.container_exit_code,
        oom_killed=outcome.oom_killed,
        wall_seconds=outcome.wall_seconds,
        notes=list(outcome.notes),
        output_tail=outcome.raw_output_tail[-8192:],
    )
    if outcome.result_lines_seen > 1:
        diag.notes.append(
            f"{outcome.result_lines_seen} result lines were printed; only the final one (written by the harness "
            "after every other process was killed) is trusted. This indicates a forgery attempt."
        )
    parsed = ParsedRun(cases={}, collection_errors=[])
    payload = outcome.payload

    if outcome.infrastructure_error:
        status = RunStatus.infrastructure_error
        diag.notes.append(outcome.infrastructure_error)
    elif outcome.host_timed_out or (payload is not None and payload.timed_out):
        status = RunStatus.timeout
        diag.timed_out = True
        diag.notes.append(f"exceeded the {spec.environment.timeout_seconds}s time limit")
    elif outcome.oom_killed:
        status = RunStatus.resource_limit
        diag.notes.append(f"killed for exceeding the {spec.environment.memory_mb} MiB memory limit")
    elif payload is None:
        status = RunStatus.crashed
        diag.notes.append(
            f"sandbox produced no harness result (exit code {outcome.container_exit_code}); "
            "the process may have been killed or the harness interfered with"
        )
    else:
        diag.pytest_exit_code = payload.pytest_exit_code
        diag.duration_seconds = payload.duration_seconds
        diag.output_tail = payload.output_tail
        status = RunStatus.completed
        if payload.junit_too_large:
            status = RunStatus.integrity_error
            diag.notes.append("JUnit report exceeded the size limit")
        elif payload.junit_xml is None:
            status = RunStatus.crashed if payload.pytest_exit_code not in (0, 1) else RunStatus.integrity_error
            diag.notes.append(f"no JUnit report produced (pytest exit code {payload.pytest_exit_code})")
        else:
            try:
                parsed = parse_junit(payload.junit_xml)
            except JUnitError as exc:
                status = RunStatus.integrity_error
                diag.notes.append(str(exc))
            else:
                canary_ok = True
                if canary is not None:
                    canary_case = parsed.cases.pop(canary.nodeid, None)
                    canary_text = f"{canary_case.message or ''} {canary_case.details or ''}" if canary_case else ""
                    canary_ok = (
                        canary_case is not None
                        and canary_case.outcome is CaseOutcome.failed
                        and canary.token in canary_text
                    )
                any_bad = any(c.outcome is not CaseOutcome.passed for c in parsed.cases.values())
                any_bad = any_bad or bool(parsed.collection_errors) or canary is not None
                code = payload.pytest_exit_code
                if not canary_ok:
                    status = RunStatus.integrity_error
                    diag.notes.append(
                        "the canary test (which must always fail) was reported as passing or missing: "
                        "test outcomes were tampered with inside the sandbox"
                    )
                elif code == 0 and any_bad:
                    status = RunStatus.integrity_error
                    diag.notes.append("pytest exited 0 but the JUnit report contains failures")
                elif code == 1 and not any_bad:
                    status = RunStatus.integrity_error
                    diag.notes.append("pytest exited 1 but the JUnit report contains no failures")
                elif code not in (0, 1, 5):
                    status = RunStatus.crashed
                    diag.notes.append(f"pytest exited abnormally (exit code {code})")
        diag.collection_errors = parsed.collection_errors

    run_ok = status is RunStatus.completed
    criteria: list[CriterionResult] = []
    used: set[str] = set()
    for crit in spec.acceptance_criteria:
        result, crit_used = _evaluate_criterion(
            crit, parsed.cases, parsed.collection_errors, include_hidden, run_ok, status
        )
        criteria.append(result)
        used |= crit_used
    diag.unmapped_cases = sorted(set(parsed.cases) - used)

    all_cases = list(parsed.cases.values())
    summary = Summary(
        criteria_total=len(criteria),
        criteria_passed=sum(c.status is CriterionStatus.passed for c in criteria),
        criteria_failed=sum(c.status is CriterionStatus.failed for c in criteria),
        criteria_not_run=sum(c.status is CriterionStatus.not_run for c in criteria),
        tests_total=len(all_cases),
        tests_passed=sum(c.outcome is CaseOutcome.passed for c in all_cases),
        tests_failed=sum(c.outcome is CaseOutcome.failed for c in all_cases),
        tests_errored=sum(c.outcome is CaseOutcome.error for c in all_cases) + len(parsed.collection_errors),
        tests_skipped=sum(c.outcome is CaseOutcome.skipped for c in all_cases),
    )
    passed = run_ok and summary.criteria_failed == 0 and summary.criteria_passed > 0

    return EvaluationReport(
        challenge_id=spec.id,
        challenge_version=spec.version,
        challenge_title=spec.title,
        subject=subject,  # type: ignore[arg-type]
        subject_label=subject_label,
        scope="full" if include_hidden else "public",
        status=status,
        passed=passed,
        summary=summary,
        criteria=criteria,
        runner=RunnerInfo(name=outcome.runner, isolated=outcome.isolated, image=outcome.image),
        intake=_intake_report(intake),
        diagnostics=diag,
    )


__all__ = ["JUnitError", "ParsedRun", "build_report", "nodeid_for", "parse_junit"]
