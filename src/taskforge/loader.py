"""Load ``challenge.yaml`` files into validated :class:`ChallengeSpec` objects."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from .models import ChallengeSpec
from .paths import safe_join

SPEC_FILENAME = "challenge.yaml"
MAX_SPEC_BYTES = 256 * 1024


class ChallengeLoadError(Exception):
    """The challenge definition could not be read or failed schema validation."""

    def __init__(self, path: Path, problems: list[str]):
        self.path = path
        self.problems = problems
        super().__init__(f"{path}: " + "; ".join(problems))


@dataclass(frozen=True)
class Challenge:
    """A challenge definition bound to the directory it lives in."""

    spec: ChallengeSpec
    root: Path

    def dir(self, rel: str) -> Path:
        return safe_join(self.root, rel)

    @property
    def starter_dir(self) -> Path:
        return self.dir(self.spec.layout.starter)

    @property
    def reference_dir(self) -> Path:
        return self.dir(self.spec.layout.reference)

    @property
    def public_tests_dir(self) -> Path:
        return self.dir(self.spec.layout.public_tests)

    @property
    def hidden_tests_dir(self) -> Path:
        return self.dir(self.spec.layout.hidden_tests)

    @property
    def support_dir(self) -> Path | None:
        return self.dir(self.spec.layout.support) if self.spec.layout.support else None


def _format_pydantic_errors(exc: ValidationError) -> list[str]:
    problems = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err["loc"]) or "<root>"
        msg = err["msg"].removeprefix("Value error, ")
        problems.append(f"{loc}: {msg}")
    return problems


def load_challenge(path: Path | str) -> Challenge:
    """Load a challenge from its directory (or directly from its YAML file)."""
    path = Path(path)
    spec_path = path / SPEC_FILENAME if path.is_dir() else path
    if not spec_path.is_file():
        raise ChallengeLoadError(spec_path, ["challenge definition not found"])
    if spec_path.is_symlink():
        raise ChallengeLoadError(spec_path, ["challenge definition must not be a symlink"])
    if spec_path.stat().st_size > MAX_SPEC_BYTES:
        raise ChallengeLoadError(spec_path, [f"file larger than {MAX_SPEC_BYTES} bytes"])

    try:
        # safe_load: never constructs arbitrary Python objects.
        data = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ChallengeLoadError(spec_path, [f"invalid YAML: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ChallengeLoadError(spec_path, ["top level must be a mapping"])

    try:
        spec = ChallengeSpec.model_validate(data)
    except ValidationError as exc:
        raise ChallengeLoadError(spec_path, _format_pydantic_errors(exc)) from exc

    root = spec_path.parent.resolve()
    if root.name != spec.id:
        raise ChallengeLoadError(spec_path, [f"directory name {root.name!r} must match challenge id {spec.id!r}"])
    return Challenge(spec=spec, root=root)


def discover_challenges(root: Path | str) -> list[Path]:
    """Return challenge directories (those containing challenge.yaml) under ``root``."""
    root = Path(root)
    return sorted(p.parent for p in root.glob(f"*/{SPEC_FILENAME}") if not p.is_symlink())
