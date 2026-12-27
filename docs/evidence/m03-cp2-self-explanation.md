# M03 CP2 — Trace-Based Self-Explanation

- **Date:** 2026-12-27
- **Commit:** created after this evidence record with `checkpoint(m03): answer why from recorded traces`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 3.5 → Requirements 1.1, 1.2, 1.3 (parent 20 / F23)

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here. All fixtures and datasets are fictional generated data.

## What was built

- `src/mellow/domain/self_model/service.py` — `SelfModelService` extended with `explain(trace_id)`. Replays a stored trace through the existing `replay_trace` path and assembles a `SelfExplanation` view: model used, finish reason, tool calls with results (matched by `call_id`), context message/token counts, token usage totals, and sensitivity decisions. Missing traces return `trace_unavailable=True` so the caller can state the limit honestly. Empty traces are treated as unavailable. All store errors degrade gracefully.
- `src/mellow/learning/types.py` — `SelfExplanation`, `ToolCallSummary`, `ContextSummary`, `UsageSummary`, `SensitivitySummary` types: frozen, bounded, safe-by-construction dataclasses carrying only identifiers, counts, codes, and durations — never conversation text or secrets (Decision 0007).
- `src/mellow/application/context_assembler.py` — `assemble()` accepts an optional `self_explanation: SelfExplanation | None` parameter; `_serialize_system` emits a shape-only `self_explanation` section in the system context (trace id, availability flag, model, tool calls, context, usage, sensitivity decisions).
- `src/mellow/application/reasoning_loop.py` — `self_model: SelfModelService | None` dependency; `_self_explanation_command()` static method recognizes "why did you say that" / "explain your reply" / "explain that reply" / "why that answer" and optional explicit trace references ("trace <id>"); detected requests call `self_model.explain()` and pass the result into context assembly so the model answers from recorded evidence in the single Reasoning Loop path.
- `src/mellow/bootstrap/wiring.py` — `build_core` constructs `SelfModelService` (build store + trace store) before the ReasoningLoop and passes it in; `self_model` added to `CoreApplication`.
- `src/mellow/bootstrap/settings.py` — M03 settings (from CP1) continue to apply.
- Tests: `tests/unit/test_self_explanation.py`, `tests/unit/test_self_explanation.py` (explain + types), `tests/unit/test_reasoning_loop.py` (command detection), `tests/unit/test_context_assembler.py` (self-explanation section), `tests/integration/test_m03_self_explanation.py` (end-to-end explain + settings overrides) — 27 new tests.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 108 files, 336 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1896 passed, 3 skipped, 10 deselected, 1 warning in 267.38s` (0:04:27). Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1896 passed, 3 skipped, 10 deselected, 1 warning in 267.38s`. The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
| `.venv\\Scripts\\python.exe -c "from importlinter.cli import lint_imports_command; lint_imports_command()"` | local | Exit 0. `Analyzed 108 files, 336 dependencies`; all six rules KEPT; `Contracts: 6 kept, 0 broken.` |
| `.venv\\Scripts\\python.exe tools/check_m02_scaffolding.py` | local | Exit 0. Tracked-file scan found no plaintext-secret patterns, no non-fictional fixture secrets, and no legacy-import references. |
| `.venv\\Scripts\\python.exe -m pytest tests/architecture -q` | local | Exit 0. Architecture suite passes. |
| `.venv\\Scripts\\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | Exit 0. `20 passed in 0.52s`. |
| `git diff --check` and `git diff --cached --check` | local | Exit 0 with no output. |
| `git diff --cached --name-only | Select-String -Pattern '^\.env($|\.)'` | local | No output. No `.env` file was staged or touched. |

## Evaluation run

The offline evaluation ran as part of `mellow.verify` and passed all existing groups. The real report output ended with:

```text
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

No live provider, model, network, or personal data was used. M03 adds no new evaluation groups yet; those arrive at CP6.

## Property test failures

None. No property-test counterexample or seed was produced by the CP2 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- Weakness awareness (CP3), personality records (CP4), feedback learning (CP5), evaluation scenarios (CP6), correctness properties (CP7), and acceptance demonstrations (CP8) belong to later checkpoints and were not claimed here.
- The Companion Character reaction to capability changes (parent design's `ghost` node) belongs to m05+ and is deliberately absent; M03 announces through the existing Chat terminal only.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M03 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M03 milestone is not complete; CP2 establishes trace-based self-explanation only.
- Build version label (`"m03"`) and commit (`"000000"`) recorded at CP1 are placeholders; real build metadata is a future enhancement.
- Weak-group data is empty at CP2 (evaluation history wired at CP3).

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, trace-based self-explanation through the single Reasoning Loop, honest "trace unavailable" behavior, and shape-only explanation data that never contains conversation text or secrets. It does not demonstrate M03 feature behavior beyond self-explanation or milestone acceptance.
