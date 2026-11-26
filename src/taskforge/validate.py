"""Static (no code execution) validation of a challenge on disk.

The schema in :mod:`taskforge.models` checks the YAML in isolation. This module
checks the YAML against the files it describes:

* the layout directories exist and contain no symlinks;
* every test referenced by a criterion exists (verified by parsing the test
  file's AST, never by importing it);
* every test that exists is mapped to exactly one criterion, so grading never
  silently ignores a test;
* the reference solution only touches files a candidate is allowed to edit
  (otherwise the challenge is unsolvable as specified);
* hidden tests have not leaked into the starter or the public suite;
* Python sources at least compile.

Dynamic checks (does the reference actually pass? does the starter fail for
the intended reasons?) live in :mod:`taskforge.verify`.
"""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .loader import Challenge
from .models import TestRef
from .paths import iter_tree, matches_any
from .workspace import RESERVED_WORKSPACE_PREFIXES, is_forbidden_submission_name


class Severity(str, Enum):
    error = "error"
    warning = "warning"


@dataclass(frozen=True)
class Issue:
    severity: Severity
    code: str
    message: str

    def __str__(self) -> str:
        return f"[{self.severity.value}] {self.code}: {self.message}"


@dataclass
class ValidationResult:
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.severity is Severity.error for i in self.issues)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.error]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.warning]

    def error(self, code: str, message: str) -> None:
        self.issues.append(Issue(Severity.error, code, message))

    def warn(self, code: str, message: str) -> None:
        self.issues.append(Issue(Severity.warning, code, message))


