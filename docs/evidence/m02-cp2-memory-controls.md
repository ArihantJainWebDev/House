# M02 CP2 memory controls evidence

## Scope

This checkpoint covers Task 3.6 only. It verifies the M02 `MemoryService`, Owner correction and forgetting controls, Private Mode request-boundary behavior, and the durable extraction worker. The tests use fresh per-test SQLite stores and fictional values only. No `.env` file, reference project, earlier-Mellow data, or live API was read or changed.

M02 is **not marked accepted** by this checkpoint.

## Environment and store isolation

- Repository: `C:\Users\agraw\Music\House\house`
- Platform: Windows (`win32`)
- Python: `3.14.7`
- Interpreter: `.venv\Scripts\python.exe`
- Store setup: each pytest case uses a new `tmp_path / "mellow.sqlite3"`; the direct state demonstration used two new temporary SQLite files.
- Test data: fictional ambient-music preference and fictional private note; no secrets.

## Fresh-store memory test suite

Command:

```text
.venv\Scripts\python.exe -m pytest tests\unit\memory tests\integration\memory -q
```

Real output:

```text
.......................................... [100%]
42 passed in 11.36s
```

## Focused worker and reply-boundary verification

Command:

```text
.venv\Scripts\python.exe -m pytest tests\unit\memory\test_memory_service.py::test_non_private_completion_returns_before_background_extraction_finishes tests\integration\memory\test_extraction_worker.py::test_claim_lease_and_release_are_owner_scoped tests\integration\memory\test_extraction_worker.py::test_expired_lease_is_recovered_and_can_be_claimed_by_another_worker tests\integration\memory\test_extraction_worker.py::test_worker_retries_with_backoff_then_dead_letters_extractor_failures tests\integration\memory\test_extraction_worker.py::test_expired_encrypted_job_recovers_after_store_restart -vv
```

Real result:

```text
tests/unit/memory/test_memory_service.py::test_non_private_completion_returns_before_background_extraction_finishes PASSED [ 20%]
tests/integration/memory/test_extraction_worker.py::test_claim_lease_and_release_are_owner_scoped PASSED [ 40%]
tests/integration/memory/test_extraction_worker.py::test_expired_lease_is_recovered_and_can_be_claimed_by_another_worker PASSED [ 60%]
tests/integration/memory/test_extraction_worker.py::test_worker_retries_with_backoff_then_dead_letters_extractor_failures PASSED [ 80%]
tests/integration/memory/test_extraction_worker.py::test_expired_encrypted_job_recovers_after_store_restart PASSED [100%]
5 passed in 0.36s
```

The focused results demonstrate:

- **Reply before extraction:** the non-private completion returned successfully while the blocking extractor was still running; the durable job was queued and dispatch was asynchronous.
- **Lease ownership:** a second worker could not release the first worker's lease; release by the owner succeeded and the job could be reclaimed.
- **Lease restart recovery:** an expired lease was recovered and claimed by another worker.
- **Retry and dead letter:** the extractor failure used bounded retry backoff and ended in `dead_letter` with the safe `memory_extraction` failure code after the configured attempts.
- **Restart:** an encrypted queued job survived store close/reopen and was completed by the replacement worker, producing one derived record.

## Correction and forgetting through store state

A separate Python demonstration used a fresh SQLite store, appended an Owner record, appended a correction as version 2, inspected the immutable chain, then applied `ForgetSelector(subject_key="owner")`. It queried the store before and after forgetting rather than sending a deletion instruction to a model.

Real output:

```text
correction.store_state {'versions': ['version-1', 'version-2'], 'current': 'version-2'}
forget.store_state {'proactive_hits': 0, 'historical_hits': 1, 'lifecycle': 'forgotten'}
```

This confirms correction preserves version 1 and makes version 2 current. Forgetting changes the canonical lifecycle state, removes the record from normal retrieval, and retains the historical audit row when explicitly requested.

## Private Mode store state

The same demonstration completed a fictional Private Mode exchange against a separate fresh store and inspected SQLite state directly.

Real output:

```text
private_mode.store_state {'exchanges': 0, 'extraction_jobs': 0, 'memory_records': 0}
```

Private Mode therefore created no exchange, no extraction job, and no derived Memory Record.

## Files covered

- `src/mellow/memory/service.py`
- `src/mellow/memory/worker.py`
- `src/mellow/privacy/private_mode.py`
- `src/mellow/adapters/sqlite_memory_store.py`
- `src/mellow/adapters/encrypted_store.py`
- `tests/unit/memory/`
- `tests/integration/memory/`

No plaintext secret appears in this evidence, the test output, or the fictional values used for this checkpoint.

## Checkpoint status

Evidence was generated from the real commands and direct store-state output above. Commit and push results are recorded below after the checkpoint commit is created.
