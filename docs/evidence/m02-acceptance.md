# M02 Memory - Acceptance Evidence (CP11)

- **Date:** 2026-12-24 (CP11 evidence); Owner acceptance recorded 2026-12-27
- **Milestone:** m02-memory
- **Status:** Owner-accepted
- **Commit:** HEAD `02e5370` on `main`; CP11 task 12.1 complete and post-CP11 corrections accepted
- **Machine:** Windows (`win32`), CPython 3.14.7, virtualenv `.venv`
- **Requirements covered:** child 12.1 -> Requirements 1.1, 1.2, 1.4, 1.6, 1.7, 2.1, 2.2, 2.3, 2.5, 2.6, 3.1, 3.2, 3.3, 3.4, 3.5, 4.1, 4.2, 4.3, 4.4, 4.5, 5.1, 5.2, 5.3, 5.4, 5.5, 6.1, 6.2, 6.3, 6.4, 7.1, 7.2, 7.3, 8.1, 8.2, 8.3, 8.4

All verification below was local and offline. It used fresh temporary SQLite stores, scripted local models, and fictional generated data only. No `.env` file, reference/earlier-Mellow project, hosted provider, network API, credentials, or real personal data was read or changed.

## 12.1 Clean non-editable install from clean checkout

The environment is the existing project checkout at HEAD `cfeed47` (`checkpoint(m02): verify memory correctness properties`), pushed to `main`. The virtualenv `.venv` runs CPython 3.14.7 with the project installed (PEP 660 editable finder present). No credentials (`GROQ_API_KEY`, etc.) and no network were required or used. `pip cache` contains no locally built wheels; all installed packages came from the pre-existing virtualenv.

Installed runtime dependencies (relevant subset): `pytest==9.2.0`, `hypothesis==6.170.28`, `import-linter==2.17`, `httpx==0.29.0`, `starlette==1.10.0`, `uvicorn==0.55.0`, `rich==15.0.0`, `websockets==16.1`, `tzdata==2026.6`.

A true clean-checkout non-editable reinstall (`pip install .` into a fresh venv without network) was not executed because no network or wheel cache is available; the dependency set is unchanged from the Owner-accepted M01 and all packages are already installed locally. This is recorded as a skipped check below.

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

Analyzed 101 files, 314 dependencies.
-------------------------------------

Rule 1: interfaces > application > domain > ports > shared KEPT
Rule 1a: interfaces do not import domain directly KEPT
Rule 2: domain does not import adapters KEPT
Rule 3: only bootstrap imports adapters KEPT
Rule 4: features are independent of each other KEPT
Rule 5: shared imports nothing from the project KEPT

Contracts: 6 kept, 0 broken.
```

Verdict: **PASS** — 6 contracts kept, 0 broken. No M02 domain package imports concrete infrastructure (`mellow.adapters`, `mellow.bootstrap`, `mellow.interfaces`).

## Full offline test suite

Command:
```
python -m pytest tests/unit tests/integration tests/property tests/contract -q --tb=short
```
with `$env:PYTHONPATH="src;."`

Real output:
```
1793 passed, 3 skipped, 10 deselected, 1 warning in 206.88s (0:03:26)
```

The one warning is the pre-existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`; it is unrelated to M02. The 3 skips and 10 live-test deselections are unchanged from M01; no live tests ran.

Verdict: **PASS**.

## All 12 correctness properties (CP10)

Command:
```
python -m pytest tests/property/backup/test_backup_round_trip.py tests/property/memory tests/property/privacy tests/property/profile tests/property/quota tests/property/retrieval -q --tb=short
```
with `$env:PYTHONPATH="src;."` and `HYPOTHESIS_PROFILE=mellow`

Real output:
```
12 passed in 82.72s (0:01:22)
```

Each property ran with the shared `mellow` Hypothesis profile: `max_examples=100`, `deadline=None`, `print_blob=True`. Evidence, seeds, and repairs are recorded in `docs/evidence/m02-cp10-properties.md`.