def discover_test_nodes(source: str) -> set[str]:
    """Return ``test_x`` and ``TestC::test_x`` node names defined in a module.

    Mirrors pytest's default discovery (functions prefixed ``test``, classes
    prefixed ``Test`` without ``__init__``) closely enough for mapping checks.
    """
    tree = ast.parse(source)
    nodes: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
            nodes.add(node.name)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            methods = [n for n in node.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
            if any(m.name == "__init__" for m in methods):
                continue  # pytest refuses to collect classes with __init__
            for method in methods:
                if method.name.startswith("test"):
                    nodes.add(f"{node.name}::{method.name}")
    return nodes


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_tree(result: ValidationResult, label: str, root: Path) -> list[tuple[str, Path]]:
    if not root.exists():
        result.error("layout.missing", f"{label} directory does not exist: {root}")
        return []
    if root.is_symlink() or not root.is_dir():
        result.error("layout.not_directory", f"{label} must be a real directory: {root}")
        return []
    entries = iter_tree(root)
    regular: list[tuple[str, Path]] = []
    for rel, path in entries:
        if path.is_symlink():
            result.error("tree.symlink", f"{label}/{rel} is a symlink; challenge content must be regular files")
        elif not path.is_file():
            result.error("tree.special_file", f"{label}/{rel} is not a regular file")
        elif "__pycache__" in rel.split("/") or rel.endswith(".pyc"):
            result.warn("tree.bytecode", f"{label}/{rel} is compiled bytecode; delete it")
        else:
            regular.append((rel, path))
    return regular


def _compile_sources(result: ValidationResult, label: str, files: list[tuple[str, Path]]) -> None:
    for rel, path in files:
        if not rel.endswith(".py"):
            continue
        try:
            compile(path.read_bytes(), f"{label}/{rel}", "exec", dont_inherit=True)
        except SyntaxError as exc:
            result.error("source.syntax", f"{label}/{rel}: {exc.msg} (line {exc.lineno})")


def validate_challenge(challenge: Challenge) -> ValidationResult:
    spec = challenge.spec
    result = ValidationResult()

    starter = _check_tree(result, "starter", challenge.starter_dir)
    reference = _check_tree(result, "reference", challenge.reference_dir)
    public = _check_tree(result, "public tests", challenge.public_tests_dir)
    hidden = _check_tree(result, "hidden tests", challenge.hidden_tests_dir)
    support = _check_tree(result, "support", challenge.support_dir) if challenge.support_dir else []

    if challenge.starter_dir.is_dir() and not starter:
        result.error("starter.empty", "starter directory is empty")
    if challenge.reference_dir.is_dir() and not reference:
        result.error("reference.empty", "reference directory is empty")

    for label, files in (("starter", starter), ("reference", reference), ("support", support)):
        _compile_sources(result, label, files)
    _compile_sources(result, "public", public)
    _compile_sources(result, "hidden", hidden)

    # --- starter / reference relationship -----------------------------------
    for rel, _ in starter:
        if any(rel == p or rel.startswith(p + "/") for p in RESERVED_WORKSPACE_PREFIXES):
            result.error(
                "starter.reserved_path",
                f"starter/{rel} collides with a path reserved for the test harness",
            )

    starter_map = dict(starter)
    differs = False
    for rel, path in reference:
        if not matches_any(rel, spec.editable_paths):
            result.error(
                "reference.not_editable",
                f"reference/{rel} is outside editable_paths; candidates could not make this change, "
                "so the challenge would be unsolvable",
            )
        if is_forbidden_submission_name(rel):
            result.error(
                "reference.forbidden_name",
                f"reference/{rel} has a name that is always stripped from submissions",
            )
        original = starter_map.get(rel)
        if original is None or _sha256(original) != _sha256(path):
            differs = True
    if reference and not differs:
        result.error("reference.identical", "reference does not change any starter file")

    for pattern in spec.editable_paths:
        if not any(matches_any(rel, [pattern]) for rel, _ in starter + reference):
            result.warn("editable.unused", f"editable path {pattern!r} matches no starter or reference file")

    # --- hidden test leakage -------------------------------------------------
    # Empty files (e.g. __init__.py) are identical everywhere; they leak nothing.
    hidden_hashes = {_sha256(p): rel for rel, p in hidden if p.stat().st_size > 0}
    for label, files in (("starter", starter), ("public", public), ("support", support)):
        for rel, path in files:
            if path.stat().st_size > 0 and _sha256(path) in hidden_hashes:
                result.error(
                    "hidden.leaked",
                    f"{label}/{rel} is identical to hidden/{hidden_hashes[_sha256(path)]}",
                )

    # --- reference solution leakage --------------------------------------------
    changed_reference = {
        _sha256(path): rel
        for rel, path in reference
        if path.stat().st_size > 0 and (rel not in starter_map or _sha256(starter_map[rel]) != _sha256(path))
    }
    for label, files in (("starter", starter), ("public", public), ("support", support)):
        for rel, path in files:
            if path.stat().st_size > 0 and _sha256(path) in changed_reference:
                result.error(
                    "reference.leaked",
                    f"{label}/{rel} is identical to reference/{changed_reference[_sha256(path)]}",
                )

    # --- test mapping --------------------------------------------------------
    suites = {"public": public, "hidden": hidden}
    defined: dict[str, set[str]] = {}  # "public/test_x.py" -> {"test_a", ...}
    for suite, suite_files in suites.items():
        for rel, path in suite_files:
            name = rel.rsplit("/", 1)[-1]
            if not (name.startswith("test_") and name.endswith(".py")):
                continue
            try:
                defined[f"{suite}/{rel}"] = discover_test_nodes(path.read_text(encoding="utf-8"))
            except SyntaxError:
                defined[f"{suite}/{rel}"] = set()  # already reported by _compile_sources

    referenced: set[str] = set()
    for crit in spec.acceptance_criteria:
        for ref in crit.test_refs:
            key = f"{ref.suite}/{ref.file}"
            node = f"{ref.cls}::{ref.func}" if ref.cls else ref.func
            referenced.add(f"{key}::{node}")
            if key not in defined:
                result.error("criteria.unknown_test_file", f"{crit.id}: {ref} -> file {key} not found")
            elif node not in defined[key]:
                result.error("criteria.unknown_test", f"{crit.id}: {ref} -> test not defined in {key}")

    for key, nodes in sorted(defined.items()):
        for node in sorted(nodes):
            if f"{key}::{node}" not in referenced:
                result.error(
                    "tests.unmapped",
                    f"{key}::{node} is not mapped to any acceptance criterion; every test must count toward grading",
                )

    return result


__all__ = ["Issue", "Severity", "TestRef", "ValidationResult", "discover_test_nodes", "validate_challenge"]
