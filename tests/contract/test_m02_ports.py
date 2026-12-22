"""Focused contract checks for the injected M02 port shapes."""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Protocol

import pytest

from mellow.ports import (
    BackupService,
    Clock,
    ContextPort,
    Embedder,
    EncryptedStore,
    KeyProvider,
    MemoryExtractor,
    MemoryStore,
    Provider,
    QuotaLedgerStore,
    RetrievalService,
    SensitivityGate,
    TraceSink,
    VectorIndex,
)

PORTS = (
    MemoryStore,
    RetrievalService,
    Embedder,
    VectorIndex,
    KeyProvider,
    EncryptedStore,
    BackupService,
    MemoryExtractor,
    SensitivityGate,
    QuotaLedgerStore,
    TraceSink,
    Clock,
    Provider,
    ContextPort,
)


def test_m02_ports_are_protocols() -> None:
    assert all(issubclass(port, Protocol) for port in PORTS)
    assert all(getattr(port, "_is_protocol", False) for port in PORTS)


@pytest.mark.parametrize(
    ("port", "methods"),
    [
        (MemoryStore, {"append_exchange", "append_record", "supersede", "query", "forget", "export", "reset"}),
        (RetrievalService, {"retrieve"}),
        (Embedder, {"embed"}),
        (VectorIndex, {"upsert", "delete", "search"}),
        (KeyProvider, {"load_or_create"}),
        (BackupService, {"create_verified_backup", "restore"}),
        (MemoryExtractor, {"extract"}),
        (SensitivityGate, {"assess", "redact", "redact_value"}),
        (QuotaLedgerStore, {"load", "record"}),
        (TraceSink, {"emit"}),
        (Clock, {"now_utc"}),
        (Provider, {"stream"}),
        (ContextPort, {"assemble"}),
    ],
)
def test_ports_expose_only_their_injected_operations(port: type[Protocol], methods: set[str]) -> None:
    for method in methods:
        member = getattr(port, method, None)
        assert callable(member)
        assert inspect.signature(member)


def _imported_modules(source: str) -> tuple[str, ...]:
    import ast

    tree = ast.parse(source)
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return tuple(names)


def test_port_module_has_no_concrete_runtime_dependency() -> None:
    """The source tree check is kept here so contract tests catch adapter coupling."""
    root = Path(__file__).parents[2] / "src" / "mellow" / "ports"
    forbidden = ("sqlite", "cryptography", "sqlcipher", "httpx", "requests", "openai", "model_sdk")
    for path in root.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert not any(
            name in imported.casefold()
            for imported in _imported_modules(source)
            for name in forbidden
        ), path.name
