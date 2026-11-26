"""Command-line interface: ``taskforge <command>``.

Exit codes: 0 = success / pass, 1 = verification or evaluation failed,
2 = usage, configuration or environment error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .evaluate import UnsafeRunnerError, evaluate_submission, make_runner
from .export import export_challenge
from .loader import ChallengeLoadError, discover_challenges, load_challenge
from .report import CriterionStatus, EvaluationReport
from .runners import DEFAULT_IMAGE, DockerRunner, DockerUnavailable
from .scaffold import available_templates, scaffold_challenge
from .validate import validate_challenge
from .verify import verify_challenge
from .workspace import SubmissionRejected

EXIT_OK, EXIT_FAIL, EXIT_ERROR = 0, 1, 2


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def _write_outputs(report, json_path: str | None, md_path: str | None) -> None:
    if json_path:
        Path(json_path).write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
        print(f"wrote {json_path}")
    if md_path:
        Path(md_path).write_text(report.to_markdown(), encoding="utf-8")
        print(f"wrote {md_path}")


def _print_evaluation(report: EvaluationReport) -> None:
    s = report.summary
    print(f"{report.challenge_id} v{report.challenge_version} — {report.subject_label}")
    print(f"status: {report.status.value}   scope: {report.scope}   runner: {report.runner.name}")
    for c in report.criteria:
        mark = {"passed": "PASS", "failed": "FAIL", "not_run": "SKIP"}[c.status.value]
        print(f"  [{mark}] {c.id} {c.title} ({c.visibility})")
        if c.status is CriterionStatus.failed:
            for line in c.explanation.splitlines():
                print(f"         {line}")
    if report.intake and report.intake.rejected:
        print("rejected files:")
        for r in report.intake.rejected:
            print(f"  - {r.path}: {r.reason}")
    for note in report.diagnostics.notes:
        print(f"note: {note}")
    print(
        f"criteria: {s.criteria_passed}/{s.criteria_total - s.criteria_not_run} passed; "
        f"tests: {s.tests_passed} passed, {s.tests_failed} failed, {s.tests_errored} errors, {s.tests_skipped} skipped"
    )
    print(f"RESULT: {'PASS' if report.passed else 'FAIL'}")


def _load(path: str):
    try:
        return load_challenge(path)
    except ChallengeLoadError as exc:
        _err(f"invalid challenge definition {exc.path}")
        for problem in exc.problems:
            print(f"  - {problem}", file=sys.stderr)
        return None


def _runner(challenge, args):
    if args.runner == "local":
        if not args.unsafe_local:
            _err("the local runner executes code WITHOUT isolation; pass --unsafe-local to confirm")
            return None
        print("WARNING: running without isolation (local runner). Only use for trusted author code.", file=sys.stderr)
        return make_runner(challenge, "local")
    runner = make_runner(challenge, "docker", args.image)
    try:
        runner.check_available()  # type: ignore[attr-defined]
    except DockerUnavailable as exc:
        _err(str(exc))
        return None
    return runner


# ----------------------------------------------------------------- commands
def cmd_list(args) -> int:
    dirs = discover_challenges(args.root)
    if not dirs:
        print(f"no challenges under {args.root}")
        return EXIT_OK
    for d in dirs:
        try:
            ch = load_challenge(d)
        except ChallengeLoadError:
            print(f"{d.name:28} INVALID DEFINITION")
            continue
        s = ch.spec
        status = "ok" if validate_challenge(ch).ok else "invalid"
        cats = ",".join(c.value for c in s.categories)
        print(f"{s.id:28} {s.difficulty.value:12} {len(s.acceptance_criteria):2} criteria  {cats:40} [{status}]")
    return EXIT_OK


def cmd_validate(args) -> int:
    worst = EXIT_OK
    for path in args.challenges:
        ch = _load(path)
        if ch is None:
            worst = EXIT_FAIL
            continue
        result = validate_challenge(ch)
        for issue in result.issues:
            print(f"{ch.spec.id}: {issue}")
        verdict = "valid" if result.ok else "INVALID"
        print(f"{ch.spec.id}: {verdict} ({len(result.errors)} errors, {len(result.warnings)} warnings)")
        if not result.ok:
            worst = EXIT_FAIL
    return worst


def cmd_verify(args) -> int:
    ch = _load(args.challenge)
    if ch is None:
        return EXIT_ERROR
    runner = _runner(ch, args)
    if runner is None:
        return EXIT_ERROR
    report = verify_challenge(ch, runner)
    for check in report.checks:
        print(f"  [{'ok' if check.ok else 'FAILED':6}] {check.name}: {check.detail}")
    for issue in report.static_issues:
        print(f"  {issue}")
    print(f"{ch.spec.id}: {'VERIFIED' if report.solvable else 'NOT VERIFIED'}")
    _write_outputs(report, args.json, args.markdown)
    return EXIT_OK if report.solvable else EXIT_FAIL


def cmd_evaluate(args) -> int:
    ch = _load(args.challenge)
    if ch is None:
        return EXIT_ERROR
    runner = make_runner(ch, "docker", args.image)
    try:
        runner.check_available()  # type: ignore[attr-defined]
    except DockerUnavailable as exc:
        _err(f"{exc}. Submissions are never executed without Docker isolation.")
        return EXIT_ERROR
    try:
        report = evaluate_submission(ch, Path(args.submission), runner, include_hidden=not args.public_only)
    except SubmissionRejected as exc:
        _err(f"submission rejected: {exc}")
        return EXIT_FAIL
    except UnsafeRunnerError as exc:  # pragma: no cover - guarded above
        _err(str(exc))
        return EXIT_ERROR
    if args.redact_hidden:
        report = report.redacted()
    _print_evaluation(report)
    _write_outputs(report, args.json, args.markdown)
    return EXIT_OK if report.passed else EXIT_FAIL


def cmd_export(args) -> int:
    ch = _load(args.challenge)
    if ch is None:
        return EXIT_ERROR
    result = validate_challenge(ch)
    if not result.ok:
        _err("refusing to export a challenge that fails validation; run `taskforge validate`")
        return EXIT_FAIL
    try:
        files = export_challenge(ch, Path(args.out))
    except FileExistsError as exc:
        _err(str(exc))
        return EXIT_ERROR
    print(f"exported {len(files)} files to {args.out}")
    return EXIT_OK


def cmd_new(args) -> int:
    try:
        dest = scaffold_challenge(args.id, args.title, Path(args.dest), args.template)
    except (ValueError, FileExistsError) as exc:
        _err(str(exc))
        return EXIT_ERROR
    print(f"created {dest}")
    print(f"next: taskforge validate {dest} && taskforge verify {dest}")
    return EXIT_OK


def cmd_doctor(args) -> int:
    runner = DockerRunner(image=args.image)
    try:
        runner.check_available()
    except DockerUnavailable as exc:
        print(f"docker: NOT READY — {exc}")
        return EXIT_ERROR
    print(f"docker: ready (image {args.image})")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="taskforge", description="Author, verify and grade software engineering challenges."
    )
    p.add_argument("--version", action="version", version=f"taskforge {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("list", help="list challenges in a directory")
    s.add_argument("--root", default="challenges")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("validate", help="static validation (no code is executed)")
    s.add_argument("challenges", nargs="+")
    s.set_defaults(func=cmd_validate)

    def add_runner_opts(sp):
        sp.add_argument("--runner", choices=["docker", "local"], default="docker")
        sp.add_argument("--unsafe-local", action="store_true", help="confirm running without isolation")
        sp.add_argument("--image", default=None, help=f"runtime image (default: {DEFAULT_IMAGE})")

    def add_output_opts(sp):
        sp.add_argument("--json", metavar="FILE", help="write the full report as JSON")
        sp.add_argument("--markdown", metavar="FILE", help="write a Markdown report")

    s = sub.add_parser("verify", help="prove the reference passes and the starter fails as intended")
    s.add_argument("challenge")
    add_runner_opts(s)
    add_output_opts(s)
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("evaluate", help="grade a submission directory (always inside Docker)")
    s.add_argument("challenge")
    s.add_argument("submission")
    s.add_argument("--image", default=None)
    s.add_argument("--public-only", action="store_true", help="run only public tests")
    s.add_argument("--redact-hidden", action="store_true", help="hide hidden-test details (candidate-facing)")
    add_output_opts(s)
    s.set_defaults(func=cmd_evaluate)

    s = sub.add_parser("export", help="write the candidate bundle (starter + public tests + instructions)")
    s.add_argument("challenge")
    s.add_argument("out")
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("new", help="scaffold a new challenge from a template")
    s.add_argument("id")
    s.add_argument("--title", required=True)
    s.add_argument("--dest", default="challenges")
    s.add_argument("--template", default="python-module", choices=available_templates())
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("doctor", help="check that Docker and the runtime image are ready")
    s.add_argument("--image", default=DEFAULT_IMAGE)
    s.set_defaults(func=cmd_doctor)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
