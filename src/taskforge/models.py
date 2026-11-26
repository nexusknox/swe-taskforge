"""Pydantic models for challenge definitions (``challenge.yaml``).

The schema is deliberately strict (``extra="forbid"``): a typo in a field name
is an error, not a silently ignored key. Cross-field rules that can be checked
without touching the filesystem live in ``ChallengeSpec._check_consistency``;
filesystem checks live in :mod:`taskforge.validate`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from .paths import UnsafePathError, normalize_rel_path, validate_glob

SLUG_RE = r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$"
REQUIREMENT_ID_RE = r"^R[0-9]{1,3}$"
CRITERION_ID_RE = r"^AC[0-9]{1,3}$"
SEMVER_RE = r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$"

_TEST_REF_RE = re.compile(
    r"^(?P<suite>public|hidden)/(?P<file>[^:]+\.py)"
    r"::(?P<first>[A-Za-z_][A-Za-z0-9_]*)(?:::(?P<second>[A-Za-z_][A-Za-z0-9_]*))?$"
)


def _rel_path(value: str) -> str:
    try:
        return normalize_rel_path(value)
    except UnsafePathError as exc:
        raise ValueError(str(exc)) from exc


def _glob(value: str) -> str:
    try:
        return validate_glob(value)
    except UnsafePathError as exc:
        raise ValueError(str(exc)) from exc


RelPath = Annotated[str, AfterValidator(_rel_path)]
GlobPattern = Annotated[str, AfterValidator(_glob)]


class Difficulty(str, Enum):
    beginner = "beginner"
    intermediate = "intermediate"
    advanced = "advanced"
    expert = "expert"


class Category(str, Enum):
    security = "security"
    authorization = "authorization"
    authentication = "authentication"
    api_integration = "api-integration"
    reliability = "reliability"
    data_validation = "data-validation"
    business_logic = "business-logic"
    concurrency = "concurrency"
    performance = "performance"
    debugging = "debugging"
    testing = "testing"


@dataclass(frozen=True)
class TestRef:
    """A reference to a test in a challenge's public or hidden suite.

    Written in ``challenge.yaml`` as ``<suite>/<file>::<test>`` or
    ``<suite>/<file>::<Class>::<test>``, e.g.
    ``public/test_tokens.py::test_rejects_tampered_signature``.
    """

    __test__ = False  # stop pytest from collecting this class

    suite: Literal["public", "hidden"]
    file: str
    cls: str | None
    func: str

    @classmethod
    def parse(cls, raw: str) -> TestRef:
        match = _TEST_REF_RE.match(raw.strip())
        if not match:
            raise ValueError(
                f"invalid test reference {raw!r}; expected 'public|hidden/<path>.py::<test>' or '...::<Class>::<test>'"
            )
        file = _rel_path(match["file"])
        if not file.rsplit("/", 1)[-1].startswith("test_"):
            raise ValueError(f"test files must be named test_*.py: {raw!r}")
        first, second = match["first"], match["second"]
        test_cls, func = (first, second) if second else (None, first)
        if not func.startswith("test"):
            raise ValueError(f"test functions must start with 'test': {raw!r}")
        if test_cls is not None and not test_cls.startswith("Test"):
            raise ValueError(f"test classes must start with 'Test': {raw!r}")
        return cls(suite=match["suite"], file=file, cls=test_cls, func=func)  # type: ignore[arg-type]

    @property
    def workspace_file(self) -> str:
        """Path of the test file inside an assembled workspace."""
        return f"tests/{self.suite}/{self.file}"

    @property
    def nodeid(self) -> str:
        """pytest node id inside an assembled workspace (without parametrisation)."""
        middle = f"{self.cls}::" if self.cls else ""
        return f"{self.workspace_file}::{middle}{self.func}"

    def __str__(self) -> str:
        middle = f"{self.cls}::" if self.cls else ""
        return f"{self.suite}/{self.file}::{middle}{self.func}"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class Requirement(StrictModel):
    id: Annotated[str, Field(pattern=REQUIREMENT_ID_RE)]
    text: Annotated[str, Field(min_length=10, max_length=2000)]


class AcceptanceCriterion(StrictModel):
    id: Annotated[str, Field(pattern=CRITERION_ID_RE)]
    title: Annotated[str, Field(min_length=5, max_length=200)]
    description: Annotated[str, Field(min_length=10, max_length=4000)]
    requirements: list[str] = Field(default_factory=list)
    tests: Annotated[list[str], Field(min_length=1)]

    @field_validator("tests")
    @classmethod
    def _parse_tests(cls, value: list[str]) -> list[str]:
        refs = [TestRef.parse(v) for v in value]
        rendered = [str(r) for r in refs]
        if len(set(rendered)) != len(rendered):
            raise ValueError("duplicate test reference within criterion")
        return rendered

    @property
    def test_refs(self) -> list[TestRef]:
        return [TestRef.parse(t) for t in self.tests]

    @property
    def visibility(self) -> Literal["public", "hidden", "mixed"]:
        suites = {r.suite for r in self.test_refs}
        if suites == {"public"}:
            return "public"
        if suites == {"hidden"}:
            return "hidden"
        return "mixed"


class Environment(StrictModel):
    image: str | None = Field(
        default=None,
        description="Runtime image override; defaults to the toolkit's runtime image.",
    )
    python_path: list[RelPath] = Field(default_factory=lambda: ["src"])
    timeout_seconds: Annotated[int, Field(ge=5, le=900)] = 60
    memory_mb: Annotated[int, Field(ge=64, le=4096)] = 512
    cpus: Annotated[float, Field(gt=0, le=4)] = 1.0
    pids_limit: Annotated[int, Field(ge=16, le=1024)] = 128


class Layout(StrictModel):
    starter: RelPath = "starter"
    reference: RelPath = "reference"
    public_tests: RelPath = "tests/public"
    hidden_tests: RelPath = "tests/hidden"
    support: RelPath | None = Field(
        default=None,
        description="Optional test-support code shared by public and hidden tests "
        "(e.g. fakes). Shipped to candidates; copied to tests/support.",
    )


class StarterExpectation(StrictModel):
    criterion: Annotated[str, Field(pattern=CRITERION_ID_RE)]
    message_pattern: str | None = Field(
        default=None,
        description="Regex that at least one failing test's message must match, "
        "proving the starter fails for the intended reason.",
    )

    @field_validator("message_pattern")
    @classmethod
    def _compiles(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError(f"invalid regex: {exc}") from exc
        return value


class Verification(StrictModel):
    reference_runs: Annotated[int, Field(ge=1, le=20)] = 3
    starter_runs: Annotated[int, Field(ge=1, le=20)] = 2
    expected_starter_failures: Annotated[list[StarterExpectation], Field(min_length=1)]


class ChallengeSpec(StrictModel):
    schema_version: Literal[1]
    id: Annotated[str, Field(pattern=SLUG_RE)]
    title: Annotated[str, Field(min_length=5, max_length=120)]
    version: Annotated[str, Field(pattern=SEMVER_RE)]
    difficulty: Difficulty
    categories: Annotated[list[Category], Field(min_length=1)]
    estimated_minutes: Annotated[int, Field(ge=5, le=600)]
    summary: Annotated[str, Field(min_length=10, max_length=300)]
    description: Annotated[str, Field(min_length=50)]
    requirements: Annotated[list[Requirement], Field(min_length=1)]
    constraints: list[Annotated[str, Field(min_length=5)]] = Field(default_factory=list)
    editable_paths: Annotated[list[GlobPattern], Field(min_length=1)]
    acceptance_criteria: Annotated[list[AcceptanceCriterion], Field(min_length=1)]
    environment: Environment = Field(default_factory=Environment)
    layout: Layout = Field(default_factory=Layout)
    verification: Verification

    @model_validator(mode="after")
    def _check_consistency(self) -> ChallengeSpec:
        errors: list[str] = []

        def dupes(values: list[str]) -> list[str]:
            seen: set[str] = set()
            return sorted({v for v in values if v in seen or seen.add(v)})  # type: ignore[func-returns-value]

        req_ids = [r.id for r in self.requirements]
        crit_ids = [c.id for c in self.acceptance_criteria]
        if d := dupes(req_ids):
            errors.append(f"duplicate requirement ids: {d}")
        if d := dupes(crit_ids):
            errors.append(f"duplicate criterion ids: {d}")
        if d := dupes([c.value for c in self.categories]):
            errors.append(f"duplicate categories: {d}")

        covered: set[str] = set()
        for crit in self.acceptance_criteria:
            unknown = set(crit.requirements) - set(req_ids)
            if unknown:
                errors.append(f"{crit.id} references unknown requirements {sorted(unknown)}")
            covered.update(crit.requirements)
        uncovered = [r for r in req_ids if r not in covered]
        if uncovered:
            errors.append(f"requirements not covered by any criterion: {uncovered}")

        all_tests = [t for c in self.acceptance_criteria for t in c.tests]
        if d := dupes(all_tests):
            errors.append(f"tests mapped to more than one criterion: {d}")
        if not any(t.startswith("public/") for t in all_tests):
            errors.append("at least one public test is required so candidates get feedback")

        expected = [e.criterion for e in self.verification.expected_starter_failures]
        if d := dupes(expected):
            errors.append(f"duplicate expected_starter_failures: {d}")
        unknown_expected = set(expected) - set(crit_ids)
        if unknown_expected:
            errors.append(f"expected_starter_failures reference unknown criteria {sorted(unknown_expected)}")

        layout_dirs = [
            self.layout.starter,
            self.layout.reference,
            self.layout.public_tests,
            self.layout.hidden_tests,
        ] + ([self.layout.support] if self.layout.support else [])
        if d := dupes(layout_dirs):
            errors.append(f"layout directories must be distinct: {d}")

        if errors:
            raise ValueError("; ".join(errors))
        return self

    # Convenience accessors -------------------------------------------------
    def criterion(self, criterion_id: str) -> AcceptanceCriterion:
        for crit in self.acceptance_criteria:
            if crit.id == criterion_id:
                return crit
        raise KeyError(criterion_id)

    @property
    def expected_failure_ids(self) -> set[str]:
        return {e.criterion for e in self.verification.expected_starter_failures}
