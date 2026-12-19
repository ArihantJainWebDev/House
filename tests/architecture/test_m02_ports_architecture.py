"""Architecture checks for the M02 port boundary."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PORTS = ROOT / "src" / "mellow" / "ports"


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name.casefold() for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module.casefold())
    return names


def test_m02_ports_do_not_name_concrete_infrastructure() -> None:
    forbidden = ("sqlite", "cryptography", "sqlcipher", "httpx", "requests", "openai", "anthropic")
    for path in PORTS.glob("*.py"):
        assert not any(
            token in imported
            for imported in _imports(path)
            for token in forbidden
        ), path.name


def test_m02_ports_are_source_contracts_not_adapters() -> None:
    for path in PORTS.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "Protocol" in source or path.name in {"__init__.py", "clock.py", "provider.py"}
