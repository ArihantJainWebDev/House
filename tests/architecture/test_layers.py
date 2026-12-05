"""Drive the import-linter contracts for the six architecture rules.

The contracts live in ``pyproject.toml`` under ``[tool.importlinter]``. The clean
tree must satisfy them, and the same contracts, re-pointed at a throwaway
package that breaks every rule, must fail. That second test shows the rules
detect violations rather than passing vacuously.
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# import-linter runs through the interpreter that runs the tests, with the same
# one-line program ``mellow.verify`` uses. The interpreter location is the only
# input: no ``lint-imports`` script path is computed. A console script sits
# beside ``python.exe`` only inside a virtualenv; on a system Python (what
# ``actions/setup-python`` provides) it sits in a ``Scripts`` subfolder, so a
# path built from ``sys.executable`` points at nothing there.
LINT_IMPORTS_CODE = "from importlinter.cli import lint_imports_command; lint_imports_command()"


def lint_imports_command(executable: str | os.PathLike[str] | None = None) -> list[str]:
    """Argument list that runs import-linter with ``executable`` (default: this interpreter)."""
    python = os.fspath(executable) if executable is not None else sys.executable
    return [python, "-c", LINT_IMPORTS_CODE, "--config", "pyproject.toml"]


RULE_NAMES = [
    "Rule 1: interfaces > application > domain > ports > shared",
    "Rule 1a: interfaces do not import domain directly",
    "Rule 2: domain does not import adapters",
    "Rule 3: only bootstrap imports adapters",
    "Rule 4: features are independent of each other",
    "Rule 5: shared imports nothing from the project",
]


def _run(
    cwd: Path,
    *,
    pythonpath: str | os.PathLike[str] | None = None,
    executable: str | os.PathLike[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = None
    if pythonpath is not None:
        # Prepend: keep any PYTHONPATH the caller already set.
        existing = os.environ.get("PYTHONPATH")
        joined = os.fspath(pythonpath) + (os.pathsep + existing if existing else "")
        env = {**os.environ, "PYTHONPATH": joined}
    return subprocess.run(
        lint_imports_command(executable),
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


def test_all_six_architecture_contracts_hold_on_the_real_tree() -> None:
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
            # Rule 1a: interfaces skip application and import domain directly.
            f"{pkg}/interfaces/up.py": f"import {pkg}.domain\n",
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


def test_import_linter_is_importable_by_this_interpreter() -> None:
    # Layout-independent replacement for the old "script exists beside python.exe" check.
    if importlib.util.find_spec("importlinter.cli") is None:
        pytest.fail("import-linter is not installed for the interpreter running the tests")


def _old_script_beside(executable: Path) -> Path:
    """The OLD resolution rule (kept only to document the defect): a script beside the interpreter."""
    return executable.parent / ("lint-imports.exe" if sys.platform == "win32" else "lint-imports")


def test_command_uses_the_interpreter_and_no_script_path(tmp_path: Path) -> None:
    # Regression for the CP0 CI failure (GitHub run 47497360718). Layout of a system
    # Python: the interpreter exists, no ``lint-imports`` script sits beside it.
    interpreter = tmp_path / ("python.exe" if sys.platform == "win32" else "python")
    interpreter.write_text("", encoding="utf-8")
    assert not _old_script_beside(interpreter).exists()  # the old rule resolves to nothing here
    command = lint_imports_command(interpreter)
    assert command[0] == str(interpreter)
    assert command[1] == "-c"
    assert "importlinter" in command[2]
    assert not any(Path(part).name.startswith("lint-imports") for part in command)


def test_contracts_run_through_an_interpreter_with_no_script_beside_it() -> None:
    # End to end, in the CI layout. Under a virtualenv the BASE interpreter is the
    # same kind of ``python.exe`` that has no ``lint-imports`` script beside it; the
    # test process's own import path is handed over so import-linter can be found.
    # Where there is no virtualenv (CI) this is simply the running interpreter.
    base = Path(getattr(sys, "_base_executable", sys.executable))
    assert not _old_script_beside(base).exists() or base == Path(sys.executable)
    result = _run(ROOT, executable=base, pythonpath=os.pathsep.join(p for p in sys.path if p))
    assert result.returncode == 0, result.stdout + result.stderr
    for rule in RULE_NAMES:
        assert _status(result.stdout, rule) == "KEPT", rule
