from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone

import pytest

from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok, Result, utc_timestamp


def test_ok_and_err_hold_payloads() -> None:
    assert Ok(3).value == 3
    assert Err("bad").error == "bad"
    assert Ok(3) == Ok(3)
    assert Ok(3) != Err(3)


def test_ok_and_err_are_immutable() -> None:
    with pytest.raises(FrozenInstanceError):
        Ok(1).value = 2  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        Err(1).error = 2  # type: ignore[misc]


def test_result_alias_pattern_matching() -> None:
    def f(r: Result[int, str]) -> str:
        match r:
            case Ok(value):
                return f"ok {value}"
            case Err(error):
                return f"err {error}"

    assert f(Ok(1)) == "ok 1"
    assert f(Err("x")) == "err x"


def test_utc_timestamp_normalises_aware_values() -> None:
    local = datetime(2024, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=5)))
    result = utc_timestamp(local)
    assert isinstance(result, Ok)
    assert result.value == local
    assert result.value.utcoffset() == timedelta(0)
    assert result.value.tzinfo is UTC


def test_utc_timestamp_rejects_naive() -> None:
    result = utc_timestamp(datetime(2024, 1, 1))
    assert isinstance(result, Err)
    assert isinstance(result.error, ValidationError)
