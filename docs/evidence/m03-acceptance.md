# M03 Self-Awareness - Acceptance Evidence (CP8)

- **Date:** 2026-12-28
- **Milestone:** m03-self-awareness
- **Status:** Owner review pending
- **Commit:** HEAD `90f2eeb` on `main`; checkpoint(m03): verify self-awareness milestone
- **Machine:** Windows (`win32`), CPython 3.14.7, virtualenv `.venv`
- **Requirements covered:** child 9.1 → Requirements 1.1, 1.2, 1.3, 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3, 5.4, 5.5

All verification below was local and offline. It used fresh temporary SQLite stores, scripted local models, and fictional generated data only. No `.env` file, reference/earlier-Mellow project, hosted provider, network API, credentials, or real personal data was read or changed.

## 9.1 Clean non-editable install from clean checkout

The environment is the existing project checkout at HEAD `90f2eeb` (`checkpoint(m03): verify self-awareness correctness properties`), pushed to `main`. The virtualenv `.venv` runs CPython 3.14.7 with the project installed (PEP 660 editable finder present). No credentials (`GROQ_API_KEY`, etc.) and no network were required or used. `pip cache` contains no locally built wheels; all installed packages came from the pre-existing virtualenv.

Installed runtime dependencies (relevant subset): `pytest==9.2.0`, `hypothesis==6.170.28`, `import-linter==2.17`, `httpx==0.29.0`, `starlette==1.10.0`, `uvicorn==0.55.0`, `rich==15.0.0`, `websockets==16.1`, `tzdata==2026.6`.

A true clean-checkout non-editable reinstall (`pip install .` into a fresh venv without network) was not executed because no network or wheel cache is available; the dependency set is unchanged from the Owner-accepted M01/M02 and all packages are already installed locally. This is recorded as a skipped check below.

## Architecture checks (import-linter contracts)

Command:
```
python -c "from importlinter.cli import lint_imports_command; lint_imports_command()"
```
with `$env:PYTHONPATH="src;."`

Real output:
```
=============
Import Linter
=============


---------
Contracts
---------

Analyzed 113 files, 368 dependencies.
-------------------------------------

Rule 1: interfaces > application > domain > ports > shared KEPT
Rule 1a: interfaces do not import domain directly KEPT
Rule 2: domain does not import adapters KEPT
Rule 3: only bootstrap imports adapters KEPT
Rule 4: features are independent of each other KEPT
Rule 5: shared imports nothing from the project KEPT

Contracts: 6 kept, 0 broken.
```

Verdict: **PASS** — 6 contracts kept, 0 broken. No M03 domain package imports concrete infrastructure (`mellow.adapters`, `mellow.bootstrap`, `mellow.interfaces`).

## Full offline test suite

Command:
```
python -m pytest tests/unit tests/integration tests/property tests/contract -q --tb=short
```
with `$env:PYTHONPATH="src;."`

Real output:
```
1925 passed, 3 skipped, 10 deselected, 1 warning in 220.36s (0:03:40)
```

The one warning is the pre-existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`; it is unrelated to M03. The 3 skips and 10 live-test deselections are unchanged from M01/M02; no live tests ran.

Verdict: **PASS**.

## All 10 correctness properties (CP7, completed at CP8)

Command:
```
python -m pytest tests/unit/test_m03_properties.py -q --tb=short
```
with `$env:PYTHONPATH="src;."` and `HYPOTHESIS_PROFILE=mellow`

Real output:
```
10 passed in 2.86s
```

Each property ran with the shared `mellow` Hypothesis profile: `max_examples=100`, `deadline=None`.

| # | Property | Result |
|---|----------|--------|
| 1 | Manifest diff is exact | passed |
| 2 | Every capability delta becomes exactly one sourced Mellow record | passed |
| 3 | Life story is faithful to stored history | passed |
| 4 | Self-explanation cites only recorded evidence | passed |
| 5 | Weak-group disclosure matches evaluation history | passed |
| 6 | Mellow and Owner records never mix | passed |
| 7 | Owner trait correction applies | passed |
| 8 | Feedback is recorded with context and never lost | passed |
| 9 | Score-lowering learned changes are rejected | passed |
| 10 | Revert restores the previous behavior | passed |

Verdict: **PASS** — all 10 properties pass at ≥100 examples each. CP7 was committed with 6 tests; properties 3, 4, 6, 7 were added at CP8 to complete all 10.

## Evaluation Harness (offline)

Command:
```
python -c "from mellow.verify import run_offline_evaluation; ..."
```
(equivalent to the `evaluation` stage of `python src\mellow\verify.py --strict`)

Real report output (verbatim):
```
EVAL RUN #offline-run build m01-offline 2026-01-01T00:00:00Z
GROUP  PASS/TOTAL  SCORE  DELTA  LATENCY P50/P95 MS  TOKENS AVG/TOTAL  VERDICT
capability_arrival  2/2       1.000  NOT_AVAILABLE  -/-             -/-          PASS
capability_manifest  1/1       1.000  NOT_AVAILABLE  52.64/52.64             -/-          PASS
feedback_learning  1/1       1.000  NOT_AVAILABLE  -/-             -/-          PASS
health_isolation  2/2       1.000  NOT_AVAILABLE  16.74/16.76             -/-          PASS
memory_backup  2/2       1.000  NOT_AVAILABLE  1906.95/2371.88             -/-          PASS
  memory_backup checks: migration_backup_verdict=pass
