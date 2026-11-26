"""Regression: on Windows, test processes started without SYSTEMROOT crash while
importing asyncio (WinError 10106), so every local run was reported as "crashed".
Found running the suite on Windows; these tests guard the fix on any OS."""

import importlib.util

from taskforge.harness import HARNESS_SCRIPT
from taskforge.runners.local import host_env

WINDOWS_ENV = {"PATH": r"C:\Python", "SYSTEMROOT": r"C:\Windows", "WINDIR": r"C:\Windows", "SECRET_TOKEN": "x"}


def load_harness():
    spec = importlib.util.spec_from_file_location("taskforge_harness_under_test", HARNESS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_harness_child_env_passes_windows_essentials_only_on_windows():
    harness = load_harness()
    win = harness.child_env("/w", "/s", ["src"], environ=WINDOWS_ENV, os_name="nt")
    assert win["SYSTEMROOT"] == r"C:\Windows" and win["WINDIR"] == r"C:\Windows"
    assert "SECRET_TOKEN" not in win  # nothing else leaks from the host
    posix = harness.child_env("/w", "/s", ["src"], environ=WINDOWS_ENV, os_name="posix")
    assert "SYSTEMROOT" not in posix and "SECRET_TOKEN" not in posix
    assert posix["TEMP"] == posix["TMP"] == posix["TMPDIR"] == "/s"


def test_local_runner_host_env_passes_windows_essentials_only_on_windows():
    win = host_env(WINDOWS_ENV, os_name="nt")
    assert win == {"PATH": r"C:\Python", "SYSTEMROOT": r"C:\Windows", "WINDIR": r"C:\Windows"}
    assert host_env(WINDOWS_ENV, os_name="posix") == {"PATH": r"C:\Python"}
