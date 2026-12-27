"""Focused checks for M03 scaffolding, safe types, and offline boundaries."""

from __future__ import annotations

import ast
from pathlib import Path

from tests.fixtures.hypothesis_profile import (
    MELLOW_HYPOTHESIS_CI_PROFILE,
    MELLOW_HYPOTHESIS_MIN_EXAMPLES,
    MELLOW_HYPOTHESIS_PROFILE,
)
from tests.fixtures.self_awareness import (
    BuildFactory,
    ChangeFactory,
    FeedbackFactory,
    ManifestFactory,
    make_fictional_manifest_json,
)
from tests.fixtures.m02 import load_fictional_secret_fixture
from tools.check_m02_scaffolding import scan_text, scan_tracked_files

ROOT = Path(__file__).resolve().parents[2]
M03_PACKAGES = (
    ROOT / "src" / "mellow" / "learning",
    ROOT / "src" / "mellow" / "features" / "self_awareness",
)
PORTS = ROOT / "src" / "mellow" / "ports"


def test_shared_hypothesis_profiles_have_at_least_100_examples() -> None:
    assert MELLOW_HYPOTHESIS_MIN_EXAMPLES >= 100
    assert settings_max_examples(MELLOW_HYPOTHESIS_PROFILE) >= 100
    assert settings_max_examples(MELLOW_HYPOTHESIS_CI_PROFILE) >= 100


def settings_max_examples(name: str) -> int:
    from hypothesis import settings

    return settings.get_profile(name).max_examples


def test_fictional_fixture_factories_are_deterministic() -> None:
    import random

    first = BuildFactory(rng=random.Random(7)).build(1)
    second = BuildFactory(rng=random.Random(7)).build(1)
    assert first == second
    assert first.version_label.startswith("m03-fictional-")

    manifest_a = make_fictional_manifest_json(("capability_status", "memory_inspect"), seed=3)
    manifest_b = make_fictional_manifest_json(("capability_status", "memory_inspect"), seed=3)
    assert manifest_a == manifest_b

    fb_a = FeedbackFactory(rng=random.Random(9)).feedback("rating")
    fb_b = FeedbackFactory(rng=random.Random(9)).feedback("rating")
    assert fb_a.turn_ref == fb_b.turn_ref and fb_a.kind == fb_b.kind
    assert fb_a.payload == fb_b.payload

    ch_a = ChangeFactory(rng=random.Random(11)).change("reply_detail")
    ch_b = ChangeFactory(rng=random.Random(11)).change("reply_detail")
    assert ch_a.target == ch_b.target and ch_a.before == ch_b.before and ch_a.after == ch_b.after


def test_fictional_secret_fixture_stays_fictional() -> None:
    loaded = load_fictional_secret_fixture(ROOT / "tests" / "fixtures" / "privacy" / "fictional_secrets.json")
    assert all(value.startswith("fictional-") for value in loaded.values())


def test_tracked_scan_stays_clean() -> None:
    assert scan_tracked_files(ROOT) == []


def test_m03_domain_packages_do_not_name_concrete_infrastructure() -> None:
    forbidden = ("sqlite", "cryptography", "httpx", "requests", "openai", "anthropic", "bootstrap", "interfaces", "adapters")
    for package in M03_PACKAGES:
        for path in package.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names.extend(alias.name.casefold() for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names.append(node.module.casefold())
                for name in names:
                    if not name.startswith("mellow"):
                        continue
                    for token in forbidden:
                        assert token not in name.split("."), (
                            f"{path.name} imports concrete infrastructure: {name}"
                        )


def test_m03_port_file_is_a_source_contract() -> None:
    source = (PORTS / "self_awareness.py").read_text(encoding="utf-8")
    assert "Protocol" in source
    for forbidden in ("sqlite", "cryptography", "httpx", "requests", "openai", "anthropic"):
        assert forbidden not in source
