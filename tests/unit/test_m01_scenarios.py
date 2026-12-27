"""Asset contracts for the m01 CP6 offline scenario set."""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path

from mellow.evals.harness.models import Scenario
from evals.scenarios.registry import GROUPS, M02_GROUPS, M03_GROUPS, all_baselines, all_scenarios, scenario_groups, validate_assets

M01_SCRIPTED_VERSION = "fictional-scripted-v1"
M02_FICTIONAL_VERSION = "m02-fictional-v1"
M03_FICTIONAL_VERSION = "m03-fictional-v1"


BASELINES = Path(__file__).parents[2] / "evals" / "scenarios" / "baselines.json"


def _walk(value: object):
    yield value
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(key)
            yield from _walk(item)
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from _walk(item)


def test_all_eight_groups_are_present_with_stable_ids_and_order() -> None:
    scenarios = all_scenarios()
    assert tuple(group for group in GROUPS) == GROUPS
    assert {item.group for item in scenarios} == set(GROUPS)
    assert tuple(item.scenario_id for item in scenarios) == tuple(sorted(item.scenario_id for item in scenarios))
    assert len({item.scenario_id for item in scenarios}) == len(scenarios)
    assert all(any(item.group == group for item in scenarios) for group in GROUPS)


def test_scenario_groups_and_scenario_registry_are_repeatable() -> None:
    assert all_scenarios() == all_scenarios()
    first = scenario_groups()
    second = scenario_groups()
    assert first == second
    assert tuple(group.name for group in first) == tuple(sorted(GROUPS))
    assert all(tuple(item.scenario_id for item in group.scenarios) == tuple(sorted(item.scenario_id for item in group.scenarios)) for group in first)


def test_every_scenario_is_a_fictional_scripted_shape_descriptor() -> None:
    for item in all_scenarios():
        assert isinstance(item, Scenario)
        assert item.fixture["fictional"] is True
        assert item.fixture["execution"] in ("scripted", "memory")
        assert "prompt" not in item.fixture and "reply" not in item.fixture
        assert "raw_body" not in item.fixture and "authorization" not in item.fixture
        assert callable(getattr(item.scorer, "score", None))
        assert isinstance(item.expected, dict) and set(item.expected) == {"shape"}
        assert all(isinstance(field, tuple) and len(field) == 2 for field in item.scorer.checks)
        if item.group in M02_GROUPS:
            assert item.fixture["execution"] == "memory"
            assert "memory_plan" in item.fixture
        else:
            assert item.fixture["execution"] == "scripted"
            assert "script_plan" in item.fixture


def test_scenario_assets_contain_no_secret_shaped_literals_or_personal_data() -> None:
    forbidden = ("sk-", "bearer ", "api_key", "owner history", "@gmail.com", "https://")
    for item in all_scenarios():
        for value in _walk((item.fixture, item.expected)):
            if isinstance(value, str):
                lowered = value.lower()
                assert not any(pattern in lowered for pattern in forbidden), (item.scenario_id, value)
                assert "\n" not in value


def test_baselines_cover_every_group_and_are_explicitly_unmeasured() -> None:
    raw = json.loads(BASELINES.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 1
    assert raw["baseline_version"] == M01_SCRIPTED_VERSION
    assert raw["measured"] is False
    assert raw["evidence_status"] == "initial_target_not_evidence"
    baselines = all_baselines()
    assert {item.group for item in baselines} == set(GROUPS)
    assert all(
        item.version == M01_SCRIPTED_VERSION
        if item.group not in M02_GROUPS and item.group not in M03_GROUPS
        else item.version == M02_FICTIONAL_VERSION
        if item.group in M02_GROUPS
        else item.version == M03_FICTIONAL_VERSION
        for item in baselines
    )
    assert all(item.score_threshold == 1.0 for item in baselines)


def test_asset_validator_detects_missing_group_or_baseline() -> None:
    scenarios = all_scenarios()
    baselines = all_baselines()
    without_trace_safety = tuple(item for item in scenarios if item.group != "trace_safety")
    assert "scenario_groups_incomplete" in validate_assets(without_trace_safety, baselines)
    assert "baseline_groups_incomplete" in validate_assets(scenarios, baselines[:-1])


def test_shape_scorers_are_references_to_bounded_observations_only() -> None:
    forbidden_fields = {field.name for field in fields(Scenario)} & {"prompt", "reply", "body", "output"}
    assert forbidden_fields == set()
    for item in all_scenarios():
        result = item.scorer.score(type("Observation", (), {name: value for name, value in item.scorer.checks})(), item.expected)
        assert result.passed is True
        assert result.score == 1.0
