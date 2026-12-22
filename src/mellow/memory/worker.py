"""Durable local extraction worker for M02 memory jobs.

The worker deliberately keeps scheduling policy outside the SQLite adapter. The
adapter owns the short immediate transactions that claim a job or commit a
successful extraction; this module owns local extraction, Private Mode checks,
validation, and bounded retry decisions.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Callable

from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExtractionJob,
    ExtractionJobId,
    LifecycleState,
    MemoryRecord,
    MemorySource,
    SensitivityClass,
    SourceId,
    SourceKind,
)
from mellow.ports.memory import MemoryExtractor, MemoryStore
from mellow.ports.privacy import SensitivityDecision, SensitivityGate
from mellow.ports.trace import TraceSink
from mellow.shared.clock import Clock
from mellow.shared.types import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class ExtractionWorkerConfig:
    """Bounded lease and retry policy for one worker instance."""

    lease_duration: timedelta = timedelta(minutes=5)
    max_attempts: int = 3
    retry_base_delay: timedelta = timedelta(seconds=1)
    retry_max_delay: timedelta = timedelta(minutes=5)

    def __post_init__(self) -> None:
        if not isinstance(self.lease_duration, timedelta) or self.lease_duration.total_seconds() <= 0:
            raise ValueError("lease duration must be positive")
        if not isinstance(self.max_attempts, int) or isinstance(self.max_attempts, bool) or self.max_attempts < 1:
            raise ValueError("max attempts must be positive")
        if not isinstance(self.retry_base_delay, timedelta) or self.retry_base_delay.total_seconds() <= 0:
            raise ValueError("retry base delay must be positive")
        if not isinstance(self.retry_max_delay, timedelta) or self.retry_max_delay < self.retry_base_delay:
            raise ValueError("retry maximum delay must cover the base delay")

    def delay_for(self, attempt_count: int) -> timedelta:
        """Return capped exponential backoff without reading wall-clock time."""
        if attempt_count < 1:
            raise ValueError("attempt count must be positive")
        delay = self.retry_base_delay * (2 ** (attempt_count - 1))
        return min(delay, self.retry_max_delay)


@dataclass(frozen=True, slots=True)
class ExtractionRun:
    """Safe result of one worker poll and optional job attempt."""

    job: ExtractionJob
    status: LifecycleState
    records_derived: int = 0
    failure_code: FailureCode | None = None


Hook = Callable[[object, tuple[MemoryRecord, ...]], None]


class ExtractionWorker:
    """Claim, locally extract, validate, and durably finish one job."""

    def __init__(
        self,
        store: MemoryStore,
        memory_service: MemoryService,
        clock: Clock,
        *,
        worker_id: str = "m02-extractor-1",
        extractor: MemoryExtractor | None = None,
        config: ExtractionWorkerConfig | None = None,
        index_hook: Hook | None = None,
        profile_hook: Hook | None = None,
        sensitivity_gate: SensitivityGate | None = None,
        trace_sink: TraceSink | None = None,
    ) -> None:
        if not isinstance(worker_id, str) or not worker_id.strip() or "\x00" in worker_id:
            raise ValueError("worker id must be a safe non-empty value")
        self._store = store
        self._memory_service = memory_service
        self._clock = clock
        self._worker_id = worker_id
        self._extractor = extractor or memory_service.extractor
        self._config = config or ExtractionWorkerConfig()
        self._index_hook = index_hook
        self._profile_hook = profile_hook
        self._sensitivity_gate = sensitivity_gate or getattr(
            memory_service, "sensitivity_gate", None
        )
        self._trace_sink = trace_sink

    @property
    def worker_id(self) -> str:
        return self._worker_id

    @property
    def config(self) -> ExtractionWorkerConfig:
        return self._config

    def recover_expired_leases(self) -> Result[int, MemoryFailure]:
        """Make abandoned leases available before claiming new work."""
        try:
            return self._store.recover_expired_extraction_leases(self._clock.now_utc())
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe worker boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def run_once(self) -> Result[ExtractionRun | None, MemoryFailure]:
        """Process at most one job; expected extraction failures are persisted."""
        now = self._clock.now_utc()
        recovered = self.recover_expired_leases()
        if isinstance(recovered, Err):
            return recovered
        try:
            claimed = self._store.claim_extraction(
                self._worker_id, now, self._config.lease_duration
            )
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe worker boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))
        if isinstance(claimed, Err):
            return claimed
        job = claimed.value
        if job is None:
            return Ok(None)

        loaded = self._load_exchange(job)
        if isinstance(loaded, Err):
            return self._fail(job, loaded.error.failure_code, now)
        exchange = loaded.value

        # This check covers a queued non-private exchange whose session entered
        # Private Mode before the worker claimed it. Completing the job with no
        # records prevents a later retry from deriving the private exchange.
        if self._private(exchange):
            return self._complete_without_records(job, exchange, now)

        # Apply the Sensitivity Gate before deriving records.  A redacted
        # representation is safe for the local extractor; content whose
        # redaction cannot be trusted fails closed.
        user_turn, allowed = self._gate_text(exchange.user_turn)
        if not allowed:
            return self._fail(job, FailureCode.SENSITIVITY, now)
        assistant_turn, allowed = self._gate_text(exchange.assistant_turn)
        if not allowed:
            return self._fail(job, FailureCode.SENSITIVITY, now)
        gated_exchange = (
            exchange
            if user_turn == exchange.user_turn and assistant_turn == exchange.assistant_turn
            else replace(exchange, user_turn=user_turn, assistant_turn=assistant_turn)
        )

        if self._extractor is None:
            return self._fail(job, FailureCode.EXTRACTION, now)
        try:
            extracted = self._extractor.extract(gated_exchange)
        except MemoryFailure as error:
            return self._fail(job, error.failure_code, now)
        except Exception as exc:  # noqa: BLE001 - extractor details stay local
            return self._fail(job, FailureCode.EXTRACTION, now, detail=exc)

        validation = self._validate_records(extracted)
        if isinstance(validation, Err):
            return self._fail(job, validation.error.failure_code, now)
        records = validation.value

        # Derived metadata must not carry Sensitive Data into the store.
        for record in records:
            for value in (
                record.subject_key,
                record.record_kind,
                record.topic_state.topic_key,
            ):
                if not self._is_safe_text(value):
                    return self._fail(job, FailureCode.SENSITIVITY, now)

        # The extractor may run for an arbitrary amount of time. Re-check after
        # it returns, immediately before the store transaction can derive rows.
        if self._private(exchange):
            return self._complete_without_records(job, exchange, now)
        sources = [
            MemorySource(
                record.source_id,
                SourceKind.EXCHANGE,
                exchange.created_at,
                exchange_id=exchange.exchange_id,
                provenance_label="conversation exchange",
            )
            for record in records
        ]
        try:
            committed = self._store.commit_extraction(
                job.job_id,
                self._worker_id,
                exchange,
                records,
                sources,
                now,
                index_hook=self._index_hook,
                profile_hook=self._profile_hook,
            )
        except MemoryFailure as error:
            return self._fail(job, error.failure_code, now)
        except Exception as exc:  # noqa: BLE001 - safe worker boundary
            return self._fail(job, FailureCode.STORAGE, now, detail=exc)
        if isinstance(committed, Err):
            return self._fail(job, committed.error.failure_code, now)
        return Ok(ExtractionRun(job, LifecycleState.COMPLETED, committed.value))

    # Explicit aliases make the worker convenient for a scheduler and for
    # callers that describe a poll as processing rather than running.
    process_once = run_once
    poll = run_once

    def _load_exchange(self, job: ExtractionJob) -> Result[Exchange, MemoryFailure]:
        try:
            result = self._store.load_exchange(job.exchange_id)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - encrypted-load failures are typed
            return Err(MemoryFailure(FailureCode.ENCRYPTION, detail=exc))
        if isinstance(result, Err):
            return result
        if not isinstance(result.value, Exchange):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        return result

    def _private(self, exchange: Exchange) -> bool:
        try:
            return exchange.private_mode or self._memory_service.is_private_mode(exchange.session_id)
        except Exception:
            # A privacy-state read that cannot be trusted must fail closed.
            return True

    def _emit_sensitivity(self, decision: SensitivityDecision) -> None:
        if self._trace_sink is None:
            return
        if getattr(self._sensitivity_gate, "trace_sink", None) is not None:
            return
        try:
            from mellow.privacy.sensitivity_gate import SensitivityTraceEvent

            self._trace_sink.emit(
                SensitivityTraceEvent(
                    getattr(decision, "category", "") or "unclassified",
                    "local" if getattr(decision, "route_local", True) else "hosted",
                    bool(getattr(decision, "redacted", False)),
                )
            )
        except Exception:
            return

    def _gate_text(self, content: str) -> tuple[str, bool]:
        gate = self._sensitivity_gate
        if gate is None:
            return content, True
        try:
            decision = gate.assess(content)
            if not (decision.route_local or decision.redacted):
                return content, True
            self._emit_sensitivity(decision)
            if not decision.redacted:
                return content, False
            redacted = gate.redact(content)
        except Exception:
            self._emit_sensitivity(
                SensitivityDecision(
                    SensitivityClass.SENSITIVE, True, False, "unclassified"
                )
            )
            return content, False
        if not isinstance(redacted, str) or redacted == content:
            return content, False
        return redacted, True

    def _is_safe_text(self, content: str) -> bool:
        gate = self._sensitivity_gate
        if gate is None:
            return True
        try:
            decision = gate.assess(content)
        except Exception:
            return False
        return not (decision.route_local or decision.redacted)

    @staticmethod
    def _validate_records(value: object) -> Result[list[MemoryRecord], MemoryFailure]:
        if not isinstance(value, list):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        records: list[MemoryRecord] = []
        seen: set[str] = set()
        for record in value:
            if not isinstance(record, MemoryRecord) or record.forgotten or record.lifecycle is LifecycleState.FORGOTTEN:
                return Err(MemoryFailure(FailureCode.VALIDATION))
            if str(record.record_id) in seen:
                return Err(MemoryFailure(FailureCode.VALIDATION))
            seen.add(str(record.record_id))
            records.append(record)
        return Ok(records)

    def _complete_without_records(
        self, job: ExtractionJob, exchange: Exchange, now
    ) -> Result[ExtractionRun, MemoryFailure]:
        try:
            result = self._store.commit_extraction(
                job.job_id, self._worker_id, exchange, [], [], now,
                index_hook=self._index_hook, profile_hook=self._profile_hook,
            )
        except MemoryFailure as error:
            return Err(error)
        if isinstance(result, Err):
            return Err(result.error)
        return Ok(ExtractionRun(job, LifecycleState.COMPLETED, 0))

    def _fail(
        self,
        job: ExtractionJob,
        failure_code: FailureCode,
        now,
        *,
        detail: object | None = None,
    ) -> Result[ExtractionRun, MemoryFailure]:
        # ``detail`` is intentionally accepted only to make the call site clear;
        # it is never passed into a retry row or an Owner-facing result.
        _ = detail
        if not isinstance(failure_code, FailureCode):
            failure_code = FailureCode.UNKNOWN
        dead_letter = job.attempt_count >= self._config.max_attempts
        next_attempt = now if dead_letter else now + self._config.delay_for(job.attempt_count)
        try:
            scheduled = self._store.schedule_extraction_retry(
                job.job_id,
                self._worker_id,
                now,
                next_attempt,
                failure_code,
                dead_letter,
            )
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe worker boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))
        if isinstance(scheduled, Err):
            return Err(scheduled.error)
        return Ok(ExtractionRun(scheduled.value, scheduled.value.status, 0, failure_code))


__all__ = ["ExtractionRun", "ExtractionWorker", "ExtractionWorkerConfig"]
