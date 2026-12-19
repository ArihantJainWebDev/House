"""Reusable, fictional fixtures for M02 tests and benchmark setup.

These helpers create only temporary paths or deterministic synthetic values. They
are deliberately test-only and do not import any production adapter.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

FICTIONAL_SECRET_FIXTURE = {
    "credential": "fictional-credential-0001",
    "authentication_material": "fictional-auth-material-0001",
    "private_identifier": "fictional-owner-id-0001",
}


@dataclass(frozen=True, slots=True)
class TemporaryEncryptedStore:
    """Temporary store coordinates for tests, never a production store."""

    path: Path
    key_reference: str = "test-dpapi:m02-fictional-store"
    schema_version: int = 1


@dataclass(frozen=True, slots=True)
class FictionalSecrets:
    """Planted values that are safe to use in locality tests."""

    credential: str
    authentication_material: str
    private_identifier: str

    def values(self) -> tuple[str, ...]:
        return (self.credential, self.authentication_material, self.private_identifier)


@dataclass(frozen=True, slots=True)
class SqliteMigrationFixture:
    """A temporary SQLite database at a known M02 schema version."""

    path: Path
    schema_version: int

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection


@dataclass(frozen=True, slots=True)
class BenchmarkDatasetFactory:
    """Lazy deterministic factory for fictional benchmark records."""

    size: int
    seed: int = 2026

    def __post_init__(self) -> None:
        if isinstance(self.size, bool) or self.size < 1:
            raise ValueError("benchmark size must be positive")
        if isinstance(self.seed, bool) or self.seed < 0:
            raise ValueError("benchmark seed must be non-negative")

    def records(self) -> Iterator[dict[str, object]]:
        """Yield safe metadata without materialising a million-row dataset."""
        for index in range(self.size):
            subject = (index + self.seed) % 128
            yield {
                "record_id": f"benchmark-record-{index:08d}",
                "subject_key": f"fictional-subject-{subject:03d}",
                "record_kind": "fictional-preference",
                "content_digest": f"fictional-digest-{self.seed:04d}-{index:08d}",
                "relevance_score": ((index * 17 + self.seed) % 1000) / 1000,
            }

    def sample(self, count: int = 3) -> list[dict[str, object]]:
        if isinstance(count, bool) or count < 0:
            raise ValueError("sample count must be non-negative")
        return list(self.records())[:count]


def make_temporary_encrypted_store(tmp_path: Path) -> TemporaryEncryptedStore:
    """Return a fresh path and non-sensitive test key reference."""
    return TemporaryEncryptedStore(tmp_path / "m02-encrypted-store.sqlite3")


def make_fictional_secrets() -> FictionalSecrets:
    return FictionalSecrets(**FICTIONAL_SECRET_FIXTURE)


def make_sqlite_migration_fixture(tmp_path: Path, *, schema_version: int = 1) -> SqliteMigrationFixture:
    """Create a small, self-contained SQLite migration input database."""
    if isinstance(schema_version, bool) or schema_version < 1:
        raise ValueError("schema version must be positive")
    path = tmp_path / f"m02-schema-v{schema_version}.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute(f"PRAGMA user_version = {schema_version}")
        connection.execute(
            "CREATE TABLE m02_fixture_records "
            "(record_id TEXT PRIMARY KEY, lifecycle TEXT NOT NULL, source_id TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO m02_fixture_records VALUES (?, ?, ?)",
            ("fixture-record-0001", "active", "fixture-source-0001"),
        )
    return SqliteMigrationFixture(path, schema_version)


def make_benchmark_dataset(size: int, *, seed: int = 2026) -> BenchmarkDatasetFactory:
    return BenchmarkDatasetFactory(size=size, seed=seed)


def load_fictional_secret_fixture(path: Path) -> FictionalSecrets:
    """Load a checked-in fictional secret fixture without accepting extra fields."""
    values = json.loads(path.read_text(encoding="utf-8"))
    if set(values) != set(FICTIONAL_SECRET_FIXTURE):
        raise ValueError("fictional secret fixture has an unexpected shape")
    if any(not isinstance(value, str) or not value.startswith("fictional-") for value in values.values()):
        raise ValueError("secret fixture values must be fictional")
    return FictionalSecrets(**values)


__all__ = [
    "BenchmarkDatasetFactory",
    "FICTIONAL_SECRET_FIXTURE",
    "FictionalSecrets",
    "SqliteMigrationFixture",
    "TemporaryEncryptedStore",
    "load_fictional_secret_fixture",
    "make_benchmark_dataset",
    "make_fictional_secrets",
    "make_sqlite_migration_fixture",
    "make_temporary_encrypted_store",
]
