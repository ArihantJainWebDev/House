"""Integration coverage for durable local extraction jobs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from mellow.adapters.encrypted_store import AesGcmEncryptedStore
from mellow.adapters.key_provider import DeterministicFakeKeyProvider
from mellow.adapters.sqlite_memory_store import M02_SCHEMA_VERSION, SqliteMemoryStore
from mellow.memory.errors import FailureCode
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExtractionJobId,
    LifecycleState,
    MemoryRecord,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    TopicState,
)
from mellow.memory.worker import ExtractionWorker, ExtractionWorkerConfig
from mellow.shared.types import Err, Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class MutableClock:
    def __init__(self, at: datetime = AT) -> None:
        self.at = at

    def now_utc(self) -> datetime:
        return self.at

    def advance(self, **kwargs) -> None:
        self.at += timedelta(**kwargs)


class LocalExtractor:
    def __init__(self, record_factory=None) -> None:
        self.calls = 0
        self.record_factory = record_factory or (lambda: make_record())

    def extract(self, _exchange):
        self.calls += 1
        return [self.record_factory()]


class FailingExtractor:
    def extract(self, _exchange):
        raise RuntimeError("fictional extractor detail")


class InvalidExtractor:
    def extract(self, _exchange):
        return [object()]


def open_store(path: Path, clock: MutableClock):
    result = SqliteMemoryStore.open(path, clock)
    assert isinstance(result, Ok), result
    return result.value


def make_exchange(exchange_id: str = "exchange-1") -> Exchange:
    return Exchange(
        ExchangeId(exchange_id), SessionId("session-1"), AT,
        user_turn="I like ambient music", assistant_turn="Noted",
        completed=True, completed_at=AT,
    )


def make_record(record_id: str = "record-1") -> MemoryRecord:
    source = SourceId(f"source-{record_id}")
    return MemoryRecord(
        RecordId(record_id), "owner", "preference", MemoryVersionId(f"version-{record_id}"),
        source, SensitivityClass.NORMAL, TopicState("music", False, source, AT), AT, AT,
    )


def enqueue(store, clock, exchange: Exchange) -> None:
    assert store.append_exchange(exchange) == Ok(exchange.exchange_id)
    queued = store.enqueue_extraction(
        exchange.exchange_id,
        ExtractionJobId(f"job-{exchange.exchange_id}"),
        clock.now_utc(),
    )
    assert isinstance(queued, Ok), queued


def make_worker(store, clock, extractor, **kwargs):
    service = MemoryService(store, clock, extractor=extractor)
    return ExtractionWorker(store, service, clock, extractor=extractor, **kwargs)


def test_claim_lease_and_release_are_owner_scoped(store_path: Path) -> None:
    clock = MutableClock()
    store = open_store(store_path, clock)
    try:
        enqueue(store, clock, make_exchange())
        claimed = store.claim_extraction("worker-a", AT, timedelta(minutes=1))
        assert isinstance(claimed, Ok) and claimed.value is not None
        assert claimed.value.status is LifecycleState.LEASED
        assert claimed.value.lease_owner == "worker-a"
        assert store.claim_extraction("worker-b", AT, timedelta(minutes=1)) == Ok(None)
        wrong_owner = store.release_extraction(claimed.value.job_id, "worker-b", AT)
        assert isinstance(wrong_owner, Err)
        assert wrong_owner.error.failure_code is FailureCode.CONFLICT
        assert store.release_extraction(claimed.value.job_id, "worker-a", AT) == Ok(None)
        reclaimed = store.claim_extraction("worker-b", AT, timedelta(minutes=1))
        assert isinstance(reclaimed, Ok) and reclaimed.value is not None
        assert reclaimed.value.attempt_count == 2
    finally:
        store.close()


def test_expired_lease_is_recovered_and_can_be_claimed_by_another_worker(store_path: Path) -> None:
    clock = MutableClock()
    store = open_store(store_path, clock)
    try:
        enqueue(store, clock, make_exchange())
        first = store.claim_extraction("worker-a", AT, timedelta(seconds=5))
        assert isinstance(first, Ok) and first.value is not None
        clock.advance(seconds=6)
        assert store.recover_expired_extraction_leases(clock.now_utc()) == Ok(1)
        second = store.claim_extraction("worker-b", clock.now_utc(), timedelta(minutes=1))
        assert isinstance(second, Ok) and second.value is not None
        assert second.value.attempt_count == 2
    finally:
        store.close()


def test_worker_retries_with_backoff_then_dead_letters_extractor_failures(store_path: Path) -> None:
    clock = MutableClock()
    store = open_store(store_path, clock)
    try:
        enqueue(store, clock, make_exchange())
        worker = make_worker(
            store, clock, FailingExtractor(),
            config=ExtractionWorkerConfig(
                lease_duration=timedelta(minutes=1), max_attempts=3,
                retry_base_delay=timedelta(seconds=5), retry_max_delay=timedelta(seconds=20),
            ),
        )
        first = worker.run_once()
        assert isinstance(first, Ok) and first.value is not None
        assert first.value.status is LifecycleState.RETRY_WAITING
        assert first.value.failure_code is FailureCode.EXTRACTION
        assert first.value.job.next_attempt_at == AT + timedelta(seconds=5)
        clock.advance(seconds=5)
        second = worker.run_once()
        assert isinstance(second, Ok) and second.value is not None
        assert second.value.job.next_attempt_at == AT + timedelta(seconds=15)
        clock.advance(seconds=10)
        third = worker.run_once()
        assert isinstance(third, Ok) and third.value is not None
        assert third.value.status is LifecycleState.DEAD_LETTER
        assert third.value.failure_code is FailureCode.EXTRACTION
        assert store.connection.execute("SELECT status, failure_code FROM extraction_jobs").fetchone() == (
            "dead_letter", "memory_extraction"
        )
    finally:
        store.close()


def test_invalid_extracted_records_use_validation_code_and_do_not_persist(store_path: Path) -> None:
    clock = MutableClock()
    store = open_store(store_path, clock)
    try:
        enqueue(store, clock, make_exchange())
        worker = make_worker(store, clock, InvalidExtractor(), config=ExtractionWorkerConfig(max_attempts=1))
        result = worker.run_once()
        assert isinstance(result, Ok) and result.value is not None
        assert result.value.status is LifecycleState.DEAD_LETTER
        assert result.value.failure_code is FailureCode.VALIDATION
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        store.close()


def test_successful_worker_commits_records_and_runs_hooks_in_transaction(store_path: Path) -> None:
    clock = MutableClock()
    store = open_store(store_path, clock)
    hook_states: list[tuple[str, bool, int]] = []
    try:
        enqueue(store, clock, make_exchange())

        def index_hook(connection, records):
            hook_states.append(("index", connection.in_transaction, len(records)))

        def profile_hook(connection, records):
            hook_states.append(("profile", connection.in_transaction, len(records)))

        worker = make_worker(
            store, clock, LocalExtractor(), index_hook=index_hook, profile_hook=profile_hook
        )
        result = worker.run_once()
        assert isinstance(result, Ok) and result.value is not None
        assert result.value.status is LifecycleState.COMPLETED
        assert result.value.records_derived == 1
        assert hook_states == [("index", True, 1), ("profile", True, 1)]
        assert store.connection.execute("SELECT status FROM extraction_jobs").fetchone() == ("completed",)
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (1,)
    finally:
        store.close()


def test_private_mode_race_after_local_extraction_derives_no_record(store_path: Path) -> None:
    clock = MutableClock()
    store = open_store(store_path, clock)
    try:
        exchange = make_exchange()
        enqueue(store, clock, exchange)
        service = MemoryService(store, clock)

        class RaceExtractor:
            def extract(self, _exchange):
                service.enable_private_mode(SessionId("session-1"))
                return [make_record()]

        worker = ExtractionWorker(store, service, clock, extractor=RaceExtractor())
        result = worker.run_once()
        assert isinstance(result, Ok) and result.value is not None
        assert result.value.status is LifecycleState.COMPLETED
        assert result.value.records_derived == 0
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        store.close()


def test_encrypted_store_loads_exchange_content_before_local_extraction(store_path: Path) -> None:
    clock = MutableClock()
    backing = open_store(store_path, clock)
    encrypted = AesGcmEncryptedStore(
        DeterministicFakeKeyProvider("worker-test"),
        schema_version=M02_SCHEMA_VERSION,
        backing_store=backing,
        store_path=store_path,
    )
    seen: list[tuple[str, str]] = []

    class InspectingExtractor:
        def extract(self, exchange):
            seen.append((exchange.user_turn, exchange.assistant_turn))
            return []

    try:
        service = MemoryService(encrypted, clock)
        assert service.complete_exchange(make_exchange()) == Ok(ExchangeId("exchange-1"))
        assert b"I like ambient music" not in store_path.read_bytes()
        worker = ExtractionWorker(encrypted, service, clock, extractor=InspectingExtractor())
        result = worker.run_once()
        assert isinstance(result, Ok) and result.value is not None
        assert result.value.status is LifecycleState.COMPLETED
        assert seen == [("I like ambient music", "Noted")]
    finally:
        backing.close()


def test_hook_failure_rolls_back_records_and_schedules_retry(store_path: Path) -> None:
    clock = MutableClock()
    store = open_store(store_path, clock)
    try:
        enqueue(store, clock, make_exchange())

        def failing_hook(_connection, _records):
            raise RuntimeError("fictional index outage")

        worker = make_worker(store, clock, LocalExtractor(), index_hook=failing_hook)
        result = worker.run_once()
        assert isinstance(result, Ok) and result.value is not None
        assert result.value.failure_code is FailureCode.INDEX
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
        assert store.connection.execute("SELECT status FROM extraction_jobs").fetchone() == ("retry_waiting",)
    finally:
        store.close()


def test_expired_encrypted_job_recovers_after_store_restart(store_path: Path) -> None:
    """A leased job remains durable and is processed after a service restart."""
    clock = MutableClock()
    first_backing = open_store(store_path, clock)
    provider_seed = "restart-recovery"
    first_encrypted = AesGcmEncryptedStore(
        DeterministicFakeKeyProvider(provider_seed),
        schema_version=M02_SCHEMA_VERSION,
        backing_store=first_backing,
        store_path=store_path,
    )
    exchange = make_exchange("restart-exchange")
    try:
        first_service = MemoryService(first_encrypted, clock)
        assert first_service.complete_exchange(exchange) == Ok(exchange.exchange_id)
        claimed = first_encrypted.claim_extraction(
            "worker-before-restart", clock.now_utc(), timedelta(seconds=5)
        )
        assert isinstance(claimed, Ok) and claimed.value is not None
        assert claimed.value.status is LifecycleState.LEASED
    finally:
        first_backing.close()

    clock.advance(seconds=6)
    restarted_backing = open_store(store_path, clock)
    restarted_encrypted = AesGcmEncryptedStore(
        DeterministicFakeKeyProvider(provider_seed),
        schema_version=M02_SCHEMA_VERSION,
        backing_store=restarted_backing,
        store_path=store_path,
    )
    extractor = LocalExtractor()
    try:
        service = MemoryService(restarted_encrypted, clock, extractor=extractor)
        worker = ExtractionWorker(
            restarted_encrypted,
            service,
            clock,
            worker_id="worker-after-restart",
            extractor=extractor,
            config=ExtractionWorkerConfig(
                lease_duration=timedelta(minutes=1),
                max_attempts=2,
            ),
        )
        result = worker.run_once()

        assert isinstance(result, Ok) and result.value is not None
        assert result.value.status is LifecycleState.COMPLETED
        assert result.value.records_derived == 1
        assert extractor.calls == 1
        assert restarted_encrypted.load_exchange(exchange.exchange_id) == Ok(exchange)
        assert restarted_backing.connection.execute(
            "SELECT status, lease_owner, lease_until FROM extraction_jobs"
        ).fetchone() == ("completed", None, None)
        assert restarted_backing.connection.execute(
            "SELECT COUNT(*) FROM memory_records"
        ).fetchone() == (1,)
    finally:
        restarted_backing.close()
