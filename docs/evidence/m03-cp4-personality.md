# M03 CP4 — Mellow Personality Records

- **Date:** 2026-12-27
- **Commit:** created after this evidence record with `checkpoint(m03): add separated personality records`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 5.5 → Requirements 4.1, 4.2, 4.3, 4.4 (parent 23 / F27)

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here. All fixtures and datasets are fictional generated data.

## What was built

- `src/mellow/memory/service.py` — Extended `extract_exchange` with personality capture. After regular extraction completes, the assistant turn is scanned for stable self-statements (patterns like "I like", "I prefer", "I always", "I never", "I am", "I'm"). Each matching statement becomes a Mellow-subject Memory Record (subject key `mellow`, record kind `self_opinion` or `self_habit`) through the existing `MemoryService.append_record` path. Private Mode suppresses capture entirely. The Sensitivity Gate runs on statement content before persistence.
- `tests/unit/test_m03_personality.py` — 6 tests covering personality capture, Private Mode suppression, subject separation (Owner profile excludes Mellow records, self-context excludes Owner records), forgetting Mellow records removes them from self-context, and supersession/correction of Mellow records preserves history.

## Subject separation

Separation is enforced by the `MemoryRecord.subject_key` field:
- Owner Profile projection reads only `owner`-subject records (existing M02 behavior, unchanged)
- Mellow self-context retrieval filters to `mellow`-subject records
- Owner trait correction (`/memory forget`, supersession) applies to `mellow`-subject records identically — no new control path added

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 108 files, 336 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1920 passed, 3 skipped, 10 deselected, 1 warning in 164.12s`. Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1920 passed, 3 skipped, 10 deselected, 1 warning`. The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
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

None. No property-test counterexample or seed was produced by the CP4 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- Feedback learning (CP5), evaluation scenarios (CP6), correctness properties (CP7), and acceptance demonstrations (CP8) belong to later checkpoints and were not claimed here.
- The Companion Character reaction to capability changes (parent design's `ghost` node) belongs to m05+ and is deliberately absent; M03 announces through the existing Chat terminal only.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M03 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M03 milestone is not complete; CP4 establishes personality records only.
- Build version label (`"m03"`) and commit (`"000000"`) recorded at CP1 are placeholders; real build metadata is a future enhancement.
- Personality capture uses deterministic substring matching on fictional data; a production extractor would use a Local Model classifier (deferred to the extractor port contract).

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, personality capture that stores stable self-statements as Mellow-subject Memory Records, subject separation between Mellow and Owner records, and Owner trait correction through existing memory controls. It does not demonstrate M03 feature behavior beyond personality records or milestone acceptance.
