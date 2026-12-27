# M03 CP3 — Weakness Awareness from Evaluation

- **Date:** 2026-12-27
- **Commit:** created after this evidence record with `checkpoint(m03): disclose weak areas from evaluation`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 4.5 → Requirements 3.1, 3.2, 3.3 (parent 22 / F26)

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here. All fixtures and datasets are fictional generated data.

## What was built

- `src/mellow/adapters/sqlite_evaluation_history.py` — `SqliteEvaluationHistoryStore`, the Evaluation History Store adapter over the Trace Store's existing `eval_runs` and `eval_group_results` tables (created in m01 CP2, no new migration). Reads the latest run id, per-group score/baseline tuples, and runs since a timestamp. All storage errors degrade to typed `LearningFailure` values; a closed connection is handled without crashing.
- `src/mellow/domain/self_model/service.py` — `SelfModelService` extended with:
  - `weak_groups()`: reads the latest evaluation run, compares each group's score against its stored baseline, returns groups scoring below target as `WeakGroup` values. Degrades to empty when evaluation history is unavailable.
  - `weakness_disclosure()`: same data, named for the context-assembler caller.
  - `life_story()` now includes weak groups in the returned view.
- `src/mellow/application/context_assembler.py` — `assemble()` accepts an optional `weakness_disclosure: Sequence[WeakGroup] | None` parameter; `_serialize_system` emits a shape-only `weakness_disclosure` section in the system context (group names, scores, targets — never conversation text or secrets).
- `src/mellow/application/reasoning_loop.py` — calls `self_model.weakness_disclosure()` and injects the result into context assembly so the model can state uncertainty where it performs poorly.
- `src/mellow/bootstrap/wiring.py` — `build_core` constructs `SqliteEvaluationHistoryStore` and passes it to `SelfModelService` before the ReasoningLoop.
- `src/mellow/bootstrap/settings.py` — M03 settings (from CP1) continue to apply; `weakness_disclosure` defaults to `True`.
- Tests: `tests/unit/test_sqlite_evaluation_history.py`, `tests/unit/test_weakness_disclosure.py`, `tests/unit/test_context_assembler.py` (weakness disclosure section), `tests/integration/test_m03_weakness_awareness.py` (end-to-end weakness injection) — 32 new tests.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 108 files, 336 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1914 passed, 3 skipped, 10 deselected, 1 warning in 164.12s` (0:02:44). Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1914 passed, 3 skipped, 10 deselected, 1 warning in 164.12s`. The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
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

None. No property-test counterexample or seed was produced by the CP3 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- Personality records (CP4), feedback learning (CP5), evaluation scenarios (CP6), correctness properties (CP7), and acceptance demonstrations (CP8) belong to later checkpoints and were not claimed here.
- The Companion Character reaction to capability changes (parent design's `ghost` node) belongs to m05+ and is deliberately absent; M03 announces through the existing Chat terminal only.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M03 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M03 milestone is not complete; CP3 establishes weakness awareness from evaluation only.
- Build version label (`"m03"`) and commit (`"000000"`) recorded at CP1 are placeholders; real build metadata is a future enhancement.
- Weakness disclosure reads from the latest stored evaluation run only; windowed queries over multiple runs are available through `runs_since()` but not yet wired into context injection.

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, evaluation-history read path, weak-group computation (groups below baseline), weakness disclosure injected into the Reasoning Loop context, and shape-only weakness data that never contains conversation text or secrets. It does not demonstrate M03 feature behavior beyond weakness awareness or milestone acceptance.
