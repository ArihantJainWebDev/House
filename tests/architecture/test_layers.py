"""Drive the import-linter contracts for the five architecture rules.

The contracts live in ``pyproject.toml`` under ``[tool.importlinter]``. The clean
tree must satisfy them, and the same contracts, re-pointed at a throwaway
package that breaks every rule, must fail. That second test shows the rules
detect violations rather than passing vacuously.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LINT_IMPORTS = Path(sys.executable).parent / ("lint-imports.exe" if sys.platform == "win32" else "lint-imports")
RULE_NAMES = [
    "Rule 1: interfaces > application > domain > ports > shared",
    "Rule 2: domain does not import adapters",
    "Rule 3: only bootstrap imports adapters",
    "Rule 4: features are independent of each other",
    "Rule 5: shared imports nothing from the project",
]


def _run(cwd: Path, *, pythonpath: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = None
    if pythonpath is not None:
        import os

        env = {**os.environ, "PYTHONPATH": str(pythonpath)}
    return subprocess.run(
        [str(LINT_IMPORTS), "--config", "pyproject.toml"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _status(output: str, rule: str) -> str | None:
    match = re.search(re.escape(rule) + r" (KEPT|BROKEN)", output)
    return match.group(1) if match else None


def _contracts_section() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    start = text.index("[tool.importlinter]")
    return text[start:]


def _write_package(base: Path, files: dict[str, str]) -> None:
    for rel, body in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")


def _linter_config(package: str) -> str:
    return _contracts_section().replace('"mellow', f'"{package}')


def test_all_five_layer_contracts_hold_on_the_real_tree() -> None:
    result = _run(ROOT)
    assert result.returncode == 0, result.stdout + result.stderr
    for rule in RULE_NAMES:
        assert _status(result.stdout, rule) == "KEPT", rule


def test_contracts_detect_violations_of_every_rule(tmp_path: Path) -> None:
    pkg = "badpkg"
    packages = ["interfaces", "application", "domain", "ports", "shared", "adapters", "bootstrap"]
    files = {f"{pkg}/__init__.py": ""}
    files.update({f"{pkg}/{name}/__init__.py": "" for name in packages})
    files.update({f"{pkg}/features/__init__.py": "", f"{pkg}/features/a/__init__.py": "", f"{pkg}/features/b/__init__.py": ""})
    files.update(
        {
            # Rule 1: upward imports (ports -> domain, domain -> interfaces).
            f"{pkg}/ports/up.py": f"import {pkg}.domain\n",
            f"{pkg}/domain/up.py": f"import {pkg}.interfaces\n",
            # Rule 2: domain imports adapters.
            f"{pkg}/domain/concrete.py": f"import {pkg}.adapters\n",
            # Rule 3: application names an adapter.
            f"{pkg}/application/concrete.py": f"import {pkg}.adapters\n",
            # Rule 4: one feature imports another.
            f"{pkg}/features/a/mod.py": f"import {pkg}.features.b\n",
            # Rule 5: shared imports the project.
            f"{pkg}/shared/leak.py": f"import {pkg}.domain\n",
        }
    )
    _write_package(tmp_path, files)
    (tmp_path / "pyproject.toml").write_text(_linter_config(pkg), encoding="utf-8")

    result = _run(tmp_path, pythonpath=tmp_path)

    assert result.returncode != 0, result.stdout
    for rule in RULE_NAMES:
        assert _status(result.stdout, rule) == "BROKEN", f"{rule} not detected:\n{result.stdout}"


def test_contracts_pass_on_a_clean_throwaway_package(tmp_path: Path) -> None:
    pkg = "cleanpkg"
    files = {f"{pkg}/__init__.py": ""}
    for name in ["interfaces", "application", "domain", "ports", "shared", "adapters", "bootstrap", "features"]:
        files[f"{pkg}/{name}/__init__.py"] = ""
    files[f"{pkg}/features/a/__init__.py"] = ""
    files[f"{pkg}/features/b/__init__.py"] = ""
    files[f"{pkg}/interfaces/ok.py"] = f"import {pkg}.application\nimport {pkg}.shared\n"
    files[f"{pkg}/adapters/ok.py"] = f"import {pkg}.ports\nimport {pkg}.shared\n"
    files[f"{pkg}/bootstrap/ok.py"] = f"import {pkg}.adapters\nimport {pkg}.application\n"
    _write_package(tmp_path, files)
    (tmp_path / "pyproject.toml").write_text(_linter_config(pkg), encoding="utf-8")

    result = _run(tmp_path, pythonpath=tmp_path)

    assert result.returncode == 0, result.stdout
    for rule in RULE_NAMES:
        assert _status(result.stdout, rule) == "KEPT", rule


def test_lint_imports_executable_exists() -> None:
    if not LINT_IMPORTS.exists():
        pytest.fail(f"lint-imports not found next to the interpreter: {LINT_IMPORTS}")
