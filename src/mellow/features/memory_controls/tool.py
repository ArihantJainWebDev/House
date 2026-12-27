"""Memory control tools for Owner data management (CP8 task 9.1).

These tools expose memory inspection, correction, forgetting, export, reset,
Private Mode, profile inspection, topic pause/resume, backup status,
provider quota status, and reduced-capability status.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from mellow.domain.tooling.registry import ToolRegistry
from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    CommandId,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    RecordId,
    SessionId,
    SourceId,
    SourceKind,
    TopicState,
)
from mellow.ports.memory import ForgetSelector, ResetConfirmation
from mellow.ports.health import HealthStatus
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.profile.projector import ProfileProjector
from mellow.quota.accounting import QuotaAccountant
from mellow.shared.types import Err


_NAME = "memory_controls"
_SCHEMA = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}
_DESCRIPTION = (
    "Reports memory controls status and provides management operations. "
    "Operations requiring arguments should use the specific sub-tools."
)


class _MemoryControlsTool:
    """Top-level tool that reports memory controls status and provides sub-operations."""

    name = _NAME
    description = _DESCRIPTION
    permission = PermissionCategory.NONE
    schema = _SCHEMA

    def __init__(
        self,
        registry: ToolRegistry,
        memory_service: MemoryService,
        quota_accountant: QuotaAccountant | None = None,
        backup_service: Any = None,
        profile_projector: ProfileProjector | None = None,
    ) -> None:
        self._registry = registry
        self._memory_service = memory_service
        self._quota_accountant = quota_accountant
        self._backup_service = backup_service
        self._profile_projector = profile_projector

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del args, context
        # Report status of all memory controls
        memory_status = {
            "private_mode": "unknown",
            "topics": [],
            "backup": "unknown",
            "quota": "unknown",
            "reduced_capability": False,
        }

        # Private mode - would need session context
        # For now, report unknown

        # Topics - would need to query store
        # For now, report unknown

        # Backup status
        if self._backup_service is not None:
            manifest = self._backup_service.last_manifest
            if manifest is not None:
                memory_status["backup"] = {
                    "backup_id": str(manifest.backup_id),
                    "created_at": manifest.created_at.isoformat(),
                    "verification": manifest.verification.value,
                    "record_count": manifest.record_count,
                }
            else:
                memory_status["backup"] = "no_backup_yet"
        else:
            memory_status["backup"] = "not_configured"

        # Quota status
        if self._quota_accountant is not None:
            memory_status["quota"] = "configured"
        else:
            memory_status["quota"] = "not_configured"

        return ToolResult.ok(memory_status)


class _InspectMemoryTool:
    name = "memory_inspect"
    description = "Inspect memory records with optional filters"
    permission = PermissionCategory.READ_LOCAL
    schema = {
        "type": "object",
        "properties": {
            "subject_key": {"type": "string"},
            "source_id": {"type": "string"},
            "version_id": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
            "include_forgotten": {"type": "boolean"},
            "direct_question": {"type": "boolean"},
        },
        "required": [],
        "additionalProperties": False,
    }

    def __init__(self, memory_service: MemoryService) -> None:
        self._memory_service = memory_service

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del context
        try:
            query = MemoryQuery(
                subject_key=args.get("subject_key"),
                source_id=args.get("source_id"),
                version_id=args.get("version_id"),
                limit=args.get("limit", 20),
                include_forgotten=args.get("include_forgotten", True),
                direct_question=args.get("direct_question", True),
            )
            result = self._memory_service.inspect(query)
            if isinstance(result, Err):
                return ToolResult.error(result.error.failure_code.value)
            inspections = []
            for inspection in result.value:
                hit = inspection.hit
                source = inspection.source
                versions = inspection.versions
                inspections.append({
                    "hit": {
                        "record_id": str(hit.record_id),
                        "version_id": str(hit.version_id),
                        "source_id": str(hit.source_id),
                        "subject_key": hit.subject_key,
                        "record_kind": hit.record_kind,
                        "relevance_score": hit.relevance_score,
                        "created_at": hit.created_at.isoformat(),
                        "safe_summary": self._memory_service.inspection_safe_summary(
                            inspection
                        ),
                    },
                    "source": {
                        "source_id": str(source.source_id),
                        "source_kind": source.source_kind.value,
                        "provenance_label": source.provenance_label,
                        "created_at": source.created_at.isoformat(),
                    },
                    "versions": [
                        {
                            "version_id": str(v.version_id),
                            "record_id": str(v.record_id),
                            "content_digest": v.content_digest,
                            "supersedes_id": str(v.supersedes_id) if v.supersedes_id else None,
                            "source_id": str(v.source_id),
                            "author": v.author.value,
                            "created_at": v.created_at.isoformat(),
                        }
                        for v in versions
                    ],
                })
            return ToolResult.ok({"inspections": inspections, "count": len(inspections)})
        except MemoryFailure as e:
            return ToolResult.error(e.failure_code.value)
        except Exception as e:
            return ToolResult.error("internal_error")


class _ForgetMemoryTool:
    name = "memory_forget"
    description = (
        "Forget memory records by content query (for example 'coffee') or by "
        "an exact metadata selector (subject_key, source_id, record_id, "
        "version_id)."
    )
    permission = PermissionCategory.DESTRUCTIVE
    schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "subject_key": {"type": "string"},
            "source_id": {"type": "string"},
            "record_id": {"type": "string"},
            "version_id": {"type": "string"},
        },
        "required": [],
        "additionalProperties": False,
    }

    def __init__(self, memory_service: MemoryService) -> None:
        self._memory_service = memory_service

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del context
        query = args.get("query")
        if query is not None:
            if not isinstance(query, str) or not query.strip():
                return ToolResult.error("validation")
            result = self._memory_service.forget_matching(query)
            if isinstance(result, Err):
                return ToolResult.error(result.error.failure_code.value)
            return ToolResult.ok({"forgotten": result.value > 0, "count": result.value})
        selector = ForgetSelector(
            subject_key=args.get("subject_key"),
            source_id=args.get("source_id"),
            record_id=args.get("record_id"),
            version_id=args.get("version_id"),
        )
        result = self._memory_service.forget(selector)
        if isinstance(result, Err):
            return ToolResult.error(result.error.failure_code.value)
        return ToolResult.ok({"forgotten": True})


class _ExportMemoryTool:
    name = "memory_export"
    description = "Export encrypted memory snapshot to a local file"
    permission = PermissionCategory.DESTRUCTIVE
    schema = {
        "type": "object",
        "properties": {
            "destination": {"type": "string"},
        },
        "required": ["destination"],
        "additionalProperties": False,
    }

    def __init__(self, memory_service: MemoryService) -> None:
        self._memory_service = memory_service

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del context
        destination_str = args.get("destination")
        if not isinstance(destination_str, str):
            return ToolResult.error("validation")
        destination = Path(destination_str)
        result = self._memory_service.export(destination)
        if isinstance(result, Err):
            return ToolResult.error(result.error.failure_code.value)
        manifest = result.value
        return ToolResult.ok({
            "destination": str(manifest.destination),
            "record_count": manifest.record_count,
            "content_digest": manifest.content_digest,
        })


class _ResetMemoryTool:
    name = "memory_reset"
    description = "Reset the memory store (requires explicit confirmation)"
    permission = PermissionCategory.DESTRUCTIVE
    schema = {
        "type": "object",
        "properties": {
            "confirmed": {"type": "boolean"},
            "store_reference": {"type": "string"},
        },
        "required": ["confirmed", "store_reference"],
        "additionalProperties": False,
    }

    def __init__(self, memory_service: MemoryService) -> None:
        self._memory_service = memory_service

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del context
        confirmation = ResetConfirmation(
            confirmed=args.get("confirmed", False),
            store_reference=args.get("store_reference", ""),
        )
        result = self._memory_service.reset(confirmation)
        if isinstance(result, Err):
            return ToolResult.error(result.error.failure_code.value)
        return ToolResult.ok({"reset": True})


class _PrivateModeTool:
    name = "private_mode"
    description = "Get or set Private Mode for a session"
    permission = PermissionCategory.DESTRUCTIVE
    schema = {
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
            "active": {"type": "boolean"},
        },
        "required": ["session_id"],
        "additionalProperties": False,
    }

    def __init__(self, memory_service: MemoryService) -> None:
        self._memory_service = memory_service

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del context
        session_id = args.get("session_id")
        active = args.get("active")
        if not isinstance(session_id, str) or not session_id.strip():
            return ToolResult.error("validation")
        typed_session = SessionId(session_id)
        if active is True:
            state = self._memory_service.enable_private_mode(typed_session)
        elif active is False:
            state = self._memory_service.disable_private_mode(typed_session)
        else:
            is_active = self._memory_service.is_private_mode(typed_session)
            return ToolResult.ok({"session_id": session_id, "active": is_active})
        return ToolResult.ok({"session_id": session_id, "active": state.active})


class _ProfileTool:
    name = "memory_profile"
    description = "Inspect the Owner profile derived from memory records"
    permission = PermissionCategory.READ_LOCAL
    schema = {
        "type": "object",
        "properties": {
            "field": {"type": "string"},
        },
        "required": [],
        "additionalProperties": False,
    }

    def __init__(self, profile_projector: ProfileProjector | None) -> None:
        self._profile_projector = profile_projector

    def health(self) -> HealthStatus:
        if self._profile_projector is None:
            return HealthStatus.unavailable(self.name, "not_configured")
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del args, context
        if self._profile_projector is None:
            return ToolResult.error("not_configured")
        try:
            summaries = tuple(self._profile_projector.safe_summaries())
            return ToolResult.ok({
                "profile": [
                    {
                        "field_name": s.field_name,
                        "summary": s.summary,
                        "supporting_record_ids": [str(r) for r in s.supporting_record_ids],
                    }
                    for s in summaries
                ]
            })
        except Exception as e:
            return ToolResult.error("internal_error")


class _TopicTool:
    name = "memory_topic"
    description = "Pause or resume a topic"
    permission = PermissionCategory.DESTRUCTIVE
    schema = {
        "type": "object",
        "properties": {
            "topic_key": {"type": "string"},
            "command_id": {"type": "string"},
            "action": {"type": "string"},
            "provenance_label": {"type": "string"},
        },
        "required": ["topic_key", "command_id", "action"],
        "additionalProperties": False,
    }

    def __init__(self, memory_service: MemoryService) -> None:
        self._memory_service = memory_service

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del context
        topic_key = args.get("topic_key")
        command_id_str = args.get("command_id")
        action = args.get("action")
        provenance = args.get("provenance_label", "owner topic action")

        if not isinstance(topic_key, str) or not isinstance(command_id_str, str) or action not in {"pause", "resume", "status"}:
            return ToolResult.error("validation")

        command_id = CommandId(command_id_str)

        if action == "pause":
            result = self._memory_service.pause_topic(topic_key, command_id, provenance_label=provenance)
        elif action == "resume":
            result = self._memory_service.resume_topic(topic_key, command_id, provenance_label=provenance)
        else:  # status
            result = self._memory_service.topic_state(topic_key)

        if isinstance(result, Err):
            return ToolResult.error(result.error.failure_code.value)

        if action == "status":
            state = result.value
            return ToolResult.ok({
                "topic_key": state.topic_key if state else topic_key,
                "paused": state.paused if state else False,
            })
        return ToolResult.ok({"topic_key": topic_key, "action": action})


class _BackupStatusTool:
    name = "backup_status"
    description = "Get backup service status and last manifest"
    permission = PermissionCategory.READ_LOCAL
    schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}

    def __init__(self, backup_service: Any) -> None:
        self._backup_service = backup_service

    def health(self) -> HealthStatus:
        if self._backup_service is None:
            return HealthStatus.unavailable(self.name, "not_configured")
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del args, context
        if self._backup_service is None:
            return ToolResult.ok({"status": "not_configured"})
        manifest = self._backup_service.last_manifest
        if manifest is None:
            return ToolResult.ok({"status": "no_backup_yet"})
        return ToolResult.ok({
            "backup_id": str(manifest.backup_id),
            "schema_version": manifest.schema_version,
            "encrypted_payload_digest": manifest.encrypted_payload_digest,
            "plaintext_digest": manifest.plaintext_digest,
            "record_count": manifest.record_count,
            "created_at": manifest.created_at.isoformat(),
            "verification": manifest.verification.value,
            "key_reference": manifest.key_reference,
        })


class _QuotaStatusTool:
    name = "quota_status"
    description = "Get provider quota usage and limits"
    permission = PermissionCategory.READ_LOCAL
    schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}

    def __init__(self, quota_accountant: QuotaAccountant | None) -> None:
        self._quota_accountant = quota_accountant

    def health(self) -> HealthStatus:
        if self._quota_accountant is None:
            return HealthStatus.unavailable(self.name, "not_configured")
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del args, context
        if self._quota_accountant is None:
            return ToolResult.ok({"status": "not_configured"})
        accountant = self._quota_accountant
        providers = {}
        for provider in ["groq", "openrouter", "nvidia", "local"]:
            ledger = accountant.ledger(provider)
            limits = accountant.limits_for(provider)
            providers[provider] = {
                "request_count": ledger.request_count if ledger else 0,
                "input_tokens": ledger.input_tokens if ledger else 0,
                "output_tokens": ledger.output_tokens if ledger else 0,
                "request_limit": limits.request_limit if limits else None,
                "input_token_limit": limits.input_token_limit if limits else None,
                "output_token_limit": limits.output_token_limit if limits else None,
                "near_limit": accountant.near_limit(provider),
                "updated_at": ledger.updated_at.isoformat() if ledger else None,
            }
        return ToolResult.ok({"providers": providers})


class _ReducedCapabilityStatusTool:
    name = "reduced_capability_status"
    description = "Check if reduced capability mode is active"
    permission = PermissionCategory.READ_LOCAL
    schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}

    def __init__(self, provider: Any) -> None:
        self._provider = provider

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del args, context
        if self._provider is None:
            return ToolResult.ok({"reduced_capability": False})
        return ToolResult.ok({"reduced_capability": self._provider.last_route_reduced})


def register(
    registry: ToolRegistry,
    memory_service: MemoryService,
    quota_accountant: QuotaAccountant | None = None,
    backup_service: Any = None,
    profile_projector: ProfileProjector | None = None,
    provider: Any = None,
) -> None:
    """Register all memory control tools and their feature metadata."""
    # Register individual tools
    registry.register(_InspectMemoryTool(memory_service))
    registry.register(_ForgetMemoryTool(memory_service))
    registry.register(_ExportMemoryTool(memory_service))
    registry.register(_ResetMemoryTool(memory_service))
    registry.register(_PrivateModeTool(memory_service))
    registry.register(_ProfileTool(profile_projector))
    registry.register(_TopicTool(memory_service))
    registry.register(_BackupStatusTool(backup_service))
    registry.register(_QuotaStatusTool(quota_accountant))
    registry.register(_ReducedCapabilityStatusTool(provider))

    # Register feature metadata
    features = [
        "memory_inspect",
        "memory_forget",
        "memory_export",
        "memory_reset",
        "private_mode",
        "memory_profile",
        "memory_topic",
        "backup_status",
        "quota_status",
        "reduced_capability_status",
    ]
    for feature in features:
        registry.register_feature(feature, {"kind": "tool", "status": "functional"})