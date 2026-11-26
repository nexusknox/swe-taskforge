"""Run a workspace's tests inside a locked-down Docker container.

Isolation applied to every run (see docs/SECURITY.md for the threat model):

==========================  ===================================================
``--network none``          no network access at all
``--read-only``             immutable root filesystem
``/work`` bind, read-only   candidate code cannot modify tests or itself
``/tmp`` tmpfs, 64 MiB      the only writable location; size-capped, noexec
``--user 65534:65534``      unprivileged ``nobody``
``--cap-drop ALL``          no Linux capabilities
``no-new-privileges``       setuid binaries cannot elevate
``--memory`` = swap         hard memory cap, no swap
``--pids-limit``            fork-bomb protection
``--cpus``                  CPU quota
``--ulimit nofile/fsize``   file descriptor and file size caps
host-side timeout           ``docker kill`` if the container outlives its budget
==========================  ===================================================
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import uuid

from ..harness import HARNESS_DIR
from .base import (
    STARTUP_GRACE_SECONDS,
    BoundedReader,
    RunOutcome,
    RunRequest,
    count_result_lines,
    harness_args,
    parse_harness_output,
)

DEFAULT_IMAGE = "taskforge-runtime:latest"


class DockerUnavailable(RuntimeError):
    pass


class DockerRunner:
    name = "docker"
    isolated = True

    def __init__(self, image: str = DEFAULT_IMAGE, docker_bin: str | None = None):
        self.image = image
        self.docker = docker_bin or shutil.which("docker") or "docker"

    # ------------------------------------------------------------------ checks
    def check_available(self) -> None:
        """Raise DockerUnavailable with an actionable message if runs would fail."""
        if shutil.which(self.docker) is None:
            raise DockerUnavailable("docker CLI not found on PATH")
        probe = subprocess.run(
            [self.docker, "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if probe.returncode != 0:
            raise DockerUnavailable(f"docker daemon not reachable: {probe.stderr.strip()}")
        image = subprocess.run(
            [self.docker, "image", "inspect", self.image],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if image.returncode != 0:
            raise DockerUnavailable(
                f"runtime image {self.image!r} not found; build it with scripts/build_runtime_image.sh"
            )

    # --------------------------------------------------------------------- run
    def command(self, request: RunRequest, container_name: str) -> list[str]:
        limits = request.limits
        memory = f"{int(limits.memory_mb)}m"
        return [
            self.docker,
            "run",
            "--name",
            container_name,
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777",  # noqa: S108 - container tmpfs, not host /tmp
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "65534:65534",
            "--memory",
            memory,
            "--memory-swap",
            memory,
            "--cpus",
            str(limits.cpus),
            "--pids-limit",
            str(limits.pids_limit),
            "--ulimit",
            "nofile=256:256",
            "--ulimit",
            "fsize=67108864:67108864",
            "--mount",
            f"type=bind,source={request.workspace},target=/work,readonly",
            "--mount",
            f"type=bind,source={HARNESS_DIR},target=/harness,readonly",
            "--workdir",
            "/work",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            "--label",
            "org.taskforge.run=1",
            self.image,
            "python",
            "-I",
            *harness_args(
                request,
                workdir="/work",
                scratch="/tmp/taskforge",  # noqa: S108 - inside the container's private tmpfs
                script="/harness/harness.py",
                config="/harness/pytest.ini",
                reap=True,
            ),
        ]

    def run(self, request: RunRequest) -> RunOutcome:
        name = f"taskforge-{uuid.uuid4().hex[:12]}"
        outcome = RunOutcome(runner=self.name, isolated=True, image=self.image, payload=None)
        started = time.monotonic()
        try:
            proc = subprocess.Popen(
                self.command(request, name),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            outcome.infrastructure_error = f"could not start docker: {exc}"
            return outcome

        reader = BoundedReader(proc.stdout)  # type: ignore[arg-type]
        try:
            proc.wait(timeout=request.limits.timeout_seconds + STARTUP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            outcome.host_timed_out = True
            outcome.notes.append("container exceeded the host-side deadline and was killed")
            self._quiet([self.docker, "kill", name])
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        finally:
            output = reader.result()
            outcome.wall_seconds = round(time.monotonic() - started, 3)
            state = self._inspect_state(name)
            self._quiet([self.docker, "rm", "-f", name])

        outcome.raw_output_tail = output[-8192:]
        outcome.container_exit_code = proc.returncode
        if state is not None:
            outcome.oom_killed = bool(state.get("OOMKilled"))
            outcome.container_exit_code = state.get("ExitCode", proc.returncode)
        outcome.payload = parse_harness_output(output)
        outcome.result_lines_seen = count_result_lines(output)
        if outcome.payload is None and state is None and not outcome.host_timed_out:
            # The container never existed: docker itself failed (bad image, daemon down...).
            outcome.infrastructure_error = f"docker run failed (exit {proc.returncode}): {output[-2000:].strip()}"
        return outcome

    # ----------------------------------------------------------------- helpers
    def _inspect_state(self, name: str) -> dict | None:
        res = subprocess.run(
            [self.docker, "inspect", "--format", "{{json .State}}", name],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.returncode != 0:
            return None
        try:
            return json.loads(res.stdout)
        except json.JSONDecodeError:
            return None

    def _quiet(self, cmd: list[str]) -> None:
        subprocess.run(cmd, capture_output=True, timeout=60)
