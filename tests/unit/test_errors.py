import pickle

import pytest

from mellow.shared.errors import (
    INTERNAL_ERROR_PREFIX,
    ConfigurationError,
    InternalError,
    MellowError,
    ValidationError,
)

FAKE_SECRET = "fake-secret-" + "x" * 24


@pytest.mark.parametrize("cls", [MellowError, ConfigurationError, ValidationError, InternalError])
def test_detail_never_rendered_or_pickled(cls: type[MellowError]) -> None:
    err = cls("something failed", detail=FAKE_SECRET)
    assert err.detail == FAKE_SECRET
    for text in (str(err), repr(err), repr(err.args)):
        assert FAKE_SECRET not in text
    restored = pickle.loads(pickle.dumps(err))
    assert type(restored) is cls
    assert restored.detail is None
    assert (restored.code, restored.safe_message) == (err.code, err.safe_message)
    assert FAKE_SECRET.encode() not in pickle.dumps(err)
    assert FAKE_SECRET not in str(restored) + repr(restored)


def test_codes_and_str() -> None:
    assert ConfigurationError("bad").code == "configuration_error"
    assert ValidationError("bad").code == "validation_error"
    assert str(ValidationError("bad")) == "validation_error: bad"
    assert ValidationError("bad", code="custom").code == "custom"
    assert isinstance(ValidationError("x"), MellowError)


def test_internal_error_carries_prefix() -> None:
    assert InternalError().safe_message == INTERNAL_ERROR_PREFIX
    assert InternalError("boom").safe_message.startswith(INTERNAL_ERROR_PREFIX)
    already = InternalError(f"{INTERNAL_ERROR_PREFIX}: x")
    assert already.safe_message == f"{INTERNAL_ERROR_PREFIX}: x"
