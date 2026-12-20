# M02 CP4 — Retrieval at scale

- **Date:** 2026-12-20
- **Commit:** created with `checkpoint(m02): qualify retrieval at scale`
- **Branch:** `main`
- **Machine:** Windows (`win32`), CPython 3.14.7
- **Requirements covered:** child 5.7 → Requirements 4.1, 4.2, 4.3, 4.4, 4.5

All verification below was local and offline. The tests and benchmarks used fresh temporary SQLite stores and fictional generated records only. No `.env` file, reference project, earlier-Mellow data, hosted provider, or live API was read or changed. This checkpoint does **not** mark M02 accepted.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m pytest tests/unit/retrieval/ tests/integration/retrieval/ tests/unit/test_retrieval_scale_benchmark.py tests/unit/test_vector_candidate_benchmark.py -v --tb=short` | local | `31 passed in 1.04s` |

Real output:

```text
tests/unit/retrieval/test_candidate_adapters.py::test_full_text_normalization_is_case_and_punctuation_stable PASSED
tests/unit/retrieval/test_candidate_adapters.py::test_local_indexer_calls_embedder_with_document_purpose PASSED
tests/unit/retrieval/test_candidate_adapters.py::test_vector_index_upsert_update_and_delete PASSED
tests/unit/retrieval/test_candidate_adapters.py::test_sqlite_vector_persistence_update_and_delete PASSED
tests/unit/retrieval/test_candidate_adapters.py::test_sqlite_full_text_persistence_and_forgotten_filter PASSED
tests/unit/retrieval/test_candidate_adapters.py::test_superseded_upsert_and_forgotten_delete_hooks_update_both_indexes PASSED
tests/unit/retrieval/test_candidate_adapters.py::test_candidate_metadata_is_deterministic_and_content_free PASSED
tests/unit/retrieval/test_candidate_adapters.py::test_embedding_failure_is_a_safe_typed_index_failure PASSED
tests/unit/retrieval/test_service.py::test_hybrid_merge_combines_full_text_and_vector_candidates PASSED
tests/unit/retrieval/test_service.py::test_ranking_uses_recency_then_source_confidence_then_version_state PASSED
tests/unit/retrieval/test_service.py::test_forgotten_candidates_are_removed_even_for_direct_questions PASSED
tests/unit/retrieval/test_service.py::test_paused_topics_are_filtered_proactively PASSED
tests/unit/retrieval/test_service.py::test_direct_topic_retrieval_overrides_pause_without_bypassing_other_filters PASSED
tests/unit/retrieval/test_service.py::test_superseded_candidate_is_replaced_by_current_canonical_version PASSED
tests/unit/retrieval/test_service.py::test_safe_hit_metadata_does_not_include_indexed_text PASSED
tests/integration/retrieval/test_retrieval_persistence.py::test_sqlite_retrieval_result_survives_close_and_reopen PASSED
tests/integration/retrieval/test_retrieval_persistence.py::test_context_budget_matches_reference_priority_and_stays_within_budget PASSED
tests/unit/test_retrieval_scale_benchmark.py::test_scale_report_schema_is_bounded_and_records_completed_scale PASSED
tests/unit/test_retrieval_scale_benchmark.py::test_scale_run_resumes_completed_scale_without_duplicate_report_rows PASSED
tests/unit/test_retrieval_scale_benchmark.py::test_scale_harness_uses_no_network_and_emits_no_personal_data PASSED
tests/unit/test_retrieval_scale_benchmark.py::test_report_validator_rejects_network_or_personal_data_declarations PASSED
tests/unit/test_retrieval_scale_benchmark.py::test_configuration_keeps_required_scales_explicit PASSED
tests/unit/test_vector_candidate_benchmark.py::test_vector_benchmark_reports_every_candidate_and_required_scale PASSED
tests/unit/test_vector_candidate_benchmark.py::test_vector_benchmark_does_not_use_network_or_write_generated_content PASSED
tests/unit/test_vector_candidate_benchmark.py::test_vector_benchmark_validator_rejects_missing_scale_or_online_declaration PASSED
tests/unit/test_vector_candidate_benchmark.py::test_benchmark_configuration_keeps_scale_and_runtime_bounds_explicit PASSED
tests/unit/test_vector_candidate_benchmark.py::test_production_decisions_rejects_missing_repeatability_config PASSED
tests/unit/test_vector_candidate_benchmark.py::test_production_decisions_rejects_incomplete_scales PASSED
tests/unit/test_vector_candidate_benchmark.py::test_production_decisions_rejects_blocked_status_with_selected_candidate PASSED
tests/unit/test_vector_candidate_benchmark.py::test_production_decisions_requires_dimensions_and_footprint_for_O3 PASSED
tests/unit/test_vector_candidate_benchmark.py::test_production_decisions_qualified_requires_selected_candidate PASSED

