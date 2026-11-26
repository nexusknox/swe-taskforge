"""Runner interface shared by the Docker and local runners."""

from __future__ import annotations

import base64
import binascii
import json
import threading
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Protocol

from ..harness import HARNESS_SCRIPT

MARKER = "TASKFORGE-RESULT:"
STARTUP_GRACE_SECONDS = 30.0
HOST_OUTPUT_CAP = 1024 * 1024


@dataclass(frozen=True)
class RunLimits:
    timeout_seconds: float
    memory_mb: int = 512
    cpus: float = 1.0
    pids_limit: int = 128


@dataclass(frozen=True)
class RunRequest:
    workspace: Path
    test_paths: list[str]
    python_path: list[str]
    limits: RunLimits


@dataclass
class HarnessPayload:
    pytest_exit_code: int | None
    timed_out: bool
    duration_seconds: float
    junit_xml: str | None
    junit_too_large: bool
    output_tail: str
    output_truncated: bool


@dataclass
class RunOutcome:
    """What a runner observed. Interpretation happens in taskforge.results."""

    runner: str
    isolated: bool
    image: str | None
    payload: HarnessPayload | None
    host_timed_out: bool = False
    oom_killed: bool = False
    container_exit_code: int | None = None
    infrastructure_error: str | None = None
    raw_output_tail: str = ""
    result_lines_seen: int = 0  # >1 means something other than the harness printed a result line
    wall_seconds: float = 0.0
    notes: list[str] = field(default_factory=list)


class Runner(Protocol):
    name: str
    isolated: bool

    def run(self, request: RunRequest) -> RunOutcome: ...


class BoundedReader:
    """Drain a pipe on a thread, keeping only the last ``cap`` bytes.

    Prevents a submission that floods stdout from exhausting host memory or
    disk, while still capturing the harness result line (always printed last).
    """

    def __init__(self, stream: IO[bytes], cap: int = HOST_OUTPUT_CAP):
        self._stream = stream
        self._chunks: deque[bytes] = deque()
        self._size = 0
        self._cap = cap
        self.total_bytes = 0
        self._thread = threading.Thread(target=self._drain, daemon=True)
        self._thread.start()

    def _drain(self) -> None:
        for chunk in iter(lambda: self._stream.read(65536), b""):
            self.total_bytes += len(chunk)
            self._chunks.append(chunk)
            self._size += len(chunk)
            while self._size > self._cap and len(self._chunks) > 1:
                self._size -= len(self._chunks.popleft())

    def result(self, timeout: float = 10.0) -> str:
        self._thread.join(timeout)
        data = b"".join(self._chunks)[-self._cap :]
        return data.decode("utf-8", "replace")


def count_result_lines(output: str) -> int:
    return sum(1 for line in output.splitlines() if line.startswith(MARKER))


def parse_harness_output(output: str) -> HarnessPayload | None:
    """Extract the *last* result line. Earlier (forged) lines are ignored."""
    for line in reversed(output.splitlines()):
        if line.startswith(MARKER):
            try:
                data = json.loads(base64.b64decode(line[len(MARKER) :], validate=True))
                return HarnessPayload(
                    pytest_exit_code=data["pytest_exit_code"],
                    timed_out=bool(data["timed_out"]),
                    duration_seconds=float(data["duration_seconds"]),
                    junit_xml=data["junit_xml"],
                    junit_too_large=bool(data["junit_too_large"]),
                    output_tail=str(data["output_tail"]),
                    output_truncated=bool(data["output_truncated"]),
                )
            except (binascii.Error, ValueError, KeyError, TypeError):
                return None
    return None


def harness_args(request: RunRequest, *, workdir: str, scratch: str, script: str, config: str, reap: bool) -> list[str]:
    args = [
        script,
        "--workdir",
        workdir,
        "--scratch",
        scratch,
        "--config",
        config,
        "--timeout",
        str(request.limits.timeout_seconds),
    ]
    for p in request.python_path:
        args += ["--python-path", p]
    if reap:
        args.append("--reap")
    return [*args, "--", *request.test_paths]


__all__ = [
    "HARNESS_SCRIPT",
    "BoundedReader",
    "HarnessPayload",
    "RunLimits",
    "RunOutcome",
    "RunRequest",
    "Runner",
    "count_result_lines",
    "harness_args",
    "parse_harness_output",
]
