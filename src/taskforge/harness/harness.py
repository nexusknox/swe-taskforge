"""In-sandbox test harness. Standard library only; runs as ``python -I harness.py``.

Responsibilities:

1. Run pytest as a *child process* (candidate code is imported only there),
   with a sanitised environment and the toolkit's own pytest config, so
   candidate-supplied configuration can never apply.
2. Enforce a wall-clock timeout by killing the child's whole process group.
3. Optionally (``--reap``, only when running as PID 1 in a container) kill
   every remaining process before reporting, so nothing the candidate spawned
   can write to stdout after the result line.
4. Emit exactly one machine-readable line, last:
   ``TASKFORGE-RESULT:<base64(json)>`` containing the pytest exit code, the
   JUnit XML (size-capped) and the tail of pytest's output.

``-I`` (isolated mode) means the harness itself ignores PYTHONPATH, the user
site directory and the current directory, so candidate files cannot shadow
the stdlib modules imported here.
"""

import argparse
import base64
import json
import os
import signal
import subprocess
import sys
import time

MARKER = "TASKFORGE-RESULT:"
MAX_JUNIT_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_TAIL = 64 * 1024


def _read_capped(path, limit, tail=False):
    try:
        size = os.path.getsize(path)
    except OSError:
        return None, False
    with open(path, "rb") as fh:
        if size > limit:
            if not tail:
                return None, True
            fh.seek(size - limit)
        return fh.read(limit).decode("utf-8", "replace"), size > limit


# Windows cannot start networking/crypto without these (importing asyncio fails
# with WinError 10106), so they are passed through on Windows only.
WINDOWS_REQUIRED_ENV = ("SYSTEMROOT", "WINDIR")


def child_env(workdir, scratch, python_path, environ=None, os_name=None):
    """Minimal, deterministic environment for the pytest child process."""
    environ = os.environ if environ is None else environ
    os_name = os.name if os_name is None else os_name
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": scratch,
        "TMPDIR": scratch,
        "TEMP": scratch,
        "TMP": scratch,
        "LANG": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTHONPATH": os.pathsep.join(os.path.join(workdir, p) for p in python_path),
    }
    if os_name == "nt":
        env.update({k: environ[k] for k in WINDOWS_REQUIRED_ENV if k in environ})
    return env


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--python-path", action="append", default=[])
    parser.add_argument("--reap", action="store_true")
    parser.add_argument("tests", nargs="+")
    args = parser.parse_args(argv)

    os.makedirs(args.scratch, mode=0o700, exist_ok=True)
    junit_path = os.path.join(args.scratch, "junit.xml")
    log_path = os.path.join(args.scratch, "pytest-output.log")

    env = child_env(args.workdir, args.scratch, args.python_path)
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-c",
        args.config,
        "--rootdir",
        args.workdir,
        "-p",
        "no:cacheprovider",
        "--import-mode=importlib",
        # One broken module must not hide results for every other test.
        "--continue-on-collection-errors",
        "--junitxml=" + junit_path,
        "--tb=short",
        "--color=no",
        "-q",
        *args.tests,
    ]

    started = time.monotonic()
    timed_out = False
    with open(log_path, "wb") as log:
        child = subprocess.Popen(
            cmd,
            cwd=args.workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            exit_code = child.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            exit_code = child.wait()
    duration = time.monotonic() - started

    if args.reap and os.getpid() == 1:
        # PID 1 in its own PID namespace: kill(-1) reaches every other process
        # in the container (including ones that escaped the process group).
        try:
            os.kill(-1, signal.SIGKILL)
        except OSError:
            pass

    junit, junit_truncated = _read_capped(junit_path, MAX_JUNIT_BYTES)
    output, output_truncated = _read_capped(log_path, MAX_OUTPUT_TAIL, tail=True)
    payload = {
        "harness_version": 1,
        "pytest_exit_code": exit_code,
        "timed_out": timed_out,
        "duration_seconds": round(duration, 3),
        "junit_xml": junit,
        "junit_too_large": junit_truncated,
        "output_tail": output or "",
        "output_truncated": output_truncated,
    }
    encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    sys.stdout.write("\n" + MARKER + encoded + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
