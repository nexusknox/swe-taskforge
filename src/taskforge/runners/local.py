"""Run tests directly on the host. NOT a sandbox.

Exists for challenge *authors* iterating on their own trusted starter and
reference code when Docker is unavailable. The evaluation entry point refuses
to use this runner for submissions (see taskforge.evaluate), and the CLI
requires ``--unsafe-local`` to select it.

It still applies a timeout (killing the process group) and bounded output
capture, but provides no filesystem, network, memory or process isolation.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time

from ..harness import HARNESS_CONFIG, HARNESS_SCRIPT
from .base import (
    STARTUP_GRACE_SECONDS,
    BoundedReader,
    RunOutcome,
    RunRequest,
    count_result_lines,
    harness_args,
    parse_harness_output,
)


class LocalRunner:
    name = "local"
    isolated = False

    def __init__(self, python: str | None = None):
        self.python = python or sys.executable

    def run(self, request: RunRequest) -> RunOutcome:
        outcome = RunOutcome(runner=self.name, isolated=False, image=None, payload=None)
        outcome.notes.append("ran without isolation (local runner)")
        with tempfile.TemporaryDirectory(prefix="taskforge-scratch-") as scratch:
            cmd = [
                self.python,
                "-I",
                *harness_args(
                    request,
                    workdir=str(request.workspace),
                    scratch=scratch,
                    script=str(HARNESS_SCRIPT),
                    config=str(HARNESS_CONFIG),
                    reap=False,  # never kill(-1) on a host
                ),
            ]
            started = time.monotonic()
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
            )
            reader = BoundedReader(proc.stdout)  # type: ignore[arg-type]
            try:
                proc.wait(timeout=request.limits.timeout_seconds + STARTUP_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                outcome.host_timed_out = True
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            output = reader.result()
            outcome.wall_seconds = round(time.monotonic() - started, 3)
        outcome.container_exit_code = proc.returncode
        outcome.raw_output_tail = output[-8192:]
        outcome.payload = parse_harness_output(output)
        outcome.result_lines_seen = count_result_lines(output)
        return outcome
