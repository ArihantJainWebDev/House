"""Offline M02 boundary checks for tracked files and Python import layers."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_CODE_SUFFIXES = {".py", ".pyi", ".pyw"}
_SECRET_PATTERNS = (
    re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}\b"),
)
_FIXTURE_ASSIGNMENT = re.compile(
    r"(?is)[\"']?(?:api[_-]?key|password|token|secret)[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']"
)
_FICTIONAL_PREFIXES = ("fictional-", "placeholder-", "test-", "dummy-", "redacted-")
_LEGACY_IMPORT = re.compile(
    r"(?im)^\s*(?:from|import)\s+"
    r"(?:legacy[_-]?mellow|mellow[_-]?legacy|mellow[_-]?v(?:0|1)|"
    r"import[_-]?from[_-]?(?:old|legacy))\b"
)
_M02_DOMAIN_PACKAGES = (
    "mellow.memory",
    "mellow.retrieval",
    "mellow.privacy",
    "mellow.profile",
    "mellow.quota",
    "mellow.backup",
)
_FORBIDDEN_INFRASTRUCTURE = (
    "mellow.adapters",
    "mellow.bootstrap",
    "mellow.interfaces",
)


@dataclass(frozen=True, slots=True)
class ScanViolation:
    """A safe violation description that never includes matched secret text."""

    path: str
    rule: str


def _tracked_paths(root: Path) -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    paths: list[Path] = []
    for raw in result.stdout.split(b"\0"):
        if raw:
            paths.append(root / Path(raw.decode("utf-8")))
    return paths


def _is_fixture(path: Path, root: Path) -> bool:
    parts = path.relative_to(root).parts
    return any(parts[index : index + 2] == ("tests", "fixtures") for index in range(len(parts) - 1))


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def scan_text(path: Path, text: str, *, fixture: bool = False) -> list[ScanViolation]:
    """Scan one text value; matched values are intentionally never returned."""
    violations: list[ScanViolation] = []
    plaintext_found = False
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            violations.append(ScanViolation(path.as_posix(), "plaintext-secret-pattern"))
            plaintext_found = True
            break
    if fixture and not plaintext_found:
        for match in _FIXTURE_ASSIGNMENT.finditer(text):
            if not match.group(1).lower().startswith(_FICTIONAL_PREFIXES):
                violations.append(ScanViolation(path.as_posix(), "non-fictional-fixture-secret"))
                break
    if path.suffix.lower() in _CODE_SUFFIXES and _LEGACY_IMPORT.search(text):
        violations.append(ScanViolation(path.as_posix(), "legacy-import-reference"))
    return violations


def scan_tracked_files(root: Path) -> list[ScanViolation]:
    """Reject secret-shaped fixture values and forbidden import references."""
    violations: list[ScanViolation] = []
    for path in _tracked_paths(root):
        text = _read_text(path)
        if text is not None:
            violations.extend(scan_text(path, text, fixture=_is_fixture(path, root)))
    return violations


def _module_name(path: Path, source_root: Path) -> str:
    relative = path.relative_to(source_root).with_suffix("")
    return ".".join(("mellow", *relative.parts))


def check_m02_import_layers(root: Path) -> list[ScanViolation]:
    """Ensure M02 domain packages do not name concrete infrastructure."""
    source_root = root / "src" / "mellow"
    violations: list[ScanViolation] = []
    for package in _M02_DOMAIN_PACKAGES:
        package_path = source_root.joinpath(*package.split(".")[1:])
        if not package_path.exists():
            continue
        for path in package_path.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                imported: str | None = None
                if isinstance(node, ast.Import):
                    imported = node.names[0].name if node.names else None
                elif isinstance(node, ast.ImportFrom):
                    imported = node.module
                if imported and any(
                    imported == forbidden or imported.startswith(forbidden + ".")
                    for forbidden in _FORBIDDEN_INFRASTRUCTURE
                ):
                    violations.append(ScanViolation(_module_name(path, source_root), "m02-domain-import-layer"))
                    break
    return violations


def run(root: Path) -> int:
    violations = scan_tracked_files(root) + check_m02_import_layers(root)
    if violations:
        for violation in violations:
            print(f"{violation.rule}: {violation.path}", file=sys.stderr)
        return 1
    print("M02 scaffolding checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(run(Path(__file__).resolve().parents[1]))
