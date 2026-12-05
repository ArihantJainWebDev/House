"""Deterministic assembly of one model request's bounded context.

The assembler has no model, clock, memory store, or registry side effects.  It
only combines the caller-provided manifest, time snapshot, in-process turns,
and current message into a :class:`ModelRequest`.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import ceil

from mellow.domain.self_model.manifest import CapabilityManifest
from mellow.domain.time_context import TimeContext
from mellow.ports.chat_model import Message, ModelRequest, ModelTask, ToolSpec
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok, Result

MESSAGE_OVERHEAD = 4
TOOL_CALL_OVERHEAD = 8
TOOL_SPEC_OVERHEAD = 4


def _json_value(value: object) -> object:
    """Convert immutable JSON containers used by domain values to JSON values."""
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    return value


def _text_tokens(text: str) -> int:
    return max(1, ceil(len(text.encode("utf-8")) / 4))


def estimate_message_tokens(message: Message) -> int:
    """Return a deterministic conservative estimate for one model message."""
    if not isinstance(message, Message):
        raise ValidationError("message must be a Message", code="context_invalid_message")
    total = MESSAGE_OVERHEAD + _text_tokens(message.content)
    if message.tool_call_id is not None:
        total += _text_tokens(message.tool_call_id)
    if message.name is not None:
        total += _text_tokens(message.name)
    for call in message.tool_calls:
        total += TOOL_CALL_OVERHEAD + _text_tokens(call.call_id) + _text_tokens(call.name)
        total += _text_tokens(call.arguments)
    return total


def estimate_manifest_tokens(manifest: CapabilityManifest) -> int:
    """Return the estimate for the bounded manifest JSON in the system prompt."""
    if not isinstance(manifest, CapabilityManifest):
        raise ValidationError("manifest must be a CapabilityManifest", code="context_invalid_manifest")
    payload = {
        "schema_version": manifest.schema_version,
        "capabilities": [
            {
                "id": entry.id,
                "description": entry.description,
                "permission": entry.permission.value,
                "availability": entry.availability.value,
                "reason": entry.reason,
                "schema": _json_value(entry.schema),
            }
            for entry in manifest.capabilities
        ],
    }
    return _text_tokens(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def _serialize_system(persona: str, manifest: CapabilityManifest, time_context: TimeContext) -> str:
    elapsed: float | None
    if time_context.elapsed_since_previous is None:
        elapsed = None
    else:
        elapsed = time_context.elapsed_since_previous.total_seconds()
    payload = {
        "persona": persona,
        "capability_manifest": {
            "schema_version": manifest.schema_version,
            "capabilities": [
                {
                    "id": entry.id,
                    "description": entry.description,
                    "permission": entry.permission.value,
                    "availability": entry.availability.value,
                    "reason": entry.reason,
                    "schema": _json_value(entry.schema),
                }
                for entry in manifest.capabilities
            ],
        },
        "time_context": {
            "date": time_context.local_date,
            "local_time": time_context.local_time,
            "timezone": time_context.timezone_name,
            "time_of_day": time_context.time_of_day,
            "elapsed_seconds": elapsed,
        },
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _estimate_tools(tools: Sequence[ToolSpec]) -> int:
    total = 0
    for tool in tools:
        encoded = json.dumps(
            {"name": tool.name, "description": tool.description, "parameters": _json_value(tool.parameters)},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        total += TOOL_SPEC_OVERHEAD + _text_tokens(encoded)
    return total


@dataclass(frozen=True, slots=True)
class AssembledContext:
    """A request plus the accounting needed by the later trace stage."""

    request: ModelRequest
    estimated_tokens: int
    omitted_turns: int
    manifest_included: bool = True


class ContextAssembler:
    """Build bounded requests from explicitly supplied, in-process context."""

    def __init__(self, persona: str, token_budget: int) -> None:
        if not isinstance(persona, str) or not persona.strip():
            raise ValidationError("persona must be non-empty", code="context_invalid_persona")
        if not isinstance(token_budget, int) or isinstance(token_budget, bool) or token_budget < 1:
            raise ValidationError("token budget must be positive", code="context_invalid_budget")
        self._persona = persona
        self._token_budget = token_budget

    @property
    def token_budget(self) -> int:
        return self._token_budget

    def assemble(
        self,
        *,
        manifest: CapabilityManifest,
        time_context: TimeContext,
        recent_turns: Iterable[Message],
        current_message: Message,
        tools: Iterable[ToolSpec] = (),
        task: ModelTask = ModelTask.CHAT,
    ) -> Result[AssembledContext, ValidationError]:
        """Assemble a request, retaining the newest prior turns that fit."""
        try:
            if not isinstance(manifest, CapabilityManifest):
                raise ValidationError("manifest must be a CapabilityManifest", code="context_invalid_manifest")
            if not isinstance(time_context, TimeContext):
                raise ValidationError("time context is invalid", code="context_invalid_time")
            if not isinstance(current_message, Message) or current_message.role != "user":
                raise ValidationError("current message must be a user Message", code="context_invalid_current")
            if not isinstance(task, ModelTask):
                task = ModelTask(task)
            prior = tuple(recent_turns)
            if any(not isinstance(message, Message) for message in prior):
                raise ValidationError("recent turns must contain Message values", code="context_invalid_turns")
            available_tools = tuple(tools)
            if any(not isinstance(tool, ToolSpec) for tool in available_tools):
                raise ValidationError("tools must contain ToolSpec values", code="context_invalid_tools")
            ordered_tools = tuple(sorted(available_tools, key=lambda tool: tool.name))
            system = Message("system", _serialize_system(self._persona, manifest, time_context))
            current_cost = estimate_message_tokens(current_message)
            fixed_cost = estimate_message_tokens(system) + current_cost + _estimate_tools(ordered_tools)
            if fixed_cost > self._token_budget:
                raise ValidationError(
                    "system and current message exceed token budget", code="context_budget_exceeded"
                )

            remaining = self._token_budget - fixed_cost
            kept_reversed: list[Message] = []
            for message in reversed(prior):
                cost = estimate_message_tokens(message)
                if cost <= remaining:
                    kept_reversed.append(message)
                    remaining -= cost
            kept = tuple(reversed(kept_reversed))
            messages = (system, *kept, current_message)
            estimated = sum(estimate_message_tokens(message) for message in messages) + _estimate_tools(ordered_tools)
            return Ok(
                AssembledContext(
                    request=ModelRequest(task=task, messages=messages, tools=ordered_tools),
                    estimated_tokens=estimated,
                    omitted_turns=len(prior) - len(kept),
                )
            )
        except (TypeError, ValueError, ValidationError) as error:
            if isinstance(error, ValidationError):
                return Err(error)
            return Err(ValidationError("context input is invalid", code="context_invalid_input", detail=error))
