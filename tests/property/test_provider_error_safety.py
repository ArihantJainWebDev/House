from hypothesis import given, settings
from hypothesis import strategies as st

from mellow.domain.providers.errors import (
    SAFE_MESSAGES,
    ProviderError,
    classify_exception,
    classify_http_status,
)

_FIXED_TEXT = " ".join(sorted(SAFE_MESSAGES)).lower()

# Arbitrary text, long enough and marked so it cannot overlap fixed text by chance.
_text = st.text(min_size=4).map(lambda s: "SECRET<" + s + ">")

_EXC_TYPES = [
    TimeoutError,
    ConnectionError,
    OSError,
    ValueError,
    RuntimeError,
    type("ReadTimeout", (Exception,), {}),
    type("ConnectError", (Exception,), {}),
]


def _render(err: ProviderError) -> str:
    event = err.to_error_event()
    return " ".join(
        [repr(err), str(err), repr(event), err.safe_message, err.code.value, err.provider, err.model]
    )


@settings(max_examples=200)
@given(
    status=st.integers(min_value=-1000, max_value=1000),
    exc_type=st.sampled_from(_EXC_TYPES),
    text=_text,
    extra=_text,
)
def test_classification_never_leaks_text(
    status: int, exc_type: type[BaseException], text: str, extra: str
) -> None:
    assert text.lower() not in _FIXED_TEXT
    exc = exc_type(text, extra)
    for code in (classify_http_status(status), classify_exception(exc)):
        err = ProviderError.of(code, "groq", "model-x")
        rendered = _render(err)
        assert text not in rendered
        assert extra not in rendered
        assert err.safe_message in SAFE_MESSAGES
