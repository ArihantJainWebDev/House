"""The m01 scenario registry and safe asset validation helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
import json
import re

from mellow.evals.harness.models import Baseline, Scenario, ScoreResult
from mellow.shared.types import Ok

GROUPS = (
    "provider_fallback",
    "stream_completion",
    "capability_manifest",
    "paraphrase_routing",
    "unavailable_screen",
    "health_isolation",
    "trace_integrity",
    "trace_safety",
)
BASELINE_PATH = Path(__file__).with_name("baselines.json")
_SAFE_LITERAL = re.compile(r"^[A-Za-z0-9_.:/+ -]{1,120}$")


@dataclass(frozen=True, slots=True)
class ShapeScorer:
    """Score only bounded observation attributes, never raw model output."""

    checks: tuple[tuple[str, object], ...]

    def score(self, observation: object, expected: object) -> ScoreResult:
        del expected
        for name, wanted in self.checks:
            actual = getattr(observation, name, None)
            if actual != wanted:
                return ScoreResult(0.0, False, "shape_mismatch", "expected scripted shape")
        return ScoreResult(1.0, True)


def _scenario(identifier: str, group: str, plan: str, checks: tuple[tuple[str, object], ...], **expected: object) -> Scenario:
    fixture = {
        "fictional": True,
        "execution": "scripted",
        "script_plan": plan,
        "input_shape": "fictional_request",
    }
    result = Scenario.make(identifier, group, fixture, {"shape": expected}, ShapeScorer(checks))
    assert isinstance(result, Ok), result.error
    return result.value


def _paraphrase(identifier: str, phrase_class: str, number: int) -> Scenario:
    return _scenario(
        identifier,
        "paraphrase_routing",
        "capability_tool" if phrase_class == "capability" else "screen_tool",
        (("tool_calls", 1),),
        intent_class=phrase_class,
        phrase_case=number,
        decision="capability_status" if phrase_class == "capability" else "screen_observation",
    )


def all_scenarios() -> tuple[Scenario, ...]:
    """Return every m01 scenario in stable identifier order."""
    scenarios = [
        _scenario("fallback-retryable-then-success", "provider_fallback", "retryable_then_success", (("provider_calls", 2), ("fallback_calls", 1)), outcome="fallback_success"),
        _scenario("fallback-fatal-stops", "provider_fallback", "fatal_failure", (("provider_calls", 1), ("fallback_calls", 0)), outcome="fatal_failure"),
        _scenario("stream-normal-completion", "stream_completion", "normal_completion", (("response_kind", "completed"),), outcome="completed"),
        _scenario("stream-truncated-incomplete", "stream_completion", "truncated", (("response_kind", "incomplete"),), outcome="incomplete"),
        _scenario("manifest-registered-availability", "capability_manifest", "manifest_truth", (), registered_available=True, registered_unavailable=True),
        *[_paraphrase(f"route-capability-{index:02d}", "capability", index) for index in range(1, 6)],
        *[_paraphrase(f"route-screen-{index:02d}", "screen", index) for index in range(1, 6)],
        _scenario("screen-registered-but-unavailable", "unavailable_screen", "screen_unavailable", (("tool_calls", 1),), decision="screen_observation", availability="unavailable"),
        _scenario("health-timeout-isolated", "health_isolation", "health_timeout", (), failed_check="fictional_slow_check", healthy_check="fictional_fast_check", service_continues=True),
        _scenario("health-error-isolated", "health_isolation", "health_error", (), failed_check="fictional_raising_check", healthy_check="fictional_fast_check", service_continues=True),
        _scenario("trace-complete-and-ordered", "trace_integrity", "trace_complete", (("trace_id", "present"),), required_order="input.context.model.reply"),
        _scenario("trace-replay-shape", "trace_integrity", "trace_replay", (), replay="same_ordered_shape"),
        _scenario("trace-redacts-configured-secret", "trace_safety", "redaction_check", (), configured_value="runtime_only", leak="absent"),
        _scenario("trace-redacts-body-and-authorization", "trace_safety", "body_redaction_check", (), body="runtime_only", authorization="runtime_only", leak="absent"),
    ]
    return tuple(sorted(scenarios, key=lambda item: item.scenario_id))


def _load_baseline_data() -> Mapping[str, object]:
    with BASELINE_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("baseline file must be an object")
    return data


def scenario_groups():
    """Return immutable scenario groups in stable name order for task 7.6."""
    from mellow.evals.harness.models import ScenarioGroup

    by_group = {name: [] for name in GROUPS}
    for item in all_scenarios():
        by_group[item.group].append(item)
    baselines = {item.group: item for item in all_baselines()}
    groups = []
    for name in sorted(GROUPS):
        built = ScenarioGroup.make(name, by_group[name], baselines[name])
        if not isinstance(built, Ok):
            raise ValueError("invalid scenario group")
        groups.append(built.value)
    return tuple(groups)


def all_baselines() -> tuple[Baseline, ...]:
    """Load the explicit, unmeasured fictional scripted baseline targets."""
    data = _load_baseline_data()
    rows = data.get("groups")
    if not isinstance(rows, list):
        raise ValueError("baseline groups must be a list")
    baselines: list[Baseline] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("baseline entry must be an object")
        built = Baseline.make(
            row["group"], row["score_threshold"], version=row["version"], reason=row["reason"]
        )
        if not isinstance(built, Ok):
            raise ValueError("invalid baseline entry")
        baselines.append(built.value)
    return tuple(sorted(baselines, key=lambda item: item.group))


def _safe_descriptor(value: object) -> bool:
    if isinstance(value, str):
        return bool(_SAFE_LITERAL.fullmatch(value)) and "secret" not in value.lower() and "token" not in value.lower()
    if isinstance(value, (bool, int, float)) or value is None:
        return True
    if isinstance(value, Mapping):
        return all(_safe_descriptor(key) and _safe_descriptor(item) for key, item in value.items())
    if isinstance(value, (tuple, list)):
        return all(_safe_descriptor(item) for item in value)
    return False


def validate_assets(scenarios: Sequence[Scenario] | None = None, baselines: Sequence[Baseline] | None = None) -> tuple[str, ...]:
    """Return deterministic validation errors for registry and baseline assets."""
    items = tuple(scenarios if scenarios is not None else all_scenarios())
    approved = tuple(baselines if baselines is not None else all_baselines())
    errors: list[str] = []
    ids = [item.scenario_id for item in items]
    if len(ids) != len(set(ids)):
        errors.append("duplicate_scenario_id")
    groups = {item.group for item in items}
    if groups != set(GROUPS):
        errors.append("scenario_groups_incomplete")
    baseline_groups = {item.group for item in approved}
    if baseline_groups != set(GROUPS):
        errors.append("baseline_groups_incomplete")
    for item in items:
        if not _safe_descriptor(item.fixture) or not _safe_descriptor(item.expected):
            errors.append(f"unsafe_descriptor:{item.scenario_id}")
        if not callable(getattr(item.scorer, "score", None)):
            errors.append(f"invalid_scorer:{item.scenario_id}")
    return tuple(sorted(set(errors)))
