"""Safety and shape tests for the on-demand live benchmark tool."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

pytestmark = pytest.mark.live

_TOOL = Path(__file__).parents[2] / "tools" / "benchmark_providers.py"
_spec = importlib.util.spec_from_file_location("benchmark_providers", _TOOL)
assert _spec and _spec.loader
benchmark = importlib.util.module_from_spec(_spec)
sys.modules["benchmark_providers"] = benchmark
_spec.loader.exec_module(benchmark)

from mellow.bootstrap.settings import Secret, Settings  # noqa: E402


def settings(**kwargs: object) -> Settings:
    values = dict(owner_timezone=ZoneInfo("UTC"), **kwargs)
    return Settings(**values)


def test_parser_explains_live_fictional_and_no_raw_storage() -> None:
    text = benchmark.build_parser().format_help()
    assert "LIVE" in text
    assert "fictional" in text
    assert "raw" in text


def test_candidate_parsing_and_missing_model_are_safe() -> None:
    assert benchmark.parse_candidate("GROQ:fictional-model") == ("groq", "fictional-model")
    assert benchmark.parse_candidate("groq:") == ("groq", "")
    assert benchmark.candidate_refs(["groq:"], settings()) == (("groq", ""),)


def test_no_key_provider_is_skipped_without_constructing_model() -> None:
    candidates = benchmark.discover_candidates((("groq", "fictional-model"),), settings())
    assert candidates[0].configured is False
    result = benchmark._candidate_result(candidates[0], "skipped", [benchmark.SampleResult("skipped", "not_configured", None, None, None, None, None, False)])
    assert result["status"] == "skipped"
    assert result["error_code"] == "not_configured"


def test_local_model_requires_configured_base_url() -> None:
    missing = benchmark.discover_candidates((("local", "fictional-model"),), settings())
    assert missing[0].configured is False
    present = benchmark.discover_candidates((("local", "fictional-model"),), settings(local_base_url="http://127.0.0.1:1234/v1"))
    assert present[0].configured is True


def test_scenario_payloads_are_fictional_and_have_no_owner_terms() -> None:
    forbidden = ("owner", "screen", "repo", "profile", "personal", "history", "authorization", "api_key")
    for _, message, tools, _ in benchmark.SCENARIOS:
        payload = json.dumps({"message": message.content, "tools": [tool.name + tool.description for tool in tools]}).lower()
        assert not any(word in payload for word in forbidden)


def test_candidate_result_contains_only_safe_shape_fields() -> None:
    candidate = benchmark.Candidate("groq", "fictional-model", "https://example.invalid", True)
    result = benchmark._candidate_result(candidate, "pass", [benchmark.SampleResult("pass", None, 1.0, 2.0, 3, 4, 7, True)])
    assert set(result) == {"kind", "provider", "model", "status", "error_code", "first_event_latency_ms", "completion_latency_ms", "prompt_tokens", "completion_tokens", "total_tokens", "tool_call_observed", "fallback", "sample_count"}
    assert result["kind"] == "live"
    assert "candle" not in json.dumps(result)


def test_secret_is_not_present_in_rendered_result() -> None:
    secret = "runtime-secret-value"
    candidate = benchmark.Candidate("groq", "fictional-model", None, False, secret)
    result = benchmark._candidate_result(candidate, "skipped", [benchmark.SampleResult("skipped", "not_configured", None, None, None, None, None, False)])
    assert secret not in json.dumps(result)
    assert repr(Secret(secret)) == "Secret(***)"


def test_output_refuses_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "results.json"
    target.write_text("existing", encoding="utf-8")
    with pytest.raises(FileExistsError):
        benchmark.write_results(target, {"kind": "live"})
    assert target.read_text(encoding="utf-8") == "existing"


def test_exit_code_decisions(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert benchmark.main(["--samples", "0"]) == 2

    async def fake_run(_args: object) -> int:
        return 1

    monkeypatch.setattr(benchmark, "_run", fake_run)
    assert benchmark.main(["--candidate", "groq:fictional-model"]) == 1


def test_import_does_not_load_process_settings_or_perform_io(monkeypatch: pytest.MonkeyPatch) -> None:
    # Import above succeeded without invoking the process settings loader.
    monkeypatch.setattr(benchmark, "load_settings_from_process", lambda *_: (_ for _ in ()).throw(AssertionError("called at import")))
    assert benchmark.SCHEMA_VERSION == 1