31 passed in 1.04s
```

## Test coverage summary

### Unit tests (tests/unit/retrieval/)

- **test_candidate_adapters.py**: Full-text normalization, vector index upsert/update/delete, SQLite persistence, forgotten/superseded record handling, deterministic metadata, embedding failure handling.
- **test_service.py**: Hybrid merge ranking, recency/source confidence/version state ordering, forgotten record exclusion, paused topic filtering, direct-topic override, safe hit metadata.

### Integration tests (tests/integration/retrieval/)

- **test_retrieval_persistence.py**: SQLite retrieval result survives close/reopen, context budget enforcement matches reference priority.

### Benchmark tests

- **test_retrieval_scale_benchmark.py**: Scale report schema validation, resume behavior, no-network/personal-data constraints, configuration validation.
- **test_vector_candidate_benchmark.py**: Vector benchmark schema, offline constraints, production decision validation (O2/O3).

## Benchmark results (1k/100k/1M)

The O2/O3 benchmark was run with the following command:

```text
.venv\Scripts\python.exe tools\benchmark_vector_candidates.py --output docs\evidence\m02\o2-o3-vector-embedding-benchmark.json --samples 3 --warmups 1 --queries 3 --batch-size 2000 --max-seconds-per-scale 30
```

### Availability summary

| Port | Candidate | Availability | Reason | Scales completed |
| --- | --- | --- | --- | ---: |
| `VectorIndex` | `sqlite-vec` | unavailable | Python package unavailable | 0 |
| `VectorIndex` | `hnswlib` | unavailable | Python package unavailable | 0 |
| `VectorIndex` | `LanceDB` | unavailable | Python package unavailable | 0 |
| `Embedder` | `nomic-embed-text` | unavailable | `sentence_transformers` package unavailable | 0 |
| `Embedder` | `bge-small` | unavailable | `sentence_transformers` package unavailable | 0 |
| `Embedder` | `MiniLM` | unavailable | `sentence_transformers` package unavailable | 0 |

All requested O2/O3 candidates were unavailable in this offline environment. No 1k, 100k, or 1M scale completed. This is an unavailable-dependency result, not a failed benchmark.

Full benchmark report: [`docs/evidence/m02/o2-o3-vector-embedding-benchmark.json`](m02/o2-o3-vector-embedding-benchmark.json)

## O2/O3 decision records

Both decisions explicitly defer production selection until candidates are available:

- **O2 Vector Index**: [`docs/decisions/0013-o2-vector-index-selection.md`](../decisions/0013-o2-vector-index-selection.md)
  - Status: `accepted with qualification gap`
  - Selected: `null`
  - Reason: No requested VectorIndex candidate completed in this environment

- **O3 Embedder**: [`docs/decisions/0014-o3-embedder-selection.md`](../decisions/0014-o3-embedder-selection.md)
  - Status: `accepted with qualification gap`
  - Selected: `null`
  - Reason: No requested Embedder candidate completed in this environment

The decisions preserve the `VectorIndex` and `Embedder` port boundaries for future qualification when dependencies are installed.

## Retrieval service behavior verified

The test suite confirms:

1. **Hybrid retrieval**: Full-text and vector candidates merge correctly.
2. **Ranking**: Recency, source confidence, and version state order results.
3. **Forgetting**: Forgotten records are excluded from all retrieval results.
4. **Topic pause**: Paused topics are filtered from proactive retrieval; direct questions override pause.
5. **Token budget**: Context assembly stays within budget and retains higher-priority content.
6. **Persistence**: Retrieval results survive store close/reopen.
7. **Safe metadata**: Hit metadata is deterministic and content-free.

## Fresh-store and legacy-import boundaries

All tests used newly created temporary SQLite stores. No command, adapter, fixture, migration, or evidence path imports data from an earlier Mellow project. The CP4 changes remain behind the existing injected ports and the single Reasoning Loop.

## Failed or deferred checks

- No live provider, network API, `.env` file, reference project, or real personal data was used.
- No requested O2/O3 candidate completed due to missing dependencies (`sqlite-vec`, `hnswlib`, `lancedb`, `sentence_transformers`).
- This checkpoint does not verify later M02 sensitivity, quota, backup, API/CLI, evaluation, or property checkpoints.

## Verdict

CP4 verification passed locally. Retrieval tests pass, benchmark harness is reproducible and offline, and O2/O3 decision records explicitly defer production selection with clear qualification gaps. M02 remains **not accepted** and requires the later checkpoints and Owner review gate.
