"""Property 13: the evaluation gate faithfully reflects fictional results."""

from __future__ import annotations

from datetime import UTC, datetime

from hypothesis import given, settings, strategies as st

from mellow.evals.harness.gate import evaluate_gate
from mellow.evals.harness.models import (
    Baseline,
    EvaluationRun,
    EvaluationVerdict,
    GroupResult,
    ScenarioResult,
)
from mellow.shared.types import Ok


AT = datetime(2026, 1, 1, 12, tzinfo=UTC)


def _value(result: object) -> object:
    assert isinstance(result, Ok)
    return result.value


_GROUP_INPUTS = st.lists(
    st.tuples(
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
        st.lists(st.booleans(), min_size=1, max_size=4),
    ),
    min_size=1,
    max_size=5,
)


@settings(max_examples=100, print_blob=True)
@given(groups=_GROUP_INPUTS)
def test_evaluation_gate_fails_exactly_for_failed_tests_or_below_baseline(
    groups: list[tuple[float, float, list[bool]]],
) -> None:
    """**Validates: Requirements 1.2**

    Design Property 13: fictional test outcomes and group scores determine the
    gate verdict, and every failure is named at the group or test level.
    """
    group_results: list[GroupResult] = []
    baselines: dict[str, Baseline] = {}
    expected_groups: set[str] = set()
    expected_tests: set[str] = set()

    for index, (score, threshold, outcomes) in enumerate(groups):
        group_name = f"fictional-group-{index}"
        scenario_results = []
        for scenario_index, passed in enumerate(outcomes):
            scenario_id = f"fictional-case-{scenario_index}"
            scenario_results.append(
                _value(
                    ScenarioResult.make(
                        scenario_id,
                        1.0 if passed else 0.0,
                        passed,
                        failure_code=None if passed else "fictional_failure",
                    )
                )
            )
            if not passed:
                expected_tests.add(f"{group_name}:{scenario_id}")

        group_results.append(
            _value(
                GroupResult.make(
                    group_name,
                    scenario_results,
                    score,
                    all(outcomes),
                    threshold,
                )
            )
        )
        baselines[group_name] = _value(
            Baseline.make(group_name, threshold, version="fictional-v1")
        )
        if score < threshold or any(not passed for passed in outcomes):
            expected_groups.add(group_name)

    run = _value(
        EvaluationRun.make(
            "fictional-run",
            "fictional-build",
            AT,
            group_results,
            1.0,
            EvaluationVerdict.PASS,
        )
    )
    result = evaluate_gate(run, baselines)

    should_fail = bool(expected_groups or expected_tests)
    assert result.passed is (not should_fail)
    assert result.verdict is (
        EvaluationVerdict.FAIL if should_fail else EvaluationVerdict.PASS
    )
    assert set(result.failing_groups) == expected_groups
    assert set(result.failing_tests) == expected_tests
    assert all(group_name in result.failing_groups for group_name in expected_groups)
    assert all(test_name in result.failing_tests for test_name in expected_tests)