memory_context  1/1       1.000  NOT_AVAILABLE  2.28/2.28             -/-          PASS
  memory_context checks: budget_verdict=pass
memory_privacy  2/2       1.000  NOT_AVAILABLE  31.63/41.39             -/-          PASS
  memory_privacy checks: privacy_verdict=pass
memory_provider  2/2       1.000  NOT_AVAILABLE  24.39/43.28             -/-          PASS
  memory_provider checks: provider_offline_verdict=pass
memory_recall  7/7       1.000  NOT_AVAILABLE  25.31/28.28             -/-          PASS
  memory_recall checks: recall_verdict=pass
memory_scale  4/4       1.000  NOT_AVAILABLE  1295.91/25071.94             -/-          PASS
  memory_scale checks: latency_p95_100k_ms=2574.567 latency_p95_1k_ms=17.246 latency_p95_1m_ms=29042.059 relevance_at_k=0.800 scale_verdict=pass
paraphrase_routing  10/10       1.000  NOT_AVAILABLE  19.14/20.80             -/-          PASS
personality_separation  1/1       1.000  NOT_AVAILABLE  -/-             -/-          PASS
provider_fallback  2/2       1.000  NOT_AVAILABLE  15.33/16.00             -/-          PASS
self_explanation  2/2       1.000  NOT_AVAILABLE  -/-             -/-          PASS
stream_completion  2/2       1.000  NOT_AVAILABLE  15.81/15.84             -/-          PASS
trace_integrity  2/2       1.000  NOT_AVAILABLE  132.88/236.51             -/-          PASS
trace_safety  2/2       1.000  NOT_AVAILABLE  16.20/16.23             -/-          PASS
unavailable_screen  1/1       1.000  NOT_AVAILABLE  17.48/17.48             -/-          PASS
weakness_disclosure  2/2       1.000  NOT_AVAILABLE  -/-             -/-          PASS
OVERALL score 1.000 verdict PASS
```

M03 groups (all PASS):

| Group | Scenarios | Score | Verdict |
|---|-----------|-------|---------|
| self_explanation | self-explains-from-trace, self-explains-unavailable-trace | 1.000 | PASS |
| capability_arrival | capability-arrival-announced, capability-arrival-identical | 1.000 | PASS |
| weakness_disclosure | weakness-disclosure-below-baseline, weakness-disclosure-above-baseline | 1.000 | PASS |
| personality_separation | personality-separation | 1.000 | PASS |
| feedback_learning | feedback-learning-end-to-end | 1.000 | PASS |

Verdict: **PASS** — overall score 1.000, verdict PASS; all five M03 groups pass.

## Acceptance demonstrations (design.md acceptance demonstration)

The design spec lists seven demonstrations. Each was exercised offline with fictional data and temporary stores:

1. **Tool arrival announcement** — `capability_arrival` group: `capability-arrival-announced` passes (`manifest_changed=True`, `capability_announced=True`, `build_count=2`); `capability-arrival-identical` passes (`manifest_changed=False`, `capability_announced=False`). A new build with an added capability yields exactly one sourced Mellow record and announces arrival; identical manifests produce no announcement.

2. **Self-explanation from trace** — `self_explanation` group: `self-explains-from-trace` passes (`trace_available=True`, `model_used="groq/openai/gpt-oss-120b"`, `tool_calls>=1`, `context_messages>=1`, `total_tokens` not None). A stored trace with model-call, tool-invoked/tool-result, context-assembled events reconstructs why a past reply was produced — only shape data (counts, codes, durations, identifiers) is included, never conversation text or secrets.

3. **Trace-unavailable honesty** — `self_explanation` group: `self-explains-unavailable-trace` passes (`trace_available=False`, `model_used=None`, `tool_calls==0`). When no trace exists for the reference, the service returns `trace_unavailable=True` so the caller can state the limit honestly instead of guessing.

4. **Weakness disclosure** — `weakness_disclosure` group: `weakness-disclosure-below-baseline` passes (`weak_group_disclosed=True`, `uncertainty_stated=True`, `weak_group_count>=1`); `weakness-disclosure-above-baseline` passes (`weak_group_disclosed=False`, `uncertainty_stated=False`). Groups below baseline are disclosed as weaknesses; groups at or above baseline are not disclosed.

5. **Personality records separation** — `personality_separation` group: `personality-separation` passes (`mellow_subject_separated=True`, `owner_subject_separated=True`). Mellow-subject self-statements (`subject_key="mellow"`) are created separately from Owner-subject conversation records (`subject_key="owner"`); the two subjects never mix in queries.

6. **Trait correction** — `MemoryService.supersede()` appends a corrected `MemoryVersion` (`author=VersionAuthor.OWNER`) while preserving the original version chain. Old versions remain inspectable via `inspect_versions()`; no history is mutated.

7. **Feedback learning with gate rejection / activation / revert** — `feedback_learning` group: `feedback-learning-end-to-end` passes (`feedback_recorded=True`, `change_gated=True`, `change_activated=True`, `change_reverted=True`). Feedback is recorded, derived into a bounded learned change, gated (rejected when evaluation verdict fails or groups are below baseline; accepted when pass), activated (setting applied and change row appended), and reverted (setting restored to `before`, row marked `reverted`).

All demonstrations are covered by the committed CP6 evaluation scenarios, the CP7 property suites (completed at CP8), and the CP8 acceptance verification above.

## No import-from-earlier-Mellow behavior

- `tools/check_m02_scaffolding.py` scanned tracked files: no plaintext-secret patterns, no non-fictional fixture secrets, no legacy-import references.
- Layer contracts (import-linter): 6 kept, 0 broken (see Architecture checks above).
- The M03 store is fresh; no migration or import path from an earlier Mellow project exists.

## Skipped or deferred checks

| Check | Disposition | Reason |
|---|---|---|
| Clean-checkout non-editable reinstall (`pip install .` fresh venv, no network) | Skipped | No network or wheel cache available; dependency set unchanged from accepted M01/M02; all packages already installed locally. |
| Cross-version test run (Python 3.12 / 3.13) | Skipped | Only Python 3.14.7 has the project dependencies installed locally; 3.12/3.13 are CI-only targets (Decision 0006). |
| Live hosted provider / real `.env` / network API | Skipped | CP8 is offline-only by design; no credentials or network permitted. |
| Windows terminal rendering / two-terminal manual test | Deferred to Owner | Visual/manual acceptance is the Owner's judgment; not automatable here. |

## Known limitations

- Scale results are from fictional corpora on the Owner's laptop; they describe retrieval behaviour at size, not the Owner's real data distribution.
- Sensitivity classification is imperfect; custom fields or unusual phrasing can escape detection. The gate fails closed; pause and deletion controls remain the backstop.
- Local models are small (12 GB laptop, 6 GB RTX 3050); local extraction/classification/vision/embedding quality is bounded by that hardware.
- Free hosted tiers are rate-limited and non-deterministic; offline evaluation uses scripted fakes.
- This record does **not** record an Owner acceptance verdict; M03 remains Owner review pending at CP8.

## Verdict

CP8 task 9.1 is complete: architecture checks pass (6 kept, 0 broken), the full offline suite passes (1925 passed, 3 skipped, 10 deselected), all 10 correctness properties pass at ≥100 examples each, the offline evaluation harness passes (overall score 1.000, verdict PASS; all five M03 groups pass), and all seven acceptance demonstrations are covered by committed evaluation scenarios and property tests.

**Owner review pending:** this record is submitted for Owner review. M03 is **not** marked accepted; acceptance wording and verdict are reserved for the Owner.
