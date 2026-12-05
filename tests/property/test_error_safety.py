import pickle

from hypothesis import given, settings
from hypothesis import strategies as st

from mellow.shared.errors import ConfigurationError, InternalError, MellowError, ValidationError

# Detail strings are long and carry a marker so they cannot collide with the
# fixed code/message text by chance.
_detail = st.text(min_size=8).map(lambda s: "DETAIL<" + s + ">")


@settings(max_examples=200)
@given(
    cls=st.sampled_from([MellowError, ConfigurationError, ValidationError, InternalError]),
    detail=_detail,
)
def test_detail_never_in_str_repr_args_or_pickle(cls: type[MellowError], detail: str) -> None:
    err = cls("failed", detail=detail)
    rendered = str(err) + repr(err) + repr(err.args)
    assert detail not in rendered
    restored = pickle.loads(pickle.dumps(err))
    assert restored.detail is None
    assert detail not in str(restored) + repr(restored)
