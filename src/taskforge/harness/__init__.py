"""Files mounted read-only into the sandbox. Do not import harness.py from the host."""

from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
HARNESS_SCRIPT = HARNESS_DIR / "harness.py"
HARNESS_CONFIG = HARNESS_DIR / "pytest.ini"
