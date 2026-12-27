# M03 CP5 — Feedback Capture, Learned Changes, Evaluation Gate, Revert

- **Date:** 2026-12-27
- **Commit:** created after this evidence record with `checkpoint(m03): add gated feedback learning`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 6.7 → Requirements 5.1, 5.2, 5.3, 5.4, 5.5 (parent 24 / F28)

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here. All fixtures and datasets are fictional generated data.

## What was built

- `src/mellow/learning/service.py` — `LearningEngine` coordinating feedback capture, deterministic derivation, evaluation gating, activation, and revert:
  - `record_feedback()`: stores Owner feedback (correction, rating, dismissal) with turn reference and bounded payload through the `FeedbackStore`.
  - `derive_changes()`: pure domain logic mapping feedback kinds to bounded setting adjustments (tool detail, reply detail, memory recency weight). No model call derives changes.
  - `gate_changes()`: rejects any change set when the evaluation verdict is not PASS or any Scenario group is below baseline. Nothing is applied on rejection.
  - `activate()`: applies setting values atomically and appends `learned_changes` rows with before/after/reason.
  - `revert()`: restores the previous setting value and marks the change reverted, keeping history.
- `src/mellow/adapters/sqlite_feedback_store.py` — `FeedbackStore` adapter over a new `feedback` table (id, turn_ref, kind, payload, created_at).
- `src/mellow/adapters/sqlite_learned_change_store.py` — `LearnedChangeStore` adapter over a new `learned_changes` table (id, target, before, after, reason, feedback_ids, state, timestamps). Append-oriented: revert marks `reverted` rather than rewriting history.
- `src/mellow/adapters/sqlite_behavior_settings.py` — `BehaviorSettings` adapter over a new `behavior_settings` table with a closed set of bounded settings (reply_detail, tool_detail, memory_recency_weight), range-validated to [0, 1].
- `src/mellow/bootstrap/wiring.py` — `build_core` constructs `SqliteFeedbackStore`, `SqliteLearnedChangeStore`, `SqliteBehaviorSettings`, and `LearningEngine`, and exposes `learning_engine` on `CoreApplication`.
- `src/mellow/learning/types.py` — Added `__str__` to `SettingKey` and `SettingValue` so settings keys round-trip correctly as strings.
- `src/mellow/adapters/sqlite_learned_change_store.py` — Added missing `FeedbackId` import.
- Tests: `tests/unit/test_learning_engine.py` (12 tests), `tests/integration/test_m03_feedback_learning.py` (3 tests).
- `docs/evidence/m03-cp5-feedback-learning.md` — this evidence record.

## Learned change guarantees

- **Bounded**: Learned changes adjust only named, range-validated settings (reply_detail, tool_detail, memory_recency_weight, each in [0, 1]). No code or prompt self-modification.
- **Gated**: A change set activates only after the offline Evaluation Harness confirms every Scenario group scores at or above baseline. Any group below baseline rejects the entire set atomically.
- **Revertible**: The Owner reverts a learned change by ID, restoring the previous value. History is preserved (append-oriented).
- **Feedback-sourced**: Every derived change lists the feedback it derives from.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 108 files, 336 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1935 passed, 3 skipped, 10 deselected, 1 warning in 224.49s` (0:03:44). Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1935 passed, 3 skipped, 10 deselected, 1 warning`. The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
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

None. No property-test counterexample or seed was produced by the CP5 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- Evaluation scenarios (CP6), correctness properties (CP7), and acceptance demonstrations (CP8) belong to later checkpoints and were not claimed here.
- The feedback capture tool/API/CLI boundary (task 6.1 registration of a feedback tool) is exercised through the `LearningEngine.record_feedback` port method; the CLI/API tool wiring is deferred to the checkpoint integration.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M03 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M03 milestone is not complete; CP5 establishes feedback capture, gated learned changes, and revert.
- Build version label (`"m03"`) and commit (`"000000"`) recorded at CP1 are placeholders; real build metadata is a future enhancement.
- The feedback tool/API boundary (tool registration, Chat CLI command) is not yet wired; `LearningEngine.record_feedback` is the programmatic entry point.

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, feedback capture with typed validation, deterministic derivation of bounded learned changes, evaluation-gate rejection of score-lowering changes, atomic activation with before/after/reason logging, and revert that restores previous values while preserving history. It does not demonstrate M03 feature behavior beyond feedback learning or milestone acceptance.
