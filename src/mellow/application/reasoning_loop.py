"""The single native tool-calling reasoning path.

Trace wiring is optional. When configured, one RequestTrace covers the full
request and provider model-call records are attached through trace_scope.
Conversation and provider payloads never enter trace events.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from mellow.application.context_assembler import ContextAssembler
from mellow.application.session import ConversationState
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import CapabilityManifest
from mellow.domain.self_model.service import SelfModelService
from mellow.domain.time_context import TimeContext, TimeContextProvider
from mellow.learning.types import SelfExplanation, WeakGroup
from mellow.domain.tooling.registry import ToolRegistry
from mellow.domain.trace.emitter import RequestTrace, TraceEmitter, trace_scope
from mellow.domain.trace.events import EventKind
from mellow.memory.service import MemoryService
from mellow.memory.types import Exchange, ExchangeId, MemoryQuery, SessionId
from mellow.ports.chat_model import Completed as ModelCompleted
from mellow.ports.chat_model import ErrorEvent, Message, TextDelta as ModelTextDelta, ToolCall, ToolCallEvent, ToolSpec as ModelToolSpec
from mellow.ports.privacy import SensitivityDecision, SensitivityGate
from mellow.ports.retrieval import RetrievalService
from mellow.profile.projector import SafeProfileSummary
from mellow.ports.tool import ToolContext, ToolResult
from mellow.shared.ids import new_request_id, new_trace_id
from mellow.shared.types import Err, Ok


@dataclass(frozen=True, slots=True)
class TextDelta:
    text: str
    trace_id: str | None = None


@dataclass(frozen=True, slots=True)
class ToolStarted:
    name: str
    call_id: str
    trace_id: str | None = None


@dataclass(frozen=True, slots=True)
class ToolFinished:
    name: str
    call_id: str
    status: str
    error_code: str | None = None
    duration_ms: float = 0.0
    trace_id: str | None = None


@dataclass(frozen=True, slots=True)
class Completed:
    finish_reason: str
    chars: int
    chunks: int
    trace_id: str | None = None
    reduced_capability: bool = False


@dataclass(frozen=True, slots=True)
class Incomplete:
    reason: str = "truncated"
    chars: int = 0
    chunks: int = 0
    trace_id: str | None = None
    reduced_capability: bool = False


@dataclass(frozen=True, slots=True)
class Failed:
    code: str
    retryable: bool = False
    safe_message: str = "The request failed."
    trace_id: str | None = None
    reduced_capability: bool = False


@dataclass(frozen=True, slots=True)
class Cancelled:
    reason: str = "cancelled"
    trace_id: str | None = None
    reduced_capability: bool = False


ReasoningEvent = TextDelta | ToolStarted | ToolFinished | Completed | Incomplete | Failed | Cancelled


TimeSource = TimeContextProvider | Callable[[], TimeContext | Any]


def _thaw(value: object) -> object:
    if isinstance(value, dict) or hasattr(value, "items"):
        return {key: _thaw(item) for key, item in value.items()}  # type: ignore[union-attr]
    if isinstance(value, (tuple, list)):
        return [_thaw(item) for item in value]
    return value


def _safe_tool_message(result: ToolResult) -> str:
    payload: dict[str, object] = {"status": result.status.value, "error_code": result.error_code}
    if result.data is not None:
        payload["data"] = _thaw(result.data)
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ReasoningLoop:
    def __init__(
        self,
        context_assembler: ContextAssembler,
        provider: ProviderLayer,
        registry: ToolRegistry,
        time_context: TimeSource,
        *,
        max_tool_rounds: int = 5,
        trace_emitter: TraceEmitter | None = None,
        retrieval_service: RetrievalService | None = None,
        memory_service: MemoryService | None = None,
        profile_provider: Callable[[], Iterable[SafeProfileSummary]] | None = None,
        sensitivity_gate: SensitivityGate | None = None,
        self_model: SelfModelService | None = None,
    ) -> None:
        if not isinstance(max_tool_rounds, int) or isinstance(max_tool_rounds, bool) or max_tool_rounds < 0:
            raise ValueError("max_tool_rounds must be a non-negative integer")
        self._assembler = context_assembler
        self._provider = provider
        self._registry = registry
        self._time_context = time_context
        self._max_tool_rounds = max_tool_rounds
        self._trace_emitter = trace_emitter
        self._retrieval_service = retrieval_service
        self._memory_service = memory_service
        self._profile_provider = profile_provider
        self._sensitivity_gate = sensitivity_gate
        self._self_model = self_model

    def _capture_time(self) -> TimeContext | Any:
        value = self._time_context.capture() if isinstance(self._time_context, TimeContextProvider) else self._time_context()
        if isinstance(value, Ok):
            return value.value
        if isinstance(value, Err):
            return value.error
        return value

    @staticmethod
    def _available_tools(registry: ToolRegistry, manifest: CapabilityManifest, supplied: Iterable[Any] | None) -> tuple[ModelToolSpec, ...]:
        source = tuple(supplied) if supplied is not None else tuple(
            spec for spec in registry.specifications()
            if (entry := manifest.get(spec.name)) is not None and entry.availability.value == "available"
        )
        return tuple(
            spec if isinstance(spec, ModelToolSpec) else ModelToolSpec(spec.name, spec.description, _thaw(spec.parameters))
            for spec in source
        )

    @staticmethod
    def _emit(trace: RequestTrace | None, kind: EventKind, data: dict[str, object]) -> None:
        if trace is not None:
            # Trace failures are deliberately non-fatal to the request.
            trace.emit(kind, data)  # type: ignore[arg-type]

    def _emit_sensitivity(self, trace: RequestTrace | None, decision: SensitivityDecision) -> None:
        """Trace the decision shape only: category, route, redaction state."""
        if trace is not None:
            self._emit(trace, EventKind.MEMORY_SENSITIVITY, {
                "category": decision.category or "unclassified",
                "route": "local" if decision.route_local else "hosted",
                "redacted": bool(decision.redacted),
            })

    def _gate_text(self, trace: RequestTrace | None, content: str) -> tuple[str, bool]:
        """Return ``(safe_content, ok)`` for one text field.

        Sensitive content is replaced by the gate's typed redaction when one is
        available.  When redaction is unavailable or changes nothing, the
        result is not safe and the caller must fail closed.  A gate failure is
        also fail-closed: uncertainty never reaches a provider optimistically.
        """
        gate = self._sensitivity_gate
        if gate is None:
            return content, True
        try:
            decision = gate.assess(content)
            if not (decision.route_local or decision.redacted):
                return content, True
            self._emit_sensitivity(trace, decision)
            if not decision.redacted:
                return content, False
            redacted = gate.redact(content)
        except Exception:
            self._emit(trace, EventKind.MEMORY_SENSITIVITY, {
                "category": "unclassified", "route": "local", "redacted": False,
            })
            return content, False
        if not isinstance(redacted, str) or redacted == content:
            return content, False
        return redacted, True

    def _gate_message(self, trace: RequestTrace | None, message: Message) -> tuple[Message, bool]:
        content, ok = self._gate_text(trace, message.content)
        if not ok:
            return message, False
        if not message.tool_calls:
            return (message if content == message.content else replace(message, content=content)), True
        gated_calls: list[ToolCall] = []
        for call in message.tool_calls:
            arguments, call_ok = self._gate_text(trace, call.arguments)
            if not call_ok:
                return message, False
            gated_calls.append(call if arguments == call.arguments else replace(call, arguments=arguments))
        if content == message.content and gated_calls == list(message.tool_calls):
            return message, True
        return replace(message, content=content, tool_calls=tuple(gated_calls)), True

    def _gate_request(self, trace: RequestTrace | None, request: Any) -> tuple[Any, bool]:
        """Gate every message before it can reach the provider."""
        if self._sensitivity_gate is None:
            return request, True
        messages: list[Message] = []
        changed = False
        for message in request.messages:
            gated, ok = self._gate_message(trace, message)
            if not ok:
                return request, False
            if gated is not message:
                changed = True
            messages.append(gated)
        return (replace(request, messages=tuple(messages)) if changed else request), True

    def _trace_arguments(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Redact tool arguments before they enter the Trace Stream."""
        gate = self._sensitivity_gate
        redactor = getattr(gate, "redact_value", None) if gate is not None else None
        if not callable(redactor):
            return arguments
        try:
            redacted = redactor(arguments)
        except Exception:
            return {}
        if hasattr(redacted, "items"):
            return {key: value for key, value in redacted.items()}  # type: ignore[union-attr]
        return {}

    @staticmethod
    def _with_trace(event: ReasoningEvent, trace_id: str | None) -> ReasoningEvent:
        return event if trace_id is None else replace(event, trace_id=trace_id)

    async def handle(
        self,
        message: str | Message,
        *,
        manifest: CapabilityManifest,
        recent_turns: Iterable[Message] = (),
        available_tools: Iterable[Any] | None = None,
        request_id: str | None = None,
        trace_id: str | None = None,
        session_id: SessionId | None = None,
        state: ConversationState | None = None,
        direct_topic: bool = False,
        topic_key: str | None = None,
    ) -> AsyncIterator[ReasoningEvent]:
        trace = self._trace_emitter.begin() if self._trace_emitter is not None else None
        effective_trace_id = str(trace.trace_id) if trace is not None else trace_id
        operational_trace_id = effective_trace_id or str(new_trace_id())
        current = message if isinstance(message, Message) else Message("user", message)
        self._emit(trace, EventKind.INPUT_RECEIVED, {"chars": len(current.content), "channel": "chat"})
        scope = trace_scope(trace) if trace is not None else None
        if scope is None:
            async for event in self._handle(current, manifest=manifest, recent_turns=recent_turns,
                                            available_tools=available_tools, request_id=request_id,
                                            trace_id=operational_trace_id, state=state, trace=None,
                                            session_id=session_id,
                                            direct_topic=direct_topic, topic_key=topic_key):
                yield self._with_trace(event, effective_trace_id)
            return
        with scope:
            async for event in self._handle(current, manifest=manifest, recent_turns=recent_turns,
                                            available_tools=available_tools, request_id=request_id,
                                            trace_id=operational_trace_id, state=state, trace=trace,
                                            session_id=session_id,
                                            direct_topic=direct_topic, topic_key=topic_key):
                yield self._with_trace(event, effective_trace_id)

    async def _handle(
        self,
        current: Message,
        *,
        manifest: CapabilityManifest,
        recent_turns: Iterable[Message],
        available_tools: Iterable[Any] | None,
        request_id: str | None,
        trace_id: str,
        state: ConversationState | None,
        trace: RequestTrace | None,
        session_id: SessionId | None,
        direct_topic: bool,
        topic_key: str | None,
    ) -> AsyncIterator[ReasoningEvent]:
        if current.role != "user":
            self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "error", "chars": 0, "chunks": 0, "error_code": "context_invalid_current"})
            yield Failed("context_invalid_current", safe_message="The request is invalid.")
            return
        tools = self._available_tools(self._registry, manifest, available_tools)
        turns = list(state.snapshot()) if state is not None else list(recent_turns)
        try:
            captured = self._capture_time()
            if isinstance(captured, Exception):
                code = getattr(captured, "code", "context_invalid_time")
                self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "error", "chars": 0, "chunks": 0, "error_code": code})
                yield Failed(code, safe_message="The request context is unavailable.")
                return
            if self._sensitivity_gate is not None:
                # Gate the request before it is assembled or sent anywhere.
                # Redactable content continues as a redacted representation
                # (requirement 5.2); content whose redaction cannot be trusted
                # fails closed to local handling (requirement 5.1).
                current, allowed = self._gate_message(trace, current)
                if not allowed:
                    self._emit(trace, EventKind.REPLY_INCOMPLETE, {
                        "reason": "sensitivity", "chars": 0, "chunks": 0,
                        "error_code": "sensitivity_local_required",
                    })
                    yield Failed("sensitivity_local_required", safe_message="This request requires local handling.")
                    return
            profile = tuple(self._profile_provider() if self._profile_provider is not None else ())
            memories = ()
            if self._retrieval_service is not None:
                memories = tuple(self._retrieval_service.retrieve(MemoryQuery(
                    topic_key=topic_key,
                    direct_question=direct_topic,
                    limit=1_000,
                )))
            # Self-explanation: answer "why did you say that" from the stored
            # trace of a past reply, placed in the system context so the model
            # answers from recorded evidence (Requirement 1).
            explanation: SelfExplanation | None = None
            if self._self_model is not None:
                explanation_request = self._self_explanation_command(current.content)
                if explanation_request is not None:
                    explained = self._self_model.explain(None if explanation_request == "" else explanation_request)
                    if isinstance(explained, Ok):
                        explanation = explained.value
            # Weakness awareness: inject groups scoring below baseline so the
            # model can state uncertainty where it performs poorly (Requirement 3).
            weakness: tuple[WeakGroup, ...] = ()
            if self._self_model is not None:
                weak_result = self._self_model.weakness_disclosure()
                if isinstance(weak_result, Ok):
                    weakness = weak_result.value
            context = self._assembler.assemble(manifest=manifest, time_context=captured, recent_turns=turns,
                                               current_message=current, profile=profile, memories=memories, tools=tools,
                                               self_explanation=explanation, weakness_disclosure=weakness)
            if isinstance(context, Err):
                self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "error", "chars": 0, "chunks": 0, "error_code": context.error.code})
                yield Failed(context.error.code, safe_message="The request context is invalid.")
                return
            request = context.value.request
            self._emit(trace, EventKind.CONTEXT_ASSEMBLED, {
                "messages": len(request.messages), "tools_offered": [tool.name for tool in request.tools],
                "approx_tokens": context.value.estimated_tokens, "budget_tokens": self._assembler.token_budget,
                "manifest_included": context.value.manifest_included,
                "omitted_turns": context.value.omitted_turns,
                "omitted_memories": context.value.omitted_memories,
                "reduced_context": context.value.reduced_context,
            })
        except (TypeError, ValueError):
            self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "error", "chars": 0, "chunks": 0, "error_code": "context_invalid"})
            yield Failed("context_invalid", safe_message="The request context is invalid.")
            return

        command = (
            self._memory_control_command(current.content)
            if self._memory_service is not None
            else None
        )
        if command is not None:
            reply = self._run_memory_control_command(command, session_id)
            if reply is not None:
                self._emit(trace, EventKind.REPLY_DELTA, {"chars": len(reply)})
                yield TextDelta(reply)
                self._emit(trace, EventKind.REPLY_COMPLETED, {
                    "finish_reason": "stop", "chars": len(reply), "chunks": 1,
                })
                yield Completed("stop", len(reply), 1)
                self._persist_exchange(trace, session_id, current, [reply], captured)
                return

        req_id = request_id or str(new_request_id())
        total_text: list[str] = []
        chunks = 0
        rounds = 0
        reduced_capability = False

        while True:
            saw_completion = False
            saw_error = False
            pending_calls: list[ToolCall] = []
            round_text: list[str] = []
            finish_reason = "stop"
            upstream = None
            try:
                # The gate runs immediately before every provider call, so
                # assembled context, profile/memory summaries, prior turns and
                # Tool results cannot reach a model unredacted.
                request, allowed = self._gate_request(trace, request)
                if not allowed:
                    self._emit(trace, EventKind.REPLY_INCOMPLETE, {
                        "reason": "sensitivity",
                        "chars": len("".join(total_text)), "chunks": chunks,
                        "error_code": "sensitivity_local_required",
                    })
                    yield Failed("sensitivity_local_required", safe_message="This request requires local handling.")
                    return
                upstream = self._provider.stream(request)
                reduced_capability = bool(getattr(self._provider, "last_route_reduced", False))
                async for event in upstream:
                    if isinstance(event, ModelTextDelta):
                        chunks += 1
                        round_text.append(event.text)
                        total_text.append(event.text)
                        self._emit(trace, EventKind.REPLY_DELTA, {"chars": len(event.text)})
                        yield TextDelta(event.text)
                    elif isinstance(event, ToolCallEvent):
                        pending_calls.append(ToolCall(event.call_id, event.name, event.arguments))
                    elif isinstance(event, ErrorEvent):
                        saw_error = True
                        self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "error", "chars": len("".join(total_text)), "chunks": chunks, "error_code": event.code})
                        yield Failed(event.code, event.retryable, event.safe_message, reduced_capability=reduced_capability)
                        return
                    elif isinstance(event, ModelCompleted):
                        saw_completion = True
                        finish_reason = event.finish_reason
                        break
            except asyncio.CancelledError:
                self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "cancelled", "chars": len("".join(total_text)), "chunks": chunks, "error_code": "cancelled"})
                yield Cancelled(reduced_capability=reduced_capability)
                raise

            # Explicitly close the provider stream so its attempt recorder runs
            # before the request emits its terminal outcome.
            aclose = getattr(upstream, "aclose", None)
            if aclose is not None:
                await aclose()

            if not saw_completion and not saw_error:
                self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "truncated", "chars": len("".join(total_text)), "chunks": chunks, "error_code": None})
                yield Incomplete(chars=len("".join(total_text)), chunks=chunks, reduced_capability=reduced_capability)
                self._update_state(state, current, total_text)
                return
            if not pending_calls:
                self._emit(trace, EventKind.REPLY_COMPLETED, {"finish_reason": finish_reason, "chars": len("".join(total_text)), "chunks": chunks})
                yield Completed(finish_reason, len("".join(total_text)), chunks, reduced_capability=reduced_capability)
                self._update_state(state, current, total_text)
                self._persist_exchange(trace, session_id, current, total_text, captured)
                return

            turns.append(Message("assistant", "".join(round_text), tool_calls=tuple(pending_calls)))
            rounds += 1
            force_final = rounds >= self._max_tool_rounds
            for call in pending_calls:
                yield ToolStarted(call.name, call.call_id)
                if force_final:
                    result = ToolResult.error("tool_round_limit")
                else:
                    try:
                        args = json.loads(call.arguments)
                    except (TypeError, ValueError, json.JSONDecodeError):
                        result = ToolResult.invalid_arguments()
                    else:
                        if not isinstance(args, dict):
                            result = ToolResult.invalid_arguments()
                        else:
                            self._emit(trace, EventKind.TOOL_INVOKED, {"tool": call.name, "arguments": self._trace_arguments(args), "call_id": call.call_id})
                            result = await self._registry.invoke(call.name, args, ToolContext(req_id, trace_id))
                self._emit(trace, EventKind.TOOL_RESULT, {
                    "tool": call.name, "call_id": call.call_id, "status": result.status.value,
                    "duration_ms": result.duration_ms, "error_code": result.error_code,
                })
                yield ToolFinished(call.name, call.call_id, result.status.value, result.error_code, result.duration_ms)
                tool_message = _safe_tool_message(result)
                # A Tool result or Screen Observation containing Sensitive
                # Data must not reach the next hosted round-trip.  It is
                # redacted before it can re-enter the context, and content
                # whose redaction cannot be trusted fails closed (requirement 5.1).
                tool_message, allowed = self._gate_text(trace, tool_message)
                if not allowed:
                    self._emit(trace, EventKind.REPLY_INCOMPLETE, {
                        "reason": "sensitivity",
                        "chars": len("".join(total_text)), "chunks": chunks,
                        "error_code": "sensitivity_local_required",
                    })
                    yield Failed("sensitivity_local_required", safe_message="This request requires local handling.")
                    return
                turns.append(Message("tool", tool_message, tool_call_id=call.call_id, name=call.name))

            if force_final and rounds > self._max_tool_rounds:
                self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "error", "chars": len("".join(total_text)), "chunks": chunks, "error_code": "tool_round_limit"})
                yield Failed("tool_round_limit", safe_message="The tool round limit was reached.")
                return
            assembled = self._assembler.assemble(manifest=manifest, time_context=captured, recent_turns=turns,
                                                 current_message=current, profile=profile, memories=memories,
                                                 tools=() if force_final else tools,
                                                 reduced_capability=reduced_capability)
            if isinstance(assembled, Err):
                self._emit(trace, EventKind.REPLY_INCOMPLETE, {"reason": "error", "chars": len("".join(total_text)), "chunks": chunks, "error_code": assembled.error.code})
                yield Failed(assembled.error.code, safe_message="The request context is invalid.")
                return
            request = assembled.value.request
            self._emit(trace, EventKind.CONTEXT_ASSEMBLED, {
                "messages": len(request.messages), "tools_offered": [tool.name for tool in request.tools],
                "approx_tokens": assembled.value.estimated_tokens, "budget_tokens": self._assembler.token_budget,
                "manifest_included": assembled.value.manifest_included,
                "omitted_turns": assembled.value.omitted_turns,
                "omitted_memories": assembled.value.omitted_memories,
                "reduced_context": assembled.value.reduced_context,
            })

    @staticmethod
    def _memory_control_command(text: str) -> tuple[str, str] | None:
        """Recognize deterministic Owner memory-control commands.

        Forgetting and Private Mode are store/session state operations
        (Requirement 2.3), not model instructions.  Handling these phrases
        locally keeps them reliable even when a hosted model is unavailable and
        prevents the command text itself from becoming a memory record.
        """
        cleaned = " ".join(text.strip().split())
        if not cleaned or "?" in cleaned:
            return None
        lowered = cleaned.casefold().rstrip(".!").strip()
        private_states = {
            "private mode": "status",
            "private mode status": "status",
            "private mode on": "on",
            "private mode enable": "on",
            "enable private mode": "on",
            "turn on private mode": "on",
            "private mode off": "off",
            "private mode disable": "off",
            "disable private mode": "off",
            "turn off private mode": "off",
        }
        if lowered in private_states:
            return ("private_mode", private_states[lowered])
        for prefix in ("please forget ", "forget "):
            if lowered.startswith(prefix):
                topic = cleaned[len(prefix):].strip(" .!\"'")
                if topic.casefold().startswith("about "):
                    topic = topic[6:].strip(" .!\"'")
                if (
                    topic
                    and len(topic) <= 120
                    and topic.casefold()
                    not in {"it", "this", "that", "everything", "all", "nothing"}
                ):
                    return ("forget", topic)
                return None
        return None

    @staticmethod
    def _self_explanation_command(text: str) -> str | None:
        """Recognize self-explanation requests.

        Returns a trace id when the request names one explicitly, otherwise
        ``""`` to mean "explain the latest stored trace".  Returns ``None``
        when the text is not a self-explanation request.
        """
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return None
        lowered = cleaned.casefold().rstrip(".!?").strip()
        triggers = (
            "why did you say that",
            "why did you say this",
            "why did i get that answer",
            "explain your reply",
            "explain that reply",
            "explain this reply",
            "why that answer",
        )
        for trigger in triggers:
            if lowered == trigger or lowered.startswith(trigger + " "):
                # Optional explicit trace reference: "why did you say that trace <id>"
                remainder = lowered[len(trigger):].strip()
                if remainder.startswith("trace "):
                    candidate = remainder[len("trace "):].strip()
                    if candidate and len(candidate) <= 128:
                        return candidate
                return ""
        return None

    def _run_memory_control_command(
        self, command: tuple[str, str], session_id: SessionId | None
    ) -> str | None:
        service = self._memory_service
        if service is None:
            return None
        kind, value = command
        if kind == "forget":
            result = service.forget_matching(value)
            if isinstance(result, Err):
                return "I could not forget that because memory storage returned an error."
            count = result.value
            if count:
                return (
                    f"Forgotten. I removed {count} memory record(s) matching "
                    f"\"{value}\" from recall."
                )
            return f"No stored memory matched \"{value}\". Nothing was forgotten."
        if session_id is None:
            return "Private mode is available only for an identified chat session."
        if value == "status":
            active = service.is_private_mode(session_id)
        elif value == "on":
            active = service.enable_private_mode(session_id).active
        else:
            active = service.disable_private_mode(session_id).active
        if active:
            return (
                "Private mode is ON for this session. New messages will not be "
                "saved to memory."
            )
        return (
            "Private mode is OFF for this session. New messages will be saved "
            "to memory again."
        )

    @staticmethod
    def _update_state(state: ConversationState | None, current: Message, text: Sequence[str]) -> None:
        if state is not None:
            state.append(current)
            if text:
                state.append(Message("assistant", "".join(text)))

    def _persist_exchange(
        self,
        trace: RequestTrace | None,
        session_id: SessionId | None,
        current: Message,
        total_text: list[str],
        captured: Any,
    ) -> None:
        """Persist the completed exchange to durable memory (non-private only).

        Storage failures never fail a completed reply.
        """
        if self._memory_service is None or session_id is None:
            return
        try:
            created_at = captured.now_utc if hasattr(captured, "now_utc") else captured
            if isinstance(created_at, Exception):
                created_at = datetime.now(UTC)
            exchange = Exchange(
                exchange_id=ExchangeId(uuid.uuid4().hex),
                session_id=session_id,
                created_at=created_at,
                user_turn=self._exchange_text(current.content),
                assistant_turn=self._exchange_text("".join(total_text)),
                private_mode=False,
                completed=True,
                completed_at=created_at,
            )
            result = self._memory_service.complete_exchange(exchange)
            if isinstance(result, Err):
                self._emit(trace, EventKind.MEMORY_SENSITIVITY, {
                    "category": "storage", "route": "local", "redacted": False,
                })
        except Exception:
            # Memory storage must never fail a completed reply.
            pass

    @staticmethod
    def _exchange_text(text: str) -> str:
        """Normalize a turn into the single-line text Exchange accepts.

        Multi-line replies (markdown paragraphs, lists) are normal, while the
        Exchange value deliberately rejects newlines and NUL bytes.  Collapsing
        whitespace keeps the content readable and ensures persistence does not
        silently fail for multi-line answers.
        """
        return " ".join(str(text).replace("\x00", " ").split())