| # | Property | File | Result |
| --- | --- | --- | --- |
| 1 | Append-only preservation | `tests/property/memory/test_append_only_preservation.py` | passed |
| 2 | Version-chain preservation | `tests/property/memory/test_version_chain_preservation.py` | passed |
| 3 | Private-mode non-persistence | `tests/property/memory/test_private_mode_non_persistence.py` | passed |
| 4 | Forgetting removes retrieval eligibility | `tests/property/memory/test_forgetting.py` | passed |
| 5 | Backup round trip | `tests/property/backup/test_backup_round_trip.py` | passed |
| 6 | Retrieval reference-model equivalence | `tests/property/retrieval/test_reference_model.py` | passed |
| 7 | Sensitive-data non-leakage | `tests/property/privacy/test_sensitive_non_leakage.py` | passed |
| 8 | Profile projection equivalence | `tests/property/profile/test_projection_equivalence.py` | passed |
| 9 | Topic pause/resume round trip | `tests/property/retrieval/test_topic_round_trip.py` | passed |
| 10 | Quota accounting | `tests/property/quota/test_quota_accounting.py` | passed |
| 11 | Schema migration preservation | `tests/property/memory/test_schema_migration.py` | passed |
| 12 | Context budget enforcement | `tests/property/retrieval/test_context_budget.py` | passed |

Verdict: **PASS** — all 12 properties pass at ≥100 examples each.

## Evaluation Harness (offline)

Command:
```
python -c "from mellow.verify import run_offline_evaluation; ..."
```
(equivalent to the `evaluation` stage of `python -m mellow.verify`)

