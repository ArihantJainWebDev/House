"""Content-free provider quota ledger port."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from mellow.memory.types import QuotaLedger


class QuotaLedgerStore(Protocol):
    """Persist provider usage totals without request content."""

    def load(self, provider: str, at: datetime) -> QuotaLedger | None: ...

    def record(self, ledger: QuotaLedger) -> None: ...
