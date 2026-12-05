from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import dataclasses
import pytest

from mellow.domain.time_context import TimeContextProvider
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok


class SequenceClock:
    def __init__(self, *values: datetime) -> None:
        self.values = list(values)
        self.calls = 0

    def now_utc(self) -> datetime:
        self.calls += 1
        return self.values.pop(0)


def capture(provider: TimeContextProvider):
    result = provider.capture()
    assert isinstance(result, Ok), result
    return result.value


def test_fixed_utc_converts_to_kolkata() -> None:
    clock = SequenceClock(datetime(2025, 1, 15, 18, 45, 30, tzinfo=UTC))
    context = capture(TimeContextProvider(clock, ZoneInfo("Asia/Kolkata")))

    assert context.now_utc == datetime(2025, 1, 15, 18, 45, 30, tzinfo=UTC)
    assert context.local_now == datetime(2025, 1, 16, 0, 15, 30, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert context.timezone_name == "Asia/Kolkata"
    assert context.local_date == "2025-01-16"
    assert context.local_time == "00:15:30"
    assert context.time_of_day == "night"


def test_dst_aware_conversion_uses_injected_new_york_zone() -> None:
    clock = SequenceClock(datetime(2025, 7, 1, 16, 30, tzinfo=UTC))
    context = capture(TimeContextProvider(clock, ZoneInfo("America/New_York")))

    assert context.local_now == datetime(2025, 7, 1, 12, 30, tzinfo=ZoneInfo("America/New_York"))
    assert context.local_time == "12:30:00"
    assert context.time_of_day == "afternoon"


def test_first_capture_has_no_elapsed_time() -> None:
    context = capture(TimeContextProvider(SequenceClock(datetime(2025, 1, 1, tzinfo=UTC)), ZoneInfo("UTC")))
    assert context.elapsed_since_previous is None
    assert context.is_first_request is True


def test_second_capture_reports_exact_elapsed_time() -> None:
    start = datetime(2025, 1, 1, 12, tzinfo=UTC)
    clock = SequenceClock(start, start + timedelta(minutes=2, seconds=3))
    provider = TimeContextProvider(clock, ZoneInfo("UTC"))

    capture(provider)
    context = capture(provider)
    assert context.elapsed_since_previous == timedelta(minutes=2, seconds=3)
    assert context.is_first_request is False


def test_providers_do_not_share_previous_observation() -> None:
    instant = datetime(2025, 1, 1, 12, tzinfo=UTC)
    first = TimeContextProvider(SequenceClock(instant), ZoneInfo("UTC"))
    second = TimeContextProvider(SequenceClock(instant), ZoneInfo("UTC"))

    capture(first)
    assert capture(second).elapsed_since_previous is None


def test_clock_is_called_once_per_capture() -> None:
    clock = SequenceClock(datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, 0, 0, 1, tzinfo=UTC))
    provider = TimeContextProvider(clock, ZoneInfo("UTC"))

    capture(provider)
    capture(provider)
    assert clock.calls == 2


def test_backward_clock_has_no_negative_elapsed_and_updates_baseline() -> None:
    first = datetime(2025, 1, 1, 12, tzinfo=UTC)
    backward = first - timedelta(seconds=5)
    later = backward + timedelta(seconds=7)
    provider = TimeContextProvider(SequenceClock(first, backward, later), ZoneInfo("UTC"))

    capture(provider)
    assert capture(provider).elapsed_since_previous is None
    assert capture(provider).elapsed_since_previous == timedelta(seconds=7)


def test_naive_clock_timestamp_returns_typed_validation_error() -> None:
    result = TimeContextProvider(SequenceClock(datetime(2025, 1, 1)), ZoneInfo("UTC")).capture()
    assert isinstance(result, Err)
    assert isinstance(result.error, ValidationError)
    assert result.error.code == "validation_error"


def test_timezone_name_has_no_geographic_default() -> None:
    context = capture(
        TimeContextProvider(
            SequenceClock(datetime(2025, 1, 1, tzinfo=UTC)), ZoneInfo("Pacific/Auckland")
        )
    )
    assert context.timezone_name == "Pacific/Auckland"


def test_context_is_frozen_and_slotted_across_python_versions() -> None:
    context = capture(TimeContextProvider(SequenceClock(datetime(2025, 1, 1, tzinfo=UTC)), ZoneInfo("UTC")))
    with pytest.raises(dataclasses.FrozenInstanceError):
        context.local_date = "changed"  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        context.unexpected = True  # type: ignore[attr-defined]
    assert not hasattr(context, "__dict__")


def test_derived_values_are_deterministic_and_have_no_response_instruction() -> None:
    context = capture(
        TimeContextProvider(
            SequenceClock(datetime(2025, 1, 1, 8, 9, 10, 123456, tzinfo=UTC)), ZoneInfo("UTC")
        )
    )
    assert (context.local_date, context.local_time, context.time_of_day) == (
        "2025-01-01",
        "08:09:10",
        "morning",
    )
    rendered = repr(context).lower()
    assert "mention elapsed" not in rendered
    assert "instruct" not in rendered
    assert "directive" not in rendered
