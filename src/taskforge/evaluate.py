"""Run a challenge against a subject (reference, starter, or a candidate submission)."""

from __future__ import annotations

from pathlib import Path

from .loader import Challenge
from .report import EvaluationReport
from .results import build_report
from .runners import DEFAULT_IMAGE, DockerRunner, LocalRunner, RunLimits, Runner, RunRequest
from .workspace import (
    WORKSPACE_TESTS,
    Intake,
    IntakeLimits,
    build_workspace,
    collect_submission,
    reference_overlay,
)


class UnsafeRunnerError(RuntimeError):
    """Raised when asked to execute untrusted code without isolation."""


def limits_for(challenge: Challenge) -> RunLimits:
    env = challenge.spec.environment
    return RunLimits(
        timeout_seconds=env.timeout_seconds,
        memory_mb=env.memory_mb,
        cpus=env.cpus,
        pids_limit=env.pids_limit,
    )


def make_runner(challenge: Challenge, kind: str = "docker", image: str | None = None) -> Runner:
    if kind == "docker":
        return DockerRunner(image=image or challenge.spec.environment.image or DEFAULT_IMAGE)
    if kind == "local":
        return LocalRunner()
    raise ValueError(f"unknown runner {kind!r}")


def run_subject(
    challenge: Challenge,
    runner: Runner,
    *,
    subject: str,
    subject_label: str,
    overlay: dict[str, Path] | None,
    include_hidden: bool = True,
    intake: Intake | None = None,
) -> EvaluationReport:
    python_path = list(challenge.spec.environment.python_path)
    if challenge.support_dir is not None:
        python_path.append(WORKSPACE_TESTS["support"])
    with build_workspace(challenge, overlay, include_hidden=include_hidden) as ws:
        outcome = runner.run(
            RunRequest(
                workspace=ws.path,
                test_paths=ws.test_paths,
                python_path=python_path,
                limits=limits_for(challenge),
            )
        )
        canary = ws.canary
    return build_report(
        challenge,
        outcome,
        subject=subject,
        subject_label=subject_label,
        include_hidden=include_hidden,
        intake=intake,
        canary=canary,
    )


def run_reference(challenge: Challenge, runner: Runner, run_index: int = 1) -> EvaluationReport:
    return run_subject(
        challenge,
        runner,
        subject="reference",
        subject_label=f"reference solution (run {run_index})",
        overlay=reference_overlay(challenge),
    )


def run_starter(challenge: Challenge, runner: Runner, run_index: int = 1) -> EvaluationReport:
    return run_subject(
        challenge, runner, subject="starter", subject_label=f"unmodified starter (run {run_index})", overlay=None
    )


def evaluate_submission(
    challenge: Challenge,
    submission_dir: Path,
    runner: Runner,
    *,
    include_hidden: bool = True,
    intake_limits: IntakeLimits | None = None,
) -> EvaluationReport:
    """Grade an untrusted submission. Refuses to run without isolation."""
    if not runner.isolated:
        raise UnsafeRunnerError(
            f"runner {runner.name!r} provides no isolation; untrusted submissions must run in Docker"
        )
    overlay, intake = collect_submission(Path(submission_dir), challenge.spec.editable_paths, intake_limits)
    return run_subject(
        challenge,
        runner,
        subject="submission",
        subject_label=str(submission_dir),
        overlay=overlay,
        include_hidden=include_hidden,
        intake=intake,
    )
