"""Application-facing orchestration for M02 exchange memory.

The service owns the request-boundary decisions for exchange persistence.  It
never runs extraction inline: a completed non-private exchange is committed
first and then handed to the durable extraction queue.  An optional executor
is useful for local integrations that want to wake a worker immediately, but
its failures are deliberately isolated from the completed exchange.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from concurrent.futures import Executor
from dataclasses import dataclass
from pathlib import Path

from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExtractionJobId,
    CommandId,
    LifecycleState,
    MemoryHit,
    MemoryInspection,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
    normalize_topic_key,
)
from mellow.ports.memory import (
    ExportManifest,
    ForgetSelector,
    MemoryExtractor,
    MemoryStore,
    ResetConfirmation,
)
from mellow.memory.types import SensitivityClass
from mellow.ports.privacy import SensitivityDecision, SensitivityGate
from mellow.ports.trace import TraceSink
from mellow.shared.clock import Clock
from mellow.shared.types import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class ExtractionDispatch:
    """Safe diagnostics for an extraction dispatch attempt."""

    queued: bool
    dispatched: bool
    failure: FailureCode | None = None


def _default_job_id(exchange_id: ExchangeId) -> ExtractionJobId:
    digest = hashlib.sha256(str(exchange_id).encode("utf-8")).hexdigest()[:32]
    return ExtractionJobId(f"job-{digest}")


def _personality_patterns() -> tuple[tuple[str, str], ...]:
    """Patterns that indicate a stable self-statement (opinion or habit).

    Each entry is (pattern, record_kind).  Matching is case-insensitive and
    uses simple substring matching for deterministic fictional-data behavior.
    """
    return (
        ("i like ", "self_opinion"),
        ("i love ", "self_opinion"),
        ("i prefer ", "self_opinion"),
        ("i always ", "self_habit"),
        ("i never ", "self_habit"),
        ("i am ", "self_opinion"),
        ("i'm ", "self_opinion"),
    )


def _extract_personality_statements(text: str) -> tuple[tuple[str, str], ...]:
    """Extract self-statements from fictional exchange text.

    Returns ((statement, kind), ...) tuples.  Matching is deterministic and
    content-free (no secrets, no personal data).
    """
    if not isinstance(text, str) or not text:
        return ()
    lowered = text.casefold()
    statements: list[tuple[str, str]] = []
    for pattern, kind in _personality_patterns():
        start = 0
        while True:
            idx = lowered.find(pattern, start)
            if idx == -1:
                break
            end = lowered.find(".", idx)
            if end == -1:
                end = len(lowered)
            statement = text[idx:end].strip()
            if statement:
                statements.append((statement, kind))
            start = idx + len(pattern)
    return tuple(statements)


def _create_mellow_record(
    statement: str,
    record_kind: str,
    exchange: Exchange,
) -> tuple[MemoryRecord, MemoryVersion, MemorySource] | None:
    """Create one Mellow-subject Memory Record from a self-statement.

    Returns None when the statement cannot be turned into a valid record.
    """
    try:
        stamp = exchange.created_at
        suffix = f"{abs(hash(statement)) % 10_000_000:08d}"
        rid = RecordId(f"rec-mellow-{exchange.exchange_id}-{suffix}")
        sid = SourceId(f"src-mellow-{exchange.exchange_id}-{suffix}")
        vid = MemoryVersionId(f"ver-mellow-{exchange.exchange_id}-{suffix}")
        source = MemorySource(
            sid,
            SourceKind.EXCHANGE,
            stamp,
            exchange_id=exchange.exchange_id,
            provenance_label="conversation exchange",
        )
        record = MemoryRecord(
            rid,
            "mellow",
            record_kind,
            vid,
            sid,
            SensitivityClass.NORMAL,
            TopicState("general", False, sid, stamp),
            stamp,
            stamp,
            lifecycle=LifecycleState.ACTIVE,
        )
        version = MemoryVersion(
            vid,
            rid,
            sid,
            f"digest-mellow-{suffix}",
            stamp,
            statement.encode("utf-8"),
            author=VersionAuthor.SYSTEM,
        )
        return record, version, source
    except Exception:  # noqa: BLE001 - invalid record is skipped
        return None


class MemoryService:
    """Coordinate durable exchange and record operations behind injected ports."""

    def __init__(
        self,
        store: MemoryStore,
        clock: Clock,
        *,
        extractor: MemoryExtractor | None = None,
        executor: Executor | None = None,
        job_id_factory: Callable[[ExchangeId], ExtractionJobId] | None = None,
        private_mode: PrivateMode | None = None,
        trace_sink: TraceSink | None = None,
        sensitivity_gate: SensitivityGate | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._extractor = extractor
        self._executor = executor
        self._job_id_factory = job_id_factory or _default_job_id
        if private_mode is None:
            from mellow.privacy.private_mode import PrivateMode

            private_mode = PrivateMode(trace_sink)
        self._private_mode = private_mode
        self._trace_sink = trace_sink
        self._sensitivity_gate = sensitivity_gate
        self._last_dispatch = ExtractionDispatch(False, False)

    @property
    def extractor(self) -> MemoryExtractor | None:
        """Return the injected local extractor for a durable worker."""

        return self._extractor

    @property
    def private_mode(self) -> PrivateMode:
        """Return the injected session-scoped Private Mode controller."""

        return self._private_mode

    @property
    def sensitivity_gate(self) -> SensitivityGate | None:
        """Return the injected gate used before memory persistence."""

        return self._sensitivity_gate

    def _emit_sensitivity(self, decision) -> None:
        if self._trace_sink is None:
            return
        # A gate built with its own sink already publishes the safe event.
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

    def _sensitive_failure(self, *values: object) -> MemoryFailure | None:
        """Apply the Sensitivity Gate to content before any persistence.

        Detected Sensitive Data is rejected with a typed failure and the safe
        decision metadata is traced.  Uncertainty is fail-closed.
        """
        gate = self._sensitivity_gate
        if gate is None:
            return None
        for value in values:
            if value is None:
                continue
            if isinstance(value, (bytes, bytearray, memoryview)):
                try:
                    value = bytes(value).decode("utf-8")
                except UnicodeDecodeError:
                    # Ciphertext is not plaintext content and is stored as is.
                    continue
            if not isinstance(value, str):
                continue
            try:
                decision = gate.assess(value)
            except Exception:
                self._emit_sensitivity(
                    SensitivityDecision(
                        SensitivityClass.SENSITIVE, True, False, "unclassified"
                    )
                )
                return MemoryFailure(FailureCode.SENSITIVITY)
            if getattr(decision, "route_local", False) or getattr(decision, "redacted", False):
                self._emit_sensitivity(decision)
                return MemoryFailure(FailureCode.SENSITIVITY)
        return None

    def set_private_mode(self, session_id, active: bool) -> PrivateModeState:
        """Set Private Mode for one session without affecting other sessions."""

        state = self._private_mode.set_active(session_id, active)
        # An injected controller may not have been constructed with a sink. In
        # that case the service-level sink still receives the transition event.
        if self._trace_sink is not None and self._private_mode.trace_sink is None:
            from mellow.privacy.private_mode import (
                PrivateModeAction,
                PrivateModeBoundary,
                PrivateModeTraceEvent,
            )

            self._emit_private_mode(
                PrivateModeTraceEvent(
                    session_id,
                    active,
                    PrivateModeBoundary.TRANSITION,
                    PrivateModeAction.ENABLED if active else PrivateModeAction.DISABLED,
                )
            )
        return state

    def enable_private_mode(self, session_id) -> PrivateModeState:
        return self.set_private_mode(session_id, True)

    def disable_private_mode(self, session_id) -> PrivateModeState:
        return self.set_private_mode(session_id, False)

    def is_private_mode(self, session_id) -> bool:
        """Return the mode for one session, never a process-wide flag."""

        return self._private_mode.is_active(session_id)

    def _private_at_boundary(
        self, session_id, boundary: PrivateModeBoundary
    ) -> bool:
        active = self._private_mode.boundary_active(session_id, boundary)
        if active and self._trace_sink is not None and self._private_mode.trace_sink is None:
            from mellow.privacy.private_mode import (
                PrivateModeAction,
                PrivateModeBoundary,
                PrivateModeTraceEvent,
            )

            action = (
                PrivateModeAction.REQUEST_BLOCKED
                if boundary is PrivateModeBoundary.REQUEST
                else PrivateModeAction.EXTRACTION_BLOCKED
            )
            self._emit_private_mode(
                PrivateModeTraceEvent(session_id, True, boundary, action)
            )
        return active

    def _emit_private_mode(self, event: PrivateModeTraceEvent) -> None:
        try:
            self._trace_sink.emit(event)  # type: ignore[union-attr]
        except Exception:
            return

    @property
    def last_dispatch(self) -> ExtractionDispatch:
        """Return safe status for the most recent exchange completion."""

        return self._last_dispatch

    def complete_exchange(self, exchange: Exchange) -> Result[ExchangeId, MemoryFailure]:
        """Persist a completed exchange and enqueue non-private extraction.

        Private exchanges intentionally return success without touching the
        store.  For non-private exchanges, the durable exchange append is the
        reply-critical operation.  Queue or worker failures are recorded in
        ``last_dispatch`` and never turn an already completed reply into an
        error.
        """

        if not isinstance(exchange, Exchange):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        from mellow.privacy.private_mode import (
            PrivateModeAction,
            PrivateModeBoundary,
            PrivateModeTraceEvent,
        )

        mode_active = self._private_at_boundary(
            exchange.session_id, PrivateModeBoundary.REQUEST
        )
        private = exchange.private_mode or mode_active
        if private:
            # The request boundary returns success to the caller but performs
            # no durable write and no queue creation. A payload-level private
            # flag is also honored when no session mode is enabled.
            if exchange.private_mode and not mode_active:
                self._emit_private_mode(
                    PrivateModeTraceEvent(
                        exchange.session_id,
                        True,
                        PrivateModeBoundary.REQUEST,
                        PrivateModeAction.REQUEST_BLOCKED,
                    )
                )
            self._last_dispatch = ExtractionDispatch(False, False)
            return Ok(exchange.exchange_id)

        failure = self._sensitive_failure(exchange.user_turn, exchange.assistant_turn)
        if failure is not None:
            self._last_dispatch = ExtractionDispatch(False, False)
            return Err(failure)

        try:
            stored = self._store.append_exchange(exchange)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - request boundary is typed
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))
        if isinstance(stored, Err):
            return stored

        # Also directly derive memory records from the exchange so the
        # conversation is retrievable immediately, even without a background
        # extractor worker.  When an extractor is configured, it owns record
        # derivation; failures here are silent and never fail a reply.
        if self._extractor is None:
            self._append_records_from_exchange(exchange)

        queued = False
        queue_failure: FailureCode | None = None
        try:
            job = self._store.enqueue_extraction(
                exchange.exchange_id,
                self._job_id_factory(exchange.exchange_id),
                self._clock.now_utc(),
            )
            if isinstance(job, Ok):
                queued = True
            else:
                queue_failure = job.error.failure_code
        except MemoryFailure as error:
            queue_failure = error.failure_code
        except Exception:
            queue_failure = FailureCode.EXTRACTION

        dispatched = False
        if queued and self._extractor is not None and self._executor is not None:
            try:
                self._executor.submit(self._extract_in_background, exchange)
                dispatched = True
            except Exception:
                # The durable queue remains the source of truth if waking a
                # worker is unavailable.
                queue_failure = queue_failure or FailureCode.EXTRACTION
        self._last_dispatch = ExtractionDispatch(queued, dispatched, queue_failure)
        return Ok(exchange.exchange_id)

    def _append_records_from_exchange(self, exchange: Exchange) -> None:
        """Create memory records directly from exchange content for immediate retrieval.

        Storage or validation failures are silently ignored - they must never
        fail a completed reply.  Private exchanges are skipped entirely.
        """
        from mellow.memory.types import (
            LifecycleState,
            MemoryRecord,
            MemorySource,
            MemoryVersion,
            MemoryVersionId,
            RecordId,
            SensitivityClass,
            SourceId,
            TopicState,
            VersionAuthor,
        )

        timestamp = exchange.created_at

        def _make_record(role: str, content: str, author: VersionAuthor) -> None:
            try:
                rid = RecordId(f"rec-{exchange.exchange_id}-{role}")
                sid = SourceId(f"src-{exchange.exchange_id}-{role}")
                vid = MemoryVersionId(f"ver-{exchange.exchange_id}-{role}")
                source = MemorySource(
                    sid,
                    SourceKind.EXCHANGE,
                    timestamp,
                    exchange_id=exchange.exchange_id,
                    provenance_label="conversation exchange",
                )
                record = MemoryRecord(
                    rid,
                    "owner",
                    "conversation",
                    vid,
                    sid,
                    SensitivityClass.NORMAL,
                    TopicState("general", False, sid, timestamp),
                    timestamp,
                    timestamp,
                    lifecycle=LifecycleState.ACTIVE,
                )
                version = MemoryVersion(
                    vid,
                    rid,
                    sid,
                    f"digest-{exchange.exchange_id}-{role}",
                    timestamp,
                    content.encode("utf-8"),
                    author=author,
                )
                self.append_record(record, source=source, version=version)
            except Exception:
                pass

        # Remember what the user told us; the assistant's reply is context,
        # not new user information to persist.  Questions are not facts, so
        # they are kept in the exchange only.
        if exchange.user_turn and self._rememberable_turn(exchange.user_turn):
            _make_record("user", exchange.user_turn, VersionAuthor.OWNER)

    @staticmethod
    def _rememberable_turn(turn: str) -> bool:
        text = turn.strip()
        if not text or "?" in text:
            return False
        lowered = text.casefold()
        # Owner memory-control commands are not facts to remember.  Storing
        # "Forget coffee" as a memory record would make coffee reappear in
        # later retrieval even after the original record was forgotten.
        if lowered.startswith(
            (
                "forget ",
                "forget about ",
                "private mode",
                "enable private mode",
                "disable private mode",
                "turn on private mode",
                "turn off private mode",
            )
        ):
            return False
        first = lowered.split()[0]
        return first not in {
            "forget",
            "what", "who", "where", "when", "why", "how",
            "do", "does", "did", "can", "could", "would", "should",
            "is", "are", "am", "was", "were", "have", "has", "had", "will",
        }

    # ``complete`` is a small compatibility alias for callers that name the
    # operation after the request lifecycle rather than the stored object.
    complete = complete_exchange

    def append_source(self, source: MemorySource) -> Result[SourceId, MemoryFailure]:
        """Append one source through the canonical store."""

        if not isinstance(source, MemorySource):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        failure = self._sensitive_failure(source.provenance_label)
        if failure is not None:
            return Err(failure)
        try:
            return self._store.append_source(source)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe application boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def append_record(
        self,
        record: MemoryRecord,
        *,
        source: MemorySource | None = None,
        version: MemoryVersion | None = None,
    ) -> Result[RecordId, MemoryFailure]:
        """Append a record with its source and initial immutable version."""

        if not isinstance(record, MemoryRecord):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        if source is not None and not isinstance(source, MemorySource):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        if version is not None and not isinstance(version, MemoryVersion):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        failure = self._sensitive_failure(
            record.subject_key,
            record.record_kind,
            record.topic_state.topic_key,
            source.provenance_label if source is not None else None,
            version.content_digest if version is not None else None,
            version.encrypted_content if version is not None else None,
        )
        if failure is not None:
            return Err(failure)
        try:
            return self._store.append_record(record, source=source, version=version)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe application boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def supersede(
        self, record_id: RecordId, version: MemoryVersion
    ) -> Result[None, MemoryFailure]:
        """Append a new version without mutating immutable history."""

        if not isinstance(record_id, RecordId) or not isinstance(version, MemoryVersion):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        failure = self._sensitive_failure(version.content_digest, version.encrypted_content)
        if failure is not None:
            return Err(failure)
        try:
            return self._store.supersede(record_id, version)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe application boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def inspect_versions(
        self, record_id: RecordId
    ) -> Result[list[MemoryVersion], MemoryFailure]:
        """Inspect a copied list of frozen versions in chain order."""

        if not isinstance(record_id, RecordId):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        try:
            result = self._store.list_versions(record_id)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe application boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))
        if isinstance(result, Err):
            return result
        return Ok(list(result.value))

    list_versions = inspect_versions

    @property
    def store_reference(self) -> str:
        """Return the identity that reset confirmations must bind to."""
        reference = getattr(self._store, "store_reference", None)
        if isinstance(reference, str) and reference.strip():
            return reference
        # A store without a public identity is still bound to this service's
        # injected instance, without exposing object reprs or memory content.
        digest = hashlib.sha256(
            f"{type(self._store).__module__}.{type(self._store).__qualname__}:{id(self._store)}".encode()
        ).hexdigest()[:32]
        return f"memory-store:{digest}"

    def topic_state(
        self, topic_key: str
    ) -> Result[TopicState | None, MemoryFailure]:
        """Return one store-scoped topic state using its normalized key."""
        if not isinstance(topic_key, str):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        try:
            normalized = normalize_topic_key(topic_key)
            return self._store.get_topic_state(normalized)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe application boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def _change_topic_state(
        self,
        topic_key: str,
        command_id: CommandId,
        *,
        paused: bool,
        provenance_label: str,
    ) -> Result[TopicState, MemoryFailure]:
        """Apply one explicit Owner pause/resume transition atomically."""
        if not isinstance(topic_key, str) or not isinstance(command_id, CommandId):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        failure = self._sensitive_failure(topic_key, provenance_label)
        if failure is not None:
            return Err(failure)
        try:
            normalized = normalize_topic_key(topic_key)
            now = self._clock.now_utc()
            # Source IDs are deterministic for a command/action pair. Repeating
            # the same command therefore reuses its source and is idempotent.
            digest = hashlib.sha256(
                f"topic:{'pause' if paused else 'resume'}:{command_id}".encode("utf-8")
            ).hexdigest()[:32]
            source = MemorySource(
                SourceId(f"topic-command-{digest}"),
                SourceKind.OWNER_COMMAND,
                now,
                command_id=command_id,
                provenance_label=provenance_label,
            )
            state = TopicState(normalized, paused, source.source_id, now)
            result = self._store.set_topic_state(state, source)
            if isinstance(result, Err):
                return result
            return Ok(result.value)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - validation/storage details stay safe
            return Err(MemoryFailure(FailureCode.VALIDATION, detail=exc))

    def pause_topic(
        self,
        topic_key: str,
        command_id: CommandId,
        *,
        provenance_label: str = "owner pause",
    ) -> Result[TopicState, MemoryFailure]:
        """Pause proactive retrieval for a topic without deleting its records."""
        return self._change_topic_state(
            topic_key,
            command_id,
            paused=True,
            provenance_label=provenance_label,
        )

    def resume_topic(
        self,
        topic_key: str,
        command_id: CommandId,
        *,
        provenance_label: str = "owner resume",
    ) -> Result[TopicState, MemoryFailure]:
        """Restore proactive retrieval eligibility for a topic."""
        return self._change_topic_state(
            topic_key,
            command_id,
            paused=False,
            provenance_label=provenance_label,
        )

    def inspect(
        self,
        query: MemoryQuery | None = None,
        *,
        subject_key: str | None = None,
        source_id: str | None = None,
        version_id: str | None = None,
        limit: int = 20,
    ) -> Result[list[MemoryInspection], MemoryFailure]:
        """Inspect records with safe provenance and immutable version history."""
        if query is not None and any(
            value is not None for value in (subject_key, source_id, version_id)
        ):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        if query is None:
            try:
                query = MemoryQuery(
                    subject_key=subject_key,
                    source_id=source_id,
                    version_id=version_id,
                    limit=limit,
                    include_forgotten=True,
                    direct_question=True,
                )
            except Exception as exc:  # noqa: BLE001 - fixed error at boundary
                return Err(MemoryFailure(FailureCode.VALIDATION, detail=exc))
        if not isinstance(query, MemoryQuery):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        try:
            hits = self._store.query(query)
            if isinstance(hits, Err):
                return hits
            inspected: list[MemoryInspection] = []
            for hit in hits.value:
                versions = self._store.list_versions(hit.record_id)
                if isinstance(versions, Err):
                    return versions
                source = self._store.get_source(hit.source_id)
                if isinstance(source, Err):
                    return source
                inspected.append(
                    MemoryInspection(hit, source.value, tuple(versions.value))
                )
            return Ok(inspected)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - no store details cross boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    inspect_records = inspect

    @staticmethod
    def inspection_safe_summary(inspection: MemoryInspection) -> str:
        """Render a bounded current-content summary for an Owner inspection.

        The canonical inspection value remains metadata-only.  Owner-facing
        control surfaces (the API and the memory_inspect tool) call this helper
        to show what a record contains.  Forgotten, superseded, and non-normal
        records keep an empty summary so inspection cannot resurrect content
        that recall must exclude.
        """
        hit = inspection.hit
        if hit.safe_summary:
            return hit.safe_summary
        if hit.sensitivity is not SensitivityClass.NORMAL:
            return ""
        if hit.lifecycle in {LifecycleState.FORGOTTEN, LifecycleState.SUPERSEDED}:
            return ""
        for version in inspection.versions:
            if str(version.version_id) != str(hit.version_id):
                continue
            payload = getattr(version, "encrypted_content", b"")
            if isinstance(payload, (bytes, bytearray, memoryview)):
                try:
                    text = bytes(payload).decode("utf-8")
                except UnicodeDecodeError:
                    return ""
            elif isinstance(payload, str):
                text = payload
            else:
                return ""
            summary = " ".join(text.split())
            if len(summary) > 500:
                summary = summary[:499].rstrip() + "\u2026"
            return summary
        return ""

    def forget_matching(self, text: str, *, limit: int = 10_000) -> Result[int, MemoryFailure]:
        """Forget active normal records whose current content contains ``text``.

        This is the state-backed implementation behind Owner phrased forget
        requests such as "Forget coffee".  It reads current version content
        locally, then forgets each matching record through the canonical store
        forget operation so retrieval and profile projections are updated.
        The returned count is the number of records transitioned to forgotten.
        """
        if not isinstance(text, str) or not text.strip() or len(text) > 200:
            return Err(MemoryFailure(FailureCode.VALIDATION))
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            return Err(MemoryFailure(FailureCode.VALIDATION))
        needle = " ".join(text.split()).casefold()
        if not needle:
            return Err(MemoryFailure(FailureCode.VALIDATION))
        try:
            result = self._store.query(
                MemoryQuery(
                    include_forgotten=False,
                    direct_question=True,
                    sensitivity=SensitivityClass.NORMAL,
                    limit=limit,
                )
            )
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe application boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))
        if isinstance(result, Err):
            return result
        forgotten = 0
        for hit in result.value:
            if (
                hit.lifecycle is LifecycleState.FORGOTTEN
                or hit.sensitivity is not SensitivityClass.NORMAL
            ):
                continue
            try:
                versions = self._store.list_versions(hit.record_id)
            except MemoryFailure as error:
                return Err(error)
            except Exception as exc:  # noqa: BLE001 - safe application boundary
                return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))
            if isinstance(versions, Err):
                return versions
            content = None
            for version in versions.value:
                if str(version.version_id) != str(hit.version_id):
                    continue
                payload = getattr(version, "encrypted_content", b"")
                if isinstance(payload, (bytes, bytearray, memoryview)):
                    try:
                        content = bytes(payload).decode("utf-8")
                    except UnicodeDecodeError:
                        content = None
                elif isinstance(payload, str):
                    content = payload
                break
            if content is None or needle not in content.casefold():
                continue
            try:
                outcome = self._store.forget(ForgetSelector(record_id=str(hit.record_id)))
            except MemoryFailure as error:
                return Err(error)
            except Exception as exc:  # noqa: BLE001 - safe application boundary
                return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))
            if isinstance(outcome, Err):
                return outcome
            forgotten += 1
        return Ok(forgotten)

    def forget(self, selector: ForgetSelector) -> Result[None, MemoryFailure]:
        """Change canonical lifecycle state so retrieval/profile filters exclude it."""
        if not isinstance(selector, ForgetSelector):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        values = (selector.subject_key, selector.source_id, selector.record_id, selector.version_id)
        if not any(isinstance(value, str) and value.strip() for value in values):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        if any(value is not None and not isinstance(value, str) for value in values):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        try:
            result = self._store.forget(selector)
            return result if isinstance(result, Err) else Ok(None)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - store details stay private
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def export(self, destination: Path) -> Result[ExportManifest, MemoryFailure]:
        """Create a new encrypted-store snapshot and refuse path collisions."""
        if not isinstance(destination, Path):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        try:
            if destination.exists():
                return Err(MemoryFailure(FailureCode.CONFLICT))
            result = self._store.export(destination)
            return result
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe result boundary
            return Err(MemoryFailure(FailureCode.BACKUP, detail=exc))

    def reset(self, confirmation: ResetConfirmation) -> Result[None, MemoryFailure]:
        """Reset only after explicit confirmation for this active store."""
        if not isinstance(confirmation, ResetConfirmation):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        if not confirmation.confirmed:
            return Err(MemoryFailure(FailureCode.CONFLICT))
        if confirmation.store_reference != self.store_reference:
            return Err(MemoryFailure(FailureCode.CONFLICT))
        try:
            result = self._store.reset(confirmation)
            return result if isinstance(result, Err) else Ok(None)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - safe result boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def _extract_in_background(self, exchange: Exchange) -> None:
        """Run optional immediate extraction without crossing the reply boundary."""

        try:
            self.extract_exchange(exchange)
        except Exception:
            # Executor futures must not surface extraction exceptions to the
            # request thread. The durable worker can retry the queued job.
            return

    def extract_exchange(self, exchange: Exchange) -> Result[int, MemoryFailure]:
        """Extract and append records for a previously completed exchange.

        This hook is intentionally independent from ``complete_exchange`` so a
        durable worker can call it later.  It treats extractor and append
        failures as typed background failures; callers that already returned a
        reply are unaffected.
        """

        if not isinstance(exchange, Exchange):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        from mellow.privacy.private_mode import (
            PrivateModeAction,
            PrivateModeBoundary,
            PrivateModeTraceEvent,
        )

        mode_active = self._private_at_boundary(
            exchange.session_id, PrivateModeBoundary.EXTRACTION
        )
        if exchange.private_mode or mode_active:
            if exchange.private_mode and not mode_active:
                self._emit_private_mode(
                    PrivateModeTraceEvent(
                        exchange.session_id,
                        True,
                        PrivateModeBoundary.EXTRACTION,
                        PrivateModeAction.EXTRACTION_BLOCKED,
                    )
                )
            return Ok(0)
        failure = self._sensitive_failure(exchange.user_turn, exchange.assistant_turn)
        if failure is not None:
            return Err(failure)
        if self._extractor is None:
            return Err(MemoryFailure(FailureCode.EXTRACTION))
        try:
            records = self._extractor.extract(exchange)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # noqa: BLE001 - extractor details stay private
            return Err(MemoryFailure(FailureCode.EXTRACTION, detail=exc))
        # A worker can receive a non-private queued exchange and race with a
        # later mode transition. Re-check before any derived record is written.
        if self._private_at_boundary(exchange.session_id, PrivateModeBoundary.EXTRACTION):
            return Ok(0)
        appended = 0
        for record in records:
            if not isinstance(record, MemoryRecord):
                return Err(MemoryFailure(FailureCode.EXTRACTION))
            source = MemorySource(
                record.source_id,
                SourceKind.EXCHANGE,
                created_at=exchange.created_at,
                exchange_id=exchange.exchange_id,
                provenance_label="conversation exchange",
            )
            result = self.append_record(record, source=source)
            if isinstance(result, Err):
                if result.error.failure_code is FailureCode.SENSITIVITY:
                    return result
                return Err(MemoryFailure(FailureCode.EXTRACTION, detail=result.error))
            appended += 1
        # Personality capture: stable self-statements from the assistant turn
        # become Mellow-subject Memory Records (subject "mellow"), kept separate
        # from Owner records by the subject key.  Private Mode suppresses capture.
        if not exchange.private_mode and not mode_active:
            personality = _extract_personality_statements(exchange.assistant_turn)
            for statement, kind in personality:
                created = _create_mellow_record(statement, kind, exchange)
                if created is None:
                    continue
                record, version, source = created
                result = self.append_record(record, source=source, version=version)
                if isinstance(result, Err):
                    if result.error.failure_code is FailureCode.SENSITIVITY:
                        return result
                    return Err(MemoryFailure(FailureCode.EXTRACTION, detail=result.error))
                appended += 1
        return Ok(appended)


__all__ = ["ExtractionDispatch", "MemoryService"]
