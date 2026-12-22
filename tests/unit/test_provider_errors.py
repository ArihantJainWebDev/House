import dataclasses
import json

import pytest

from mellow.domain.providers.errors import (
    SAFE_MESSAGES,
    ProviderError,
    ProviderErrorCode,
    classify_exception,
    classify_http_status,
    is_retryable,
    safe_message_for,
)
from mellow.ports.chat_model import ErrorEvent
from mellow.shared.errors import ConfigurationError

C = ProviderErrorCode

RETRYABLE = {C.TIMEOUT, C.CONNECTION, C.RATE_LIMITED, C.SERVER_ERROR, C.MALFORMED_STREAM}
FATAL = {C.AUTH, C.FORBIDDEN, C.NOT_FOUND, C.INVALID_REQUEST, C.CONFIGURATION, C.NO_PROVIDER, C.UNKNOWN}


def _expected_status_code(status: int) -> ProviderErrorCode:
    specific = {401: C.AUTH, 403: C.FORBIDDEN, 404: C.NOT_FOUND, 408: C.TIMEOUT, 429: C.RATE_LIMITED}
    if status in specific:
        return specific[status]
    if 400 <= status < 500:
        return C.INVALID_REQUEST
    if 500 <= status < 600:
        return C.SERVER_ERROR
    return C.UNKNOWN


def test_table_covers_every_code_and_partitions_retryability() -> None:
    assert RETRYABLE | FATAL == set(C)
    assert not RETRYABLE & FATAL
    for code in C:
        assert is_retryable(code) is (code in RETRYABLE)
    assert len(SAFE_MESSAGES) == len(C)


@pytest.mark.parametrize("status", range(100, 600))
def test_status_sweep_maps_to_one_code_with_table_retryability(status: int) -> None:
    code = classify_http_status(status)
    assert code is _expected_status_code(status)
    assert is_retryable(code) is (code in RETRYABLE)


@pytest.mark.parametrize("status", [-1, 0, 99, 600, 999])
def test_out_of_range_status_is_unknown_and_fatal(status: int) -> None:
    code = classify_http_status(status)
    assert code is C.UNKNOWN
    assert not is_retryable(code)


def _make(name: str, *bases: type) -> type:
    return type(name, bases or (Exception,), {})


TimeoutException = _make("TimeoutException")
ReadTimeout = _make("ReadTimeout", TimeoutException)
TransportError = _make("TransportError")
ConnectError = _make("ConnectError", TransportError)
NetworkError = _make("NetworkError", TransportError)
RemoteProtocolError = _make("RemoteProtocolError", TransportError)
SomethingElse = _make("SomethingElse")


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (TimeoutError(), C.TIMEOUT),
        (ReadTimeout(), C.TIMEOUT),
        (ConnectionError(), C.CONNECTION),
        (ConnectionResetError(), C.CONNECTION),
        (OSError(), C.CONNECTION),
        (ConnectError(), C.CONNECTION),
        (NetworkError(), C.CONNECTION),
        (RemoteProtocolError(), C.CONNECTION),
        (json.JSONDecodeError("x", "y", 0), C.MALFORMED_STREAM),
        (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x"), C.MALFORMED_STREAM),
        (ConfigurationError("bad"), C.CONFIGURATION),
        (SomethingElse(), C.UNKNOWN),
        (ValueError(), C.UNKNOWN),
        (KeyboardInterrupt(), C.UNKNOWN),
    ],
)
def test_classify_exception_by_type_name(exc: BaseException, expected: ProviderErrorCode) -> None:
    assert classify_exception(exc) is expected


def test_timeout_wins_over_generic_oserror() -> None:
    assert issubclass(TimeoutError, OSError)
    assert classify_exception(TimeoutError()) is C.TIMEOUT


def test_provider_error_fields_and_event() -> None:
    err = ProviderError.of(C.RATE_LIMITED, "groq", "m-1")
    assert (err.code, err.provider, err.model) == (C.RATE_LIMITED, "groq", "m-1")
    assert err.retryable is True
    assert err.safe_message == safe_message_for(C.RATE_LIMITED)
    assert err.to_error_event() == ErrorEvent("rate_limited", err.safe_message, True)

    fatal = ProviderError.of(C.AUTH, "nvidia", "m-2")
    assert fatal.to_error_event() == ErrorEvent("auth", fatal.safe_message, False)


def test_provider_error_is_immutable_and_derived_fields_not_settable() -> None:
    err = ProviderError.of(C.AUTH, "groq", "m")
    with pytest.raises(dataclasses.FrozenInstanceError):
        err.retryable = True  # type: ignore[misc]
    with pytest.raises(TypeError):
        ProviderError(code=C.AUTH, provider="groq", model="m", retryable=True)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        ProviderError(code=C.AUTH, provider="groq", model="m", safe_message="x")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        ProviderError(code="auth", provider="groq", model="m")  # type: ignore[arg-type]


def test_messages_come_only_from_fixed_table() -> None:
    for code in C:
        assert ProviderError.of(code, "local", "m").safe_message in SAFE_MESSAGES


def test_classification_ignores_exception_text() -> None:
    secret = "fake-" + "k" * 24
    request = type("Req", (), {"headers": {"authorization": "Bearer " + secret}})()
    exc = ReadTimeout(f"timed out calling https://h/v1?key={secret}", secret)
    exc.request = request  # type: ignore[attr-defined]
    exc.response = type("Resp", (), {"text": secret})()  # type: ignore[attr-defined]

    code = classify_exception(exc)
    err = ProviderError.of(code, "groq", "m")
    rendered = repr(err) + str(err) + repr(err.to_error_event()) + err.safe_message + code.value
    assert code is C.TIMEOUT
    assert secret not in rendered
