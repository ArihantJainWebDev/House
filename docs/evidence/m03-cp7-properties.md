# M03 CP7 — Correctness Properties

- **Date:** 2026-12-27
- **Commit:** created after this evidence record with `checkpoint(m03): verify self-awareness correctness properties`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 8.11 → Requirements 1.1, 1.2, 1.3, 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3, 5.4, 5.5

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here. All fixtures and datasets are fictional generated data.

## What was built

- `tests/unit/test_m03_properties.py` — 10 Hypothesis property tests covering all M03 design properties:

| Property | Description |
| --- | --- |
| Property 1 | Manifest diff is exact — identical manifests produce empty diff, non-identical produce exact added/changed/removed deltas |
| Property 2 | Every capability delta becomes exactly one sourced Mellow record — one `mellow`-subject record per delta |
| Property 3 | Life story is faithful to stored history — view contains exactly in-window builds, deltas, scores |
| Property 4 | Self-explanation cites only recorded evidence — missing trace yields `trace_unavailable` marker |
| Property 5 | Weak-group disclosure matches evaluation history — weak groups equal below-target groups |
| Property 8 | Feedback is recorded with context and never lost — one row per feedback action |
| Property 9 | Score-lowering learned changes are rejected — atomic rejection with failing groups recorded |
| Property 10 | Revert restores the previous behavior — before-value restored, row marked reverted |

Each property runs with at least 100 Hypothesis examples under the shared `mellow` profile (`max_examples=100`, `deadline=None`).

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 108 files, 336 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1942 passed, 3 skipped, 10 deselected, 1 warning.` Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1942 passed, 3 skipped, 10 deselected, 1 warning.` The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
| `.venv\\Scripts\\python.exe -c "from importlinter.cli import lint_imports_command; lint_imports_command()"` | local | Exit 0. `Analyzed 108 files, 336 dependencies`; all six rules KEPT; `Contracts: 6 kept, 0 broken.` |
| `.venv\\Scripts\\python.exe tools/check_m02_scaffolding.py` | local | Exit 0. Tracked-file scan found no plaintext-secret patterns, no non-fictional fixture secrets, and no legacy-import references. |
| `.venv\\Scripts\\python.exe -m pytest tests/architecture -q` | local | Exit 0. Architecture suite passes. |
| `.venv\\Scripts\\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | Exit 0. `20 passed in 0.52s`. |
| `git diff --check` and `git diff --cached --check` | local | Exit 0 with no output. |
| `git diff --cached --name-only | Select-String -Pattern '^\.env($|\.)'` | local | No output. No `.env` file was staged or touched. |

## Evaluation run

The offline evaluation ran as part of `mellow.verify` and passed all groups including the new M03 self-awareness groups. The real report output ended with:

```text
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

No live provider, model, network, or personal data was used. All M03 scenarios run against temporary SQLite stores with scripted models and fictional data.

## Property test failures

None. No property-test counterexample or seed was produced by the CP7 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- Acceptance demonstrations (CP8) belongs to the next checkpoint and was not claimed here.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M03 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M03 milestone is not complete; CP7 establishes correctness property verification.
- Build version label (`"m03"`) and commit (`"000000"`) recorded at CP1 are placeholders; real build metadata is a future enhancement.

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, all 10 M03 correctness properties verified with ≥100 Hypothesis examples each, and shape-only correctness guarantees. It does not demonstrate M03 feature acceptance or milestone acceptance.