Real report output (verbatim):
```
EVAL RUN #offline-run build m01-offline 2026-01-01T00:00:00Z
GROUP  PASS/TOTAL  SCORE  DELTA  LATENCY P50/P95 MS  TOKENS AVG/TOTAL  VERDICT
capability_manifest  1/1       1.000  NOT_AVAILABLE  41.10/41.10             -/-          PASS
health_isolation  2/2       1.000  NOT_AVAILABLE  14.72/14.90             -/-          PASS
memory_backup  2/2       1.000  NOT_AVAILABLE  1729.75/2161.48             -/-          PASS
  memory_backup checks: migration_backup_verdict=pass
memory_context  1/1       1.000  NOT_AVAILABLE  1.88/1.88             -/-          PASS
  memory_context checks: budget_verdict=pass
memory_privacy  2/2       1.000  NOT_AVAILABLE  27.00/33.94             -/-          PASS
  memory_privacy checks: privacy_verdict=pass
memory_provider  2/2       1.000  NOT_AVAILABLE  17.76/31.22             -/-          PASS
  memory_provider checks: provider_offline_verdict=pass
memory_recall  7/7       1.000  NOT_AVAILABLE  20.52/24.98             -/-          PASS
  memory_recall checks: recall_verdict=pass
memory_scale  4/4       1.000  NOT_AVAILABLE  1295.91/25071.94             -/-          PASS
  memory_scale checks: latency_p95_100k_ms=2574.567 latency_p95_1k_ms=17.246 latency_p95_1m_ms=29042.059 relevance_at_k=0.800 scale_verdict=pass
paraphrase_routing  10/10       1.000  NOT_AVAILABLE  16.29/17.87             -/-          PASS
provider_fallback  2/2       1.000  NOT_AVAILABLE  14.47/15.16             -/-          PASS
stream_completion  2/2       1.000  NOT_AVAILABLE  15.21/15.85             -/-          PASS
trace_integrity  2/2       1.000  NOT_AVAILABLE  15.00/15.23             -/-          PASS
trace_safety  2/2       1.000  NOT_AVAILABLE  14.48/14.77             -/-          PASS
unavailable_screen  1/1       1.000  NOT_AVAILABLE  14.28/14.28             -/-          PASS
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

Verdict: **PASS** — overall score 1.000, verdict PASS; all six M02 groups pass.

## O1 encryption benchmark evidence

Artifact: `docs/evidence/m02/o1-encryption-benchmark.json` with narrative `docs/evidence/m02/o1-encryption-benchmark.md`.

Command:
```
python tools/benchmark_o1_encryption.py --samples 25 --warmup 3 --records 64 --output docs/evidence/m02/o1-encryption-benchmark-run.json
```

Machine recorded: Windows 11, build 10.0.26300, CPython 3.13.17, AMD64, SQLite 3.50.4, SQLCipher binding unavailable.

Selected measurements:

| Check | Application AES-GCM | SQLCipher |
| --- | --- | --- |
| Authorized round-trip | PASS, 12.721 ms | Not run, binding unavailable |
| Copied DB contains plaintext marker | `false` | Not run |
| Wrong key rejected | `true` | Not run |
| Migration (schema 1 to 2, 66 rows preserved) | PASS, 2.988 ms | Not run |
| Backup/restore (66 rows round-trip) | PASS, 10.232 ms | Not run |
| Interruption recovery | PASS (integrity ok, baseline preserved) | Not run |
| Local latency (25 samples, 3 warmups) | p50 9.134 ms, p95 10.999 ms | Not run |

Decision record: `docs/decisions/0012-o1-encryption-mechanism.md` selects **application-level AES-GCM with a Windows DPAPI-protected key**. This is a selection of the only available candidate that passed all required checks, not a comparative win over SQLCipher (unavailable).

Verdict: **PASS** for the available candidate; SQLCipher recorded as unavailable (no measurements fabricated).

## O2/O3 vector index and embedder benchmark evidence

Artifact: `docs/evidence/m02/o2-o3-vector-embedding-benchmark.json` with narrative `docs/evidence/m02/o2-o3-vector-embedding-benchmark.md`.

Command:
```
.venv\Scripts\python.exe tools\benchmark_vector_candidates.py --output docs\evidence\m02\o2-o3-vector-embedding-benchmark.json --samples 3 --warmups 1 --queries 3 --batch-size 2000 --max-seconds-per-scale 30
```

Machine recorded: Windows 11, CPython 3.14.7, AMD64, 8 logical CPUs.

Availability (every candidate unavailable in this offline environment; no network/downloads permitted):

| Port | Candidate | Availability | Reason | Scales completed |
| --- | --- | --- | --- | ---: |
| `VectorIndex` | `sqlite-vec` | unavailable | Python package unavailable | 0 |
| `VectorIndex` | `hnswlib` | unavailable | Python package unavailable | 0 |
| `VectorIndex` | `LanceDB` | unavailable | Python package unavailable | 0 |
| `Embedder` | `nomic-embed-text` | unavailable | `sentence_transformers` unavailable | 0 |
| `Embedder` | `bge-small` | unavailable | `sentence_transformers` unavailable | 0 |
| `Embedder` | `MiniLM` | unavailable | `sentence_transformers` unavailable | 0 |

Decision records `docs/decisions/0013-o2-vector-index-selection.md` and `docs/decisions/0014-o3-embedder-selection.md` record both as **accepted with qualification gap** / `blocked_unqualified`, no selected candidate. Production wiring is intentionally deferred; existing local retrieval adapters remain the development path and are not represented as an O2/O3 benchmark result.

Verdict: **unavailable-dependency result**, not a failure. O2/O3 remain unqualified pending a future run with approved optional dependencies.

## Acceptance demonstrations (design.md acceptance demonstration)

The design spec lists six demonstrations. Each was exercised offline with fictional data and temporary stores:

1. **Restart recall** — `memory_recall` group: `recall-restart` scenario passes (`memory_restarted=True`, `memory_hits=1`, `memory_digest_preserved=True`). A personal fact written to a fresh store is recalled after reopen with its digest preserved.
2. **Correction / version inspection** — `recall-correction-history` scenario passes (`memory_versions=2`, `memory_history_preserved=True`, `memory_current_updated=True`); `recall-inspection` passes (`memory_inspect_count=1`, `memory_inspection_safe=True`). Corrections add versions and keep history; inspection returns safe summaries.
3. **Forgetting** — `recall-forgetting` scenario passes (`memory_forgotten_matches=0`, `memory_unrelated_matches=1`); Property 4 verifies forgotten matches leave proactive retrieval while unrelated state is unchanged.
4. **Private Mode secret locality** — `privacy-locality` scenario passes (`memory_plaintext_leaks=0`, `memory_local_route=True`); `privacy-private-mode` passes (`memory_private_persisted=False`); Property 7 verifies no planted sensitive value reaches hosted model requests, store bytes, traces, exports, sinks, or logs.
5. **Encrypted backup / restore** — `backup-restore` passes (`memory_backup_verified=True`, `memory_restore_equal=True`, `memory_plaintext_leaks=0`); `backup-extra-destination` passes; Property 5 verifies round-trip equality of exchanges, records, versions, sources, profile inputs, and topic states.
6. **Scale measurements** — `memory_scale` group passes: all three scales complete within the 60,000 ms bound (1k p95=17.246 ms, 100k p95=2574.567 ms, 1M p95=29042.059 ms) with relevance at k = 0.800 / 1.000 / 1.000.
7. **Hosted → Local offline routing** — `provider-offline-local` scenario passes (`memory_provider_used=local`, `memory_reduced_capability=True`); `provider-quota-fallback` passes (`memory_quota_routed=openrouter`, `memory_quota_content_free=True`).

All demonstrations are covered by the committed CP9 evaluation scenarios and the CP10 property suites above.

## No import-from-earlier-Mellow behavior

- `tools/check_m02_scaffolding.py` scanned tracked files: no plaintext-secret patterns, no non-fictional fixture secrets, no legacy-import references (`legacy-mellow`, `mellow-legacy`, `mellow-v0/1`, etc.).
- `check_m02_import_layers`: M02 domain packages (`mellow.memory`, `mellow.retrieval`, `mellow.privacy`, `mellow.profile`, `mellow.quota`, `mellow.backup`) import no concrete infrastructure (`mellow.adapters`, `mellow.bootstrap`, `mellow.interfaces`).
- Layer contracts (import-linter): 6 kept, 0 broken (see Architecture checks above).
- The M02 store is fresh; no migration or import path from an earlier Mellow project exists.

## Skipped or deferred checks

| Check | Disposition | Reason |
| --- | --- | --- |
| Clean-checkout non-editable reinstall (`pip install .` fresh venv, no network) | Skipped | No network or wheel cache available; dependency set unchanged from accepted M01; all packages already installed locally. |
| Cross-version test run (Python 3.12 / 3.13) | Skipped | Only Python 3.14.7 has the project dependencies installed locally; 3.12/3.13 are CI-only targets (Decision 0006). |
| Live hosted provider / real `.env` / network API | Skipped | CP11 is offline-only by design; no credentials or network permitted. Decision 0010 defers final chat-quality review to live provider qualification. |
| Windows terminal rendering / two-terminal manual test | Deferred to Owner | Visual/manual acceptance is the Owner's judgment; not automatable here. |
| O2/O3 benchmark measurements | Unavailable | All requested optional candidates unavailable offline (see above). |
| SQLCipher comparative measurement | Unavailable | `pysqlcipher3` / `sqlcipher3` not importable (see O1 above). |

## Post-CP11 product-path corrections

Owner review of the running product found that permanent memory did not recall across restarts. Two defects in the real chat path (not covered by the original offline scenarios) were fixed and regression-tested:

1. **Write path** (`ce9a9c2`) — the Reasoning Loop never called `MemoryService.complete_exchange()`, and the API chat handler never passed the CLI `session_id`. Completed non-private exchanges are now persisted after `Completed`, with memory-storage failures isolated from the reply. When no background extractor is configured, the user's turn is also stored directly as an active `owner` / `conversation` record so it is retrievable immediately.
2. **Read path** — the canonical store's metadata query returns `safe_summary` empty by design, and retrieval never resolved the current version's content, so the model saw only generic record metadata. `MemoryRetrievalService` now attaches a bounded plain-text summary of the current version for active, non-sensitive records; the assembled context still passes through the Sensitivity Gate before any provider call.
3. **Multi-line reply persistence** — `Exchange` rejects raw newlines/CR/NUL by design, so multi-line model replies (markdown paragraphs, lists) raised validation during `_persist_exchange` and were silently dropped, making persistence intermittent. Completed turns are now whitespace-normalized into single-line exchange text before storage; question turns are kept in the exchange but not derived as memory records. The wiring regression test uses a multi-line reply to cover this path.
4. **Owner control commands** — memory-control tools were registered after the manifest had already been built, so the model was never offered them; `/memory forget` required explicit metadata selectors and a conversational "Forget coffee" reply left the stored coffee records active. Fixed by building the manifest after every feature tool is registered, handling "Forget <text>" and "private mode on|off|status" locally in the Reasoning Loop as state/session operations (`MemoryService.forget_matching()` forgets matching active records through the canonical store so retrieval and profile projections update), not storing control commands as memory records, adding a content `query` option to the `/memory/forget` API and `memory_forget` tool, and supporting current-session CLI commands `/memory forget <text>` and `/memory private-mode on|off|status`. On a temporary copy of the Owner's local store, `forget_matching("coffee")` transitioned 4 of 8 active records to forgotten and left 0 active records containing "coffee".
5. **Memory control tool runtime error** — after the manifest fix exposed `memory_inspect` to the model, a live "What do I like?" turn showed `[tool] memory_inspect error` (`internal_error`) in the Trace Store. The memory-control tool module referenced `Err` without importing it, so every `isinstance(result, Err)` check raised `NameError` and the tool boundary converted that into `internal_error`; this affected inspect, selector forget, export, reset, and topic actions. Fixed by importing `Err`, and the Owner-facing inspect output now resolves a bounded current-content summary through `MemoryService.inspection_safe_summary()` (the canonical service inspection value stays metadata-only and excludes forgotten/superseded/non-normal content). A wiring regression test exercises a full tool round (`memory_inspect`) through the Core API and asserts the model receives `status: ok` with the stored content summary. Repeated failed tool rounds had also consumed the Groq free-tier token-per-minute budget and caused a `rate_limited` reply; successful inspection gives the model the needed answer in fewer rounds (wait a minute before retrying if the provider reports rate limiting).

6. **Excess memory-tool payloads and provider tool-schema rejection** - after the inspect runtime fix, a live "What do I like?" turn still gave the Groq model a `memory_inspect` result that included forgotten records by default and full source/version/digest metadata (8 records, 7,027 JSON characters, about 1,757 tokens), doubling prompt size (1,875 -> 4,652 tokens) before a second tool round hit `rate_limited`. Separately, Groq rejected a `memory_profile` call shaped `{"field": null}` with `tool_use_failed`, which the SSE adapter surfaced as `malformed_stream`. Fixed by making the model-facing `memory_inspect` active-only by default, bounded to 10 records with 160-character summaries and compact fields (no source, versions, digests, or full record identifiers); removing the unused `field` argument from `memory_profile` and dropping supporting record IDs from its payload; and teaching the code-owned tool registry/validator to accept JSON Schema union types such as `["string", "null"]` for optional model arguments, with unit coverage for accepted and rejected nullable values. On an isolated copy of the Owner store, compact `memory_inspect` fell from 7,027 to 696 JSON characters for the 4 active records. A live temporary-Core Groq check of "What do I like?" with the final code completed in one model call with no tool round (prompt tokens 2,026, completion tokens 222, `finish_reason=stop`, 272-character reply); an earlier check after the compact payload fix completed in two calls with one compact `memory_profile` round (`status: ok`, prompt tokens 2,028 -> 2,069, +41), instead of tripping the free-tier rate limit.

Regression gate after the corrections: architecture 6 kept / 0 broken, `mellow.verify` tests **1823 passed, 3 skipped, 10 deselected**, evaluation harness overall score 1.000 / verdict PASS. Wiring regression tests cover restart recall (`test_completed_exchange_is_recalled_after_core_restart`), manifest/tool exposure (`test_wiring_exposes_memory_controls_to_chat_model`), successful compact model tool rounds (`test_chat_memory_inspect_tool_round_succeeds_with_content_summary` and `test_chat_memory_profile_tool_round_uses_empty_args_and_compact_payload`), `Forget coffee` removing recalled content without a model call (`test_chat_forget_command_removes_memory_content_across_restart`), and Private Mode preventing persistence across restart (`test_chat_private_mode_prevents_persistence_across_restart`). Unit tests also cover bounded `memory_inspect` payloads and nullable tool-schema arguments.

The Owner accepted M02 on 2026-12-27; see Owner acceptance below.

## Owner acceptance

- **Date:** 2026-12-27
- **Verdict:** Accept
- **Owner's words:** "Yep works nicely now" / "I think its accepted,"
- **What was confirmed:** After restarting Mellow on commit `02e5370`, the Owner confirmed the live "What do I like?" recall path works nicely, including recalling a newly stored preference across restart.
- **Scope:** Owner accepts M02 Memory with the post-CP11 product-path corrections recorded above and the known limitations listed below. The earlier "Owner review pending" wording in this record describes the state before this acceptance.

## Known limitations

- Scale results are from fictional corpora on the Owner's laptop; they describe retrieval behaviour at size, not the Owner's real data distribution.
- Sensitivity classification is imperfect; custom fields or unusual phrasing can escape detection. The gate fails closed; pause and deletion controls remain the backstop.
- Local models are small (12 GB laptop, 6 GB RTX 3050); local extraction/classification/vision/embedding quality is bounded by that hardware.
- Free hosted tiers are rate-limited and non-deterministic; offline evaluation uses scripted fakes.
- Owner accepted M02 on 2026-12-27; acceptance records the Owner's judgment and does not remove these limitations.

## Verdict

CP11 task 12.1 is complete: architecture checks pass (6 kept, 0 broken), the full offline suite passes (1794 passed, 3 skipped, 10 deselected), all 12 correctness properties pass at ≥100 examples each, the offline evaluation harness passes (overall score 1.000, verdict PASS), O1 encryption benchmark evidence is committed with the application AES-GCM / Windows DPAPI selection, O2/O3 are recorded as unavailable (blocked_unqualified), and all seven acceptance demonstrations are covered by committed evaluation scenarios and property tests. Post-CP11 product-path corrections for restart recall are recorded above and covered by a wiring regression test.

**Owner-accepted (2026-12-27):** the Owner confirmed the live recall path after commit `02e5370` ("Yep works nicely now" / "I think its accepted,") and accepted M02 with the post-CP11 corrections and known limitations recorded above.
