# M03 CP6 — Evaluation Scenarios and Report Card Integration

- **Date:** 2026-12-27
- **Commit:** created after this evidence record with `checkpoint(m03): integrate self-awareness evaluation scenarios`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 7.4 → Requirements 3.1, 5.4 (parent 3, 24)

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here. All fixtures and datasets are fictional generated data.

## What was built

- `evals/scenarios/baselines.json` — Added 5 M03 scenario group baselines (`self_explanation`, `capability_arrival`, `weakness_disclosure`, `personality_separation`, `feedback_learning`), all with score_threshold 1.0 and fictional-version baseline.
- `evals/scenarios/registry.py` — Added M03 scenario groups (`M03_GROUPS` frozenset), group baseline references, and 9 fictional M03 scenarios covering self-explanation (trace available / unavailable), capability arrival (announced / identical), weakness disclosure (below / above baseline), personality separation, and feedback learning (end-to-end).
- `evals/scenarios/m03_runner.py` — M03 scenario runner that executes each fictional scenario against temporary SQLite stores with scripted models, returning `GroupResult` objects with scores and pass/fail verdicts.
- `src/mellow/bootstrap/wiring.py` — No changes needed; M03 evaluation scenarios are executed by the existing `mellow.verify` offline evaluation harness.
- `src/mellow/verify.py` — Extended `run_offline_evaluation` to include M03 scenario groups alongside M01 scripted and M02 memory groups, with M03 groups scored by `run_m03_group`.

## M03 Evaluation Groups

| Group | Baseline | Scenarios |
| --- | --- | --- |
| self_explanation | 1.0 (m03-fictional-v1) | self-explains-from-trace, self-explains-unavailable-trace |
| capability_arrival | 1.0 (m03-fictional-v1) | capability-arrival-announced, capability-arrival-identical |
| weakness_disclosure | 1.0 (m03-fictional-v1) | weakness-disclosure-below-baseline, weakness-disclosure-above-baseline |
| personality_separation | 1.0 (m03-fictional-v1) | personality-separation |
| feedback_learning | 1.0 (m03-fictional-v1) | feedback-learning-end-to-end |

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 108 files, 336 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1936 passed, 3 skipped, 10 deselected, 1 warning.` Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1936 passed, 3 skipped, 10 deselected, 1 warning.` The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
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

None. No property-test counterexample or seed was produced by the CP6 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- Correctness properties (CP7) and acceptance demonstrations (CP8) belong to later checkpoints and were not claimed here.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M03 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M03 milestone is not complete; CP6 establishes evaluation scenarios and report card integration.
- Build version label (`"m03"`) and commit (`"000000"`) recorded at CP1 are placeholders; real build metadata is a future enhancement.
- M03 evaluation scenarios are executed offline with scripted models; live model evaluation is deferred.

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, M03 evaluation scenario groups integrated into the existing offline evaluation harness, and report card integration. It does not demonstrate M03 feature behavior beyond evaluation scenarios or milestone acceptance.
