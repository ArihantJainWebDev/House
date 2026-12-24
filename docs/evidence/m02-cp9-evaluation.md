# M02 CP9 - Evaluation scenarios and report card integration

- **Date:** 2026-12-24
- **Commit:** created with `checkpoint(m02): integrate memory evaluation scenarios`
- **Branch:** `main`
- **Machine:** Windows (`win32`), CPython 3.14.7
- **Requirements covered:** child 10.1-10.4 -> Requirements 1.6, 3.3, 3.4, 4.2, 4.3, 4.4, 5.3, 8.1, 8.3

All verification below was local and offline, using fictional generated data and fresh temporary SQLite stores. No `.env` file, Owner store, earlier-Mellow data, hosted provider, or network was read or changed. The M02 harness runner creates its own temporary stores per scenario and never receives an Owner store path.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m pytest tests/integration/test_memory_evaluation.py -q --tb=short` | local | `5 passed in 54.75s` |
| `python -m pytest tests/unit/test_eval_report.py tests/unit/test_eval_gate_logic.py tests/unit/test_eval_models.py -q --tb=short` | local | `27 passed in 0.31s` |
| `python -m pytest tests/architecture -q --tb=short` | local | `14 passed in 6.09s` |
| `python tools/benchmark_retrieval_scale.py --output docs/evidence/m02/retrieval-scale-benchmark.json --size 1000 --size 100000 --size 1000000 --samples 1 --queries 3 --warmups 1 --batch-size 5000 --seed 20261202` | local | completed all three scales |

## M02 evaluation scenarios

`evals/scenarios/registry.py` registers six new fictional groups (18 scenarios), all with matching baseline rows in `evals/scenarios/baselines.json` and benchmark/decision references:

| Group | Scenarios |
| --- | --- |
| `memory_recall` | restart recall, correction/version history, inspection, forgetting, profile citations, pause/resume, retrieval filtering |
| `memory_privacy` | Private Mode non-persistence, secret locality |
| `memory_context` | deterministic token budgeting |
| `memory_provider` | quota fallback, offline Local Model routing |
| `memory_backup` | encrypted backup/restore, extra-destination verification |
| `memory_scale` | latency at 1k/100k/1M and relevance-at-k from committed fictional benchmark evidence |

`evals/scenarios/m02_runner.py` executes each plan against a fresh temporary directory using the real memory, retrieval, profile, sensitivity, quota, provider, backup, and encrypted-store components. Fixture descriptors avoid sensitive substrings and contain only fictional plans and safe labels. `src/mellow/verify.py` routes the M02 groups to this runner and keeps the M01 scripted runner for the original groups.

## Report card extensions

`GroupResult` now supports optional safe `annotations` and `references` (defaulting to empty so all existing M01 report text and JSON assertions remain unchanged). `run_to_json` persists them only when present, and `render_report` prints safe check lines and a `BENCHMARK REFERENCES` section when present. Values are bounded identifiers, booleans, or finite measurements; no memory content is ever placed in a result model.

Real report card output (abridged to M02 groups and overall):

```text
EVAL RUN #offline-run build m01-offline 2026-01-01T00:00:00Z
GROUP  PASS/TOTAL  SCORE  DELTA  LATENCY P50/P95 MS  TOKENS AVG/TOTAL  VERDICT
memory_backup  2/2       1.000  NOT_AVAILABLE  13139.33/17123.20             -/-          PASS
  memory_backup checks: migration_backup_verdict=pass
memory_context  1/1       1.000  NOT_AVAILABLE  2.07/2.07             -/-          PASS
  memory_context checks: budget_verdict=pass
memory_privacy  2/2       1.000  NOT_AVAILABLE  26.93/35.14             -/-          PASS
  memory_privacy checks: privacy_verdict=pass
memory_provider  2/2       1.000  NOT_AVAILABLE  17.44/30.55             -/-          PASS
  memory_provider checks: provider_offline_verdict=pass
memory_recall  7/7       1.000  NOT_AVAILABLE  19.83/23.70             -/-          PASS
  memory_recall checks: recall_verdict=pass
memory_scale  4/4       1.000  NOT_AVAILABLE  1295.91/25071.94             -/-          PASS
  memory_scale checks: latency_p95_100k_ms=2574.567 latency_p95_1k_ms=17.246 latency_p95_1m_ms=29042.059 relevance_at_k=0.800 scale_verdict=pass
OVERALL score 1.000 verdict PASS
BENCHMARK REFERENCES
memory_backup: docs/decisions/0012-o1-encryption-mechanism.md
memory_backup: docs/evidence/m02/o1-encryption-benchmark.json
memory_context: docs/evidence/m02-cp4-retrieval-scale.md
memory_privacy: docs/evidence/m02-cp5-sensitivity.md
memory_provider: docs/evidence/m02-cp6-offline-routing.md
memory_recall: docs/evidence/m02-cp4-retrieval-scale.md
memory_scale: docs/decisions/0012-o1-encryption-mechanism.md
memory_scale: docs/decisions/0013-o2-vector-index-selection.md
memory_scale: docs/decisions/0014-o3-embedder-selection.md
memory_scale: docs/evidence/m02/o1-encryption-benchmark.json
memory_scale: docs/evidence/m02/o2-o3-vector-embedding-benchmark.json
memory_scale: docs/evidence/m02/retrieval-scale-benchmark.json
```

The `-/-` token placeholder renders as an em dash in the terminal and was normalized here to avoid console encoding ambiguity.

## Scale benchmark artifact

`docs/evidence/m02/retrieval-scale-benchmark.json` records fictional offline runs with `network_used: false`, `dotenv_read: false`, `personal_data_used: false`:

| Scale | Status | Relevance@k | Query p50 ms | Query p95 ms | Token budget |
| --- | --- | --- | --- | --- | --- |
| 1,000 | completed | 0.800 | 15.637 | 17.246 | within budget |
| 100,000 | completed | 1.000 | 2217.895 | 2574.567 | within budget |
| 1,000,000 | completed | 1.000 | 27348.294 | 29042.059 | within budget |

The evaluation bound for recorded p95 latency is 60,000 ms; the 1M local normalized full-text measurement is within that bound. Vector candidates and embedders remain qualified with the gap recorded in decisions 0013 and 0014.

## Integration test coverage

`tests/integration/test_memory_evaluation.py` verifies:

- all six M02 groups are registered, baseline-validated, and carry existing benchmark references;
- the full offline evaluation passes with M02 groups, annotations, scale metrics, and references rendered;
- forced M02 regressions (broken privacy locality, lowered recall group score, unknown plan) fail the gate with identified groups/tests and bounded `internal_error` diagnostics without tracebacks or plaintext;
- persisted report cards omit fictional plaintext memory markers, credentials, owner identifiers, private turns, and memory summaries;
- committed benchmark artifacts declare offline fictional measurements and complete all three required scales.

## Known limitations

- The harness runs the memory scenarios synchronously via a dedicated runner; it does not mutate or share the M01 scripted runner factory.
- Latency values are taken from the committed local benchmark artifact rather than re-running the 1M scale during every evaluation invocation.
- The scale bound is an acceptance guard for recorded evidence, not a production SLO.

This checkpoint does **not** mark M02 accepted; Owner review remains pending.
