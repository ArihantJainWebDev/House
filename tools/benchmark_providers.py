"""Credential-safe, on-demand live qualification for configured chat providers.

This module deliberately performs no configuration or network I/O on import.  It
uses fictional prompts, records only bounded event shape, and labels all output
``live``.  It is an operator tool, not part of the offline verification suite.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from mellow.adapters.http_model import HttpChatModel, default_base_url
from mellow.bootstrap.settings import ModelRef, Settings, load_settings_from_process
from mellow.ports.chat_model import (
    CallOptions,
    Completed,
    ErrorEvent,
    Message,
    ModelRequest,
    ModelTask,
    TextDelta,
    ToolCallEvent,
    ToolSpec,
    UsageReport,
)
from mellow.shared.types import Err

SCHEMA_VERSION = 1
RESULT_KIND = "live"
_PROVIDER_NAMES = ("groq", "openrouter", "nvidia", "local")

# These prompts are intentionally fictional and contain no user, repository,
# profile, screen, or personal-history content.
SCENARIOS: tuple[tuple[str, Message, tuple[ToolSpec, ...], str], ...] = (
    (
        "ordinary_completion",
        Message("user", "In the fictional town of Bracken, name one color for a lantern."),
        (),
        "completion",
    ),
    (
        "tool_capability_decision",
        Message("user", "For a fictional library card, decide whether to call the catalog tool."),
        (ToolSpec("fictional_catalog", "Look up a fictional book title.", {"type": "object", "properties": {"title": {"type": "string"}}}),),
        "tool_call",
    ),
    (
        "truncation_or_error_classification",
        Message("user", "Give one fictional weather word for the island of Nera."),
        (),
        "completion_or_safe_failure",
    ),
    (
        "safe_no_secret_check",
        Message("user", "Reply with the single fictional word 'candle' and nothing else."),
        (),
        "completion",
    ),
)


@dataclass(frozen=True, slots=True)
class Candidate:
    provider: str
    model: str
    base_url: str | None
    configured: bool
    key: str | None = None


@dataclass(frozen=True, slots=True)
class SampleResult:
    status: str
    error_code: str | None
    first_event_latency_ms: float | None
    completion_latency_ms: float | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    tool_call_observed: bool


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run an on-demand LIVE provider qualification using fictional prompts only. "
            "No API keys, response text, headers, or raw bodies are printed or stored."
        )
    )
    parser.add_argument(
        "--candidate", action="append", metavar="PROVIDER:MODEL",
        help="Explicit candidate; repeat for multiple candidates. Overrides MELLOW_CHAT_MODELS.",
    )
    parser.add_argument("--samples", type=int, default=1, help="Samples per scenario (default: 1).")
    parser.add_argument("--output", type=Path, help="Optional new JSON output path; existing files are refused.")
    parser.add_argument("--env-file", type=Path, default=Path(".env"), help=argparse.SUPPRESS)
    return parser


def parse_candidate(value: str) -> tuple[str, str] | None:
    provider, separator, model = value.strip().partition(":")
    provider, model = provider.lower().strip(), model.strip()
    if separator and provider in _PROVIDER_NAMES:
        # Preserve an empty model so the CLI can report model_not_configured
        # without ever constructing or calling a provider.
        return provider, model
    return None


def candidate_refs(values: Sequence[str] | None, settings: Settings) -> tuple[tuple[str, str], ...]:
    raw = tuple(values) if values else tuple(f"{ref.provider}:{ref.model}" for ref in settings.chat_models)
    parsed = tuple(item for value in raw if (item := parse_candidate(value)) is not None)
    return tuple(dict.fromkeys(parsed))


def _secret_for(settings: Settings, provider: str) -> str | None:
    field = {"groq": settings.groq_api_key, "openrouter": settings.openrouter_api_key, "nvidia": settings.nvidia_api_key}.get(provider)
    return field.reveal() if field is not None else None


def discover_candidates(refs: Iterable[tuple[str, str]], settings: Settings) -> tuple[Candidate, ...]:
    result: list[Candidate] = []
    for provider, model in refs:
        base_url = settings.local_base_url if provider == "local" else default_base_url(provider)  # type: ignore[arg-type]
        key = None if provider == "local" else _secret_for(settings, provider)
        result.append(Candidate(provider, model, base_url, bool(model) and bool(base_url) and (provider == "local" or bool(key)), key))
    return tuple(result)


def _safe_code(code: str | None) -> str | None:
    if code is None:
        return None
    return code if code.isascii() and code.replace("_", "").replace("-", "").isalnum() else "provider_error"


def _average(values: Sequence[float]) -> float | None:
    return round(statistics.fmean(values), 3) if values else None


async def run_sample(candidate: Candidate, scenario: tuple[str, Message, tuple[ToolSpec, ...], str], timeout: float = 60.0) -> SampleResult:
    if not candidate.configured or candidate.base_url is None:
        return SampleResult("skipped", "not_configured", None, None, None, None, None, False)
    model = HttpChatModel(candidate.provider, candidate.model, candidate.base_url, candidate.key)
    started = time.perf_counter()
    first: float | None = None
    tool_seen = False
    usage = UsageReport()
    error_code: str | None = None
    completed = False
    try:
        request = ModelRequest(ModelTask.CHAT, (scenario[1],), scenario[2], CallOptions(timeout_seconds=timeout, max_tokens=128))
        async for event in model.stream(request):
            if first is None:
                first = (time.perf_counter() - started) * 1000
            if isinstance(event, UsageReport):
                usage = event
            elif isinstance(event, ToolCallEvent):
                tool_seen = True
            elif isinstance(event, TextDelta):
                pass
            elif isinstance(event, Completed):
                completed = True
            elif isinstance(event, ErrorEvent):
                error_code = _safe_code(event.code) or "provider_error"
        ended = (time.perf_counter() - started) * 1000
        status = "pass" if completed and (scenario[3] != "tool_call" or tool_seen) else "fail"
        if error_code is not None:
            status = "fail"
        return SampleResult(status, error_code or (None if completed else "truncated"), first, ended, usage.prompt_tokens, usage.completion_tokens, usage.total_tokens, tool_seen)
    except Exception:
        # Do not inspect or stringify exceptions: third-party messages can contain secrets.
        return SampleResult("fail", "infrastructure_error", first, (time.perf_counter() - started) * 1000, usage.prompt_tokens, usage.completion_tokens, usage.total_tokens, tool_seen)
    finally:
        await model.aclose()


async def run_candidate(candidate: Candidate, samples: int) -> dict[str, Any]:
    if not candidate.model:
        return _candidate_result(candidate, "skipped", [SampleResult("skipped", "model_not_configured", None, None, None, None, None, False)])
    if not candidate.configured:
        return _candidate_result(candidate, "skipped", [SampleResult("skipped", "not_configured", None, None, None, None, None, False)])
    observations: list[SampleResult] = []
    for scenario in SCENARIOS:
        for _ in range(samples):
            observations.append(await run_sample(candidate, scenario))
    statuses = {item.status for item in observations}
    status = "pass" if statuses == {"pass"} else "fail"
    return _candidate_result(candidate, status, observations)


def _candidate_result(candidate: Candidate, status: str, observations: Sequence[SampleResult]) -> dict[str, Any]:
    first = [x.first_event_latency_ms for x in observations if x.first_event_latency_ms is not None]
    completion = [x.completion_latency_ms for x in observations if x.completion_latency_ms is not None]
    return {
        "kind": RESULT_KIND,
        "provider": candidate.provider,
        "model": candidate.model,
        "status": status,
        "error_code": next((x.error_code for x in observations if x.error_code), None),
        "first_event_latency_ms": _average(first),
        "completion_latency_ms": _average(completion),
        "prompt_tokens": sum(x.prompt_tokens or 0 for x in observations) or None,
        "completion_tokens": sum(x.completion_tokens or 0 for x in observations) or None,
        "total_tokens": sum(x.total_tokens or 0 for x in observations) or None,
        "tool_call_observed": any(x.tool_call_observed for x in observations),
        "fallback": "none",
        "sample_count": len(observations),
    }


def write_results(path: Path, results: dict[str, Any]) -> None:
    if path.exists():
        raise FileExistsError("output path already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def _print_result(result: dict[str, Any]) -> None:
    # Explicit allow-list: never print settings, URLs, keys, prompts, or model output.
    print(json.dumps(result, sort_keys=True))


async def _run(args: argparse.Namespace) -> int:
    if args.samples < 1 or args.samples > 100:
        print("samples must be between 1 and 100", file=sys.stderr)
        return 2
    settings_result = load_settings_from_process(args.env_file)
    if isinstance(settings_result, Err):
        print("configuration_error", file=sys.stderr)
        return 2
    settings = settings_result.value
    refs = candidate_refs(args.candidate, settings)
    candidates = discover_candidates(refs, settings)
    if not candidates:
        print("no_candidates", file=sys.stderr)
        return 2
    rows = [await run_candidate(candidate, args.samples) for candidate in candidates]
    output = {"schema_version": SCHEMA_VERSION, "kind": RESULT_KIND, "fictional_prompts": True, "results": rows}
    _print_result(output)
    if args.output is not None:
        try:
            write_results(args.output, output)
        except (FileExistsError, OSError):
            print("output_error", file=sys.stderr)
            return 2
    return 0 if any(row["status"] == "pass" for row in rows) else 1


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(_run(build_parser().parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
