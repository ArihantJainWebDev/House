"""Focused checks for M02 test scaffolding and offline boundaries."""

from __future__ import annotations

from pathlib import Path

from hypothesis import settings

from tests.fixtures.hypothesis_profile import (
    MELLOW_HYPOTHESIS_CI_PROFILE,
    MELLOW_HYPOTHESIS_MIN_EXAMPLES,
    MELLOW_HYPOTHESIS_PROFILE,
)
from tests.fixtures.m02 import (
    FICTIONAL_SECRET_FIXTURE,
    make_benchmark_dataset,
    load_fictional_secret_fixture,
    make_sqlite_migration_fixture,
    make_temporary_encrypted_store,
)
from tools.check_m02_scaffolding import (
    check_m02_import_layers,
    scan_text,
    scan_tracked_files,
)

ROOT = Path(__file__).resolve().parents[2]


def test_shared_hypothesis_profiles_have_at_least_100_examples() -> None:
    assert MELLOW_HYPOTHESIS_MIN_EXAMPLES >= 100
    assert settings.get_profile(MELLOW_HYPOTHESIS_PROFILE).max_examples >= 100
    assert settings.get_profile(MELLOW_HYPOTHESIS_CI_PROFILE).max_examples >= 100


def test_temporary_store_migration_and_benchmark_factories_are_deterministic(tmp_path: Path) -> None:
    store = make_temporary_encrypted_store(tmp_path)
    assert store.path.parent == tmp_path
    assert store.key_reference.startswith("test-")
    assert not store.path.exists()

    migration = make_sqlite_migration_fixture(tmp_path, schema_version=1)
    with migration.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM m02_fixture_records").fetchone()[0] == 1

    first = make_benchmark_dataset(4, seed=17).sample(4)
    second = make_benchmark_dataset(4, seed=17).sample(4)
    assert first == second
    assert len(first) == 4
    assert all(str(row["record_id"]).startswith("benchmark-") for row in first)


def test_fictional_secret_fixture_values_are_marked_fictional() -> None:
    loaded = load_fictional_secret_fixture(ROOT / "tests" / "fixtures" / "privacy" / "fictional_secrets.json")
    assert loaded.values() == tuple(FICTIONAL_SECRET_FIXTURE.values())
    assert FICTIONAL_SECRET_FIXTURE
    assert all(value.startswith("fictional-") for value in FICTIONAL_SECRET_FIXTURE.values())


def test_scan_rejects_secret_patterns_without_returning_secret_text() -> None:
    secret = "sk-" + "A" * 24
    violations = scan_text(Path("tests/fixtures/privacy/bad.json"), '{"token": "' + secret + '"}', fixture=True)
    assert [violation.rule for violation in violations] == ["plaintext-secret-pattern"]
    assert secret not in repr(violations)


def test_scan_rejects_legacy_import_references() -> None:
    source = "from " + "legacy_mellow.store" + " import Store\n"
    violations = scan_text(Path("src/mellow/memory/bad.py"), source)
    assert [violation.rule for violation in violations] == ["legacy-import-reference"]


def test_tracked_scan_and_m02_import_layers_are_clean() -> None:
    assert scan_tracked_files(ROOT) == []
    assert check_m02_import_layers(ROOT) == []
