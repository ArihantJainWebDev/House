"""Property 10: Quota accounting (M02 task 11.10).

For every sequence of provider outcomes with reported token usage, the Quota
Ledger totals equal the sum of accepted requests and reported tokens, and no
request content is stored in the ledger.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.sqlite_memory_store import (
    SqliteMemoryStore,
    SqliteQuotaLedgerStore,
)
from mellow.quota.accounting import (
    ProviderQuotaLimits,
    QuotaAccountant,
)
from mellow.shared.types import Ok

AT = datetime(2026, 1, 15, 0, 0, tzinfo=UTC)

_PROVIDERS = ("groq", "openrouter", "local")
_QUOTA_COLUMNS = [
    "provider",
    "period_start",
    "period_end",
    "request_count",
    "input_tokens",
    "output_tokens",
    "request_limit",
    "input_token_limit",
    "output_token_limit",
    "updated_at",
]


@st.composite
def usage_sequences(draw):
    count = draw(st.integers(min_value=1, max_value=7))
    events = []
    for _ in range(count):
        events.append(
            (
                draw(st.sampled_from(_PROVIDERS)),
                draw(st.integers(min_value=0, max_value=2)),
                draw(st.sampled_from([0, 7, 12, 23])),
                draw(st.integers(min_value=0, max_value=59)),
                draw(st.booleans()),
                draw(st.integers(min_value=0, max_value=3)),
                draw(st.integers(min_value=0, max_value=500)),
                draw(st.integers(min_value=0, max_value=500)),
                draw(st.from_regex(r"[a-z]{12,24}", fullmatch=True)),
            )
        )
    configure_limits = draw(st.booleans())
    request_limit = draw(st.one_of(st.none(), st.integers(min_value=1, max_value=5000)))
    input_limit = draw(st.one_of(st.none(), st.integers(min_value=1, max_value=50000)))
    output_limit = draw(st.one_of(st.none(), st.integers(min_value=1, max_value=20000)))
    return events, configure_limits, request_limit, input_limit, output_limit


@given(scenario=usage_sequences())
def test_quota_ledger_totals_and_content_free_schema(
    scenario, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirement 8.1**"""
    (
        events,
        configure_limits,
        request_limit,
        input_limit,
        output_limit,
    ) = scenario
    limits = (
        {
            "groq": ProviderQuotaLimits(
                "groq",
                request_limit=request_limit,
                input_token_limit=input_limit,
                output_token_limit=output_limit,
            )
        }
        if configure_limits
        else {}
    )
    path = tmp_path / f"quota-{uuid.uuid4().hex}.sqlite3"
    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        accountant = QuotaAccountant(
            SqliteQuotaLedgerStore(store), fixed_clock, limits=limits
        )
        expected: dict[tuple[str, datetime], list[int]] = {}
        generated_content: list[str] = []
        for (
            provider,
            day,
            hour,
            minute,
            accepted,
            requests,
            input_tokens,
            output_tokens,
            content,
        ) in events:
            generated_content.append(content)
            moment = AT + timedelta(days=day, hours=hour, minutes=minute)
            if not accepted:
                # A rejected provider outcome reports no accepted request and
                # nothing is written to the ledger.
                continue
            accountant.record_usage(
                provider,
                requests=requests,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                at=moment,
            )
            period_start = moment.astimezone(UTC).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            totals = expected.setdefault(
                (provider, period_start), [0, 0, 0]
            )
            totals[0] += requests
            totals[1] += input_tokens
            totals[2] += output_tokens

        assert accountant.record_failures == 0

        for (provider, period_start), (request_total, input_total, output_total) in expected.items():
            ledger = accountant.ledger(
                provider, period_start + timedelta(hours=12)
            )
            assert ledger is not None, (provider, period_start)
            assert ledger.provider == provider
            assert ledger.period_start == period_start
            assert ledger.period_end == period_start + timedelta(days=1)
            assert ledger.request_count == request_total
            assert ledger.input_tokens == input_total
            assert ledger.output_tokens == output_total
            if provider in limits:
                configured = limits[provider]
                assert ledger.request_limit == configured.request_limit
                assert ledger.input_token_limit == configured.input_token_limit
                assert ledger.output_token_limit == configured.output_token_limit
            else:
                assert ledger.request_limit is None
                assert ledger.input_token_limit is None
                assert ledger.output_token_limit is None

        connection = store.connection
        assert connection is not None
        columns = [
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(quota_ledger)"
            ).fetchall()
        ]
        assert columns == _QUOTA_COLUMNS
        rows = connection.execute(
            "SELECT provider, period_start, period_end, request_count, "
            "input_tokens, output_tokens, request_limit, input_token_limit, "
            "output_token_limit, updated_at FROM quota_ledger"
        ).fetchall()
        assert len(rows) == len(expected)
        stored_keys: set[tuple[str, str]] = set()
        for row in rows:
            stored_keys.add((str(row[0]), str(row[1])))
            for content in generated_content:
                assert content not in " ".join(str(value) for value in row)
        expected_starts = {
            (provider, period_start.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
            for provider, period_start in expected
        }
        assert stored_keys == expected_starts
        schema_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' "
            "AND name = 'quota_ledger'"
        ).fetchone()[0]
        for content in generated_content:
            assert content not in schema_sql
            assert content not in str(rows)
    finally:
        store.close()
