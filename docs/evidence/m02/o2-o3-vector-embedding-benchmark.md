# M02 O2/O3 vector index and embedder benchmark

## Scope

This evidence qualifies the requested candidates through the M02 `VectorIndex` and `Embedder` ports using generated fictional records only:

- Vector indexes: `sqlite-vec`, `hnswlib`, and `LanceDB`.
- Local embedders: `nomic-embed-text`, `bge-small`, and `MiniLM`.

The harness has local adapters for each candidate. It does not wire any candidate into production. It never reads `.env`, reference projects, earlier Mellow data, or live APIs. Model loading uses local-only mode and does not download weights.

## Reproducible command

```text
.venv\Scripts\python.exe tools\benchmark_vector_candidates.py --output docs\evidence\m02\o2-o3-vector-embedding-benchmark.json --samples 3 --warmups 1 --queries 3 --batch-size 2000 --max-seconds-per-scale 30
```

Configuration recorded in the JSON report:

| Field | Value |
| --- | ---: |
| Seed | `20261202` |
| Vector dimensions | `32` |
| Required scales | `1,000`, `100,000`, `1,000,000` |
| Query count | `3` |
| Measured samples per query | `3` |
| Warmups | `1` |
| Batch size | `2,000` |
| Per-scale time budget | `30` seconds |
| Generated data | yes |
| Personal data | no |
| Network | no |
| `.env` read | no |

Machine recorded by the run: Windows 11, CPython 3.14.7, AMD64, 8 logical CPUs.

## Availability and measurements

No requested optional candidate was available in this environment. Each candidate has an explicit result for every required scale, and all unavailable scales have null measurements. No p50, p95, recall, RAM, build/update, persistence, crash-recovery, or model-footprint value was inferred.

| Port | Candidate | Availability | Reason | Scales completed |
| --- | --- | --- | --- | ---: |
| `VectorIndex` | `sqlite-vec` | unavailable | Python package unavailable | 0 |
| `VectorIndex` | `hnswlib` | unavailable | Python package unavailable | 0 |
| `VectorIndex` | `LanceDB` | unavailable | Python package unavailable | 0 |
| `Embedder` | `nomic-embed-text` | unavailable | `sentence_transformers` package unavailable | 0 |
| `Embedder` | `bge-small` | unavailable | `sentence_transformers` package unavailable | 0 |
| `Embedder` | `MiniLM` | unavailable | `sentence_transformers` package unavailable | 0 |

The 100k and 1M candidates therefore did not attempt to run. This is an unavailable-dependency result, not a failed benchmark and not evidence that one candidate is faster or more relevant than another.

The report schema still reserves the required measures. For supported future runs, vector candidates record recall-at-k, p50/p95 search latency, process RSS and RSS delta, build time, update time, persistence after reopen, and simulated close/reopen recovery. Embedder candidates record p50/p95 batch encoding latency, process RSS, measured record count, dimensions, and in-memory model parameter footprint. A supported run that exceeds the per-scale budget is recorded as `incomplete_time_budget` with the measured record count rather than being reported as complete.

## Decision outcome

The JSON report records both O2 and O3 as `blocked_unqualified` with no selected candidate. The decision records explain why production wiring is intentionally deferred:

- [`docs/decisions/0013-o2-vector-index-selection.md`](../../decisions/0013-o2-vector-index-selection.md)
- [`docs/decisions/0014-o3-embedder-selection.md`](../../decisions/0014-o3-embedder-selection.md)

The existing local retrieval adapters remain the development path. They are not represented as a benchmark result for any requested O2/O3 candidate.

## Limitations

- Optional dependencies and model weights were not installed because this run was offline and no network or hosted service was permitted.
- No scale completed, so this report cannot compare relevance, latency, RAM, durability, or model footprint.
- Crash recovery is designed as close/reopen validation for future available candidates, not power-loss injection.
- Process RSS includes interpreter and dependency allocations.
- A future qualified run must use this schema, the same fictional-data constraints, and a new decision record rather than rewriting this evidence.
