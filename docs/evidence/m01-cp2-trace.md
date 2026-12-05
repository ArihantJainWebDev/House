# m01 CP2: Trace stream and persistence (events, redaction, SQLite store, live bus, replay)

- **Date:** 2026-12-05
- **Commit:** none yet: pending Owner verdict (HEAD is still `18b414a` on `milestone/m01-brain`; all CP2 work is uncommitted, Decision 0003)
- **Machine:** Windows laptop, 12 GB RAM, RTX 3050 6 GB (the project's standing description, not re-measured). Python 3.14.7 in the project-local `.venv`; the bundled SQLite library reports 3.50.4. Only Python 3.14.7 was run.
- **Requirements covered:** child 1.1, 1.2, 1.4, 3.2, 4.5, 6.1, 6.2, 6.4, 6.5, 6.6, 10.4 (the requirement ids named by tasks 3.1 to 3.7) → parent requirements per `m01-brain/requirements.md` (not re-traced in this record)

Every result below is `mock` (scripted fakes, in-memory fakes, temporary SQLite files) or `local` (a real run on this machine). **No result is `live`.** No hosted provider was called, no real key was used, the real `.env` was not read, and there was no network access. Task 3.7's text ends "Commit ... and push". **Neither was done** (Decision 0003); the commit is PENDING the Owner's verdict.

## Commands and results

### The CP2 gate

| Command | Kind | Result |
| --- | --- | --- |
| `.\.venv\Scripts\mellow-verify.exe` | local | exit 0. architecture: PASS (`Analyzed 32 files, 49 dependencies.`, `Contracts: 5 kept, 0 broken.`). tests: PASS (`1234 passed, 2 skipped in 11.19s`). evaluation: NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6)) |
| `.\.venv\Scripts\mellow-verify.exe --strict` | local | exit 1. architecture PASS, tests PASS (`1234 passed, 2 skipped in 10.48s`), evaluation: FAIL (evaluation harness not built yet (m01 task 7.6) (--strict: unavailable stage counts as failure)) |
| `.\.venv\Scripts\python.exe -m pytest -q` | mock + local | exit 0, `1234 passed, 2 skipped in 10.29s`. No warnings were printed |
| `.\.venv\Scripts\python.exe -m pytest tests/unit -q` | mock + local | exit 0, `1093 passed in 5.77s` |
| `.\.venv\Scripts\python.exe -m pytest tests/property -q` | local | exit 0, `4 passed in 1.37s` |
| `.\.venv\Scripts\python.exe -m pytest tests/contract -q` | mock | exit 0, `117 passed, 2 skipped in 1.29s` |
| `.\.venv\Scripts\python.exe -m pytest tests/integration -q` | mock + local | exit 0, `14 passed in 0.72s` |
| `.\.venv\Scripts\python.exe -m pytest tests/architecture -q` | local | exit 0, `6 passed in 2.83s` |
| `.\.venv\Scripts\lint-imports.exe` | local | exit 0, `Contracts: 5 kept, 0 broken.` (`Analyzed 32 files, 49 dependencies.`) |
| `.\.venv\Scripts\python.exe -m pytest tests/unit/test_trace_bus.py tests/unit/test_trace_emitter.py tests/integration/test_trace_pipeline.py tests/integration/test_trace_flow.py -q`, three runs in a row | mock + local | exit 0 each time: `69 passed in 0.84s`, `69 passed in 0.84s`, `69 passed in 0.84s` |
| Full suite with `PYTHONIOENCODING=cp1252` (variable removed afterwards), output to a file | local | exit 0, `1234 passed, 2 skipped in 10.22s` |
| `.\.venv\Scripts\python.exe -m pytest tests/contract -q -rs` | mock | `117 passed, 2 skipped in 1.80s`; the two skips are the CP1 ones: `SKIPPED [1] tests\contract\test_chat_model.py:541: http cannot produce configuration` and `... http cannot produce unknown` |

The folder counts add up: 1093 + 4 + 117 + 14 + 6 = 1234 passed, plus the 2 skipped contract cases. The last count recorded in Addendum 2 of the CP1 record was `887 passed, 2 skipped`, so CP2 adds 347 passing tests.

Passing tests per new or changed test file (each file run alone, `local`/`mock`):

| File | Result |
| --- | --- |
| `tests/unit/test_trace_events.py` | `116 passed in 0.36s` |
| `tests/unit/test_trace_redaction.py` | `64 passed in 0.38s` |
| `tests/property/test_trace_redaction_properties.py` | `1 passed in 1.60s` |
| `tests/unit/test_sqlite_trace_store.py` | `28 passed in 1.41s` |
| `tests/contract/test_trace_store.py` | `38 passed in 0.78s` (every case runs against the SQLite store and an in-memory fake) |
| `tests/unit/test_trace_bus.py` | `27 passed in 0.35s` |
| `tests/unit/test_trace_emitter.py` | `28 passed in 0.27s` |
| `tests/unit/test_trace_replay.py` | `28 passed in 0.85s` (every case runs against the SQLite store and a fake, where it applies) |
| `tests/integration/test_trace_pipeline.py` | `5 passed in 0.41s` |
| `tests/integration/test_trace_flow.py` | `9 passed in 0.63s` |
| `tests/unit/test_dataclass_cross_version.py` | `24 passed in 0.17s` (a changed file: the CP2 trace event was added to its list of frozen types, 3 new tests) |

### Architecture rules bite for CP2

| Step | Kind | Result |
| --- | --- | --- |
| `src\mellow\domain\trace\_probe.py` containing `import mellow.adapters.sqlite_trace_store`, then `lint-imports.exe` | local | exit 1. `Rule 2: domain does not import adapters BROKEN` and `Rule 3: only bootstrap imports adapters BROKEN` (Rule 3's source list includes `mellow.domain`, so both rules forbid it). `Contracts: 3 kept, 2 broken.` Line under each: `mellow.domain.trace._probe -> mellow.adapters.sqlite_trace_store (l.1)`. `Analyzed 33 files, 50 dependencies.` |
| Delete the probe, `Test-Path src\mellow\domain\trace\_probe.py`, re-run `lint-imports.exe` | local | `False`; exit 0, `Contracts: 5 kept, 0 broken.` |
| `src\mellow\ports\_probe.py` containing `import mellow.domain.trace.events` (an upward import), then `lint-imports.exe` | local | exit 1. `Rule 1: interfaces > application > domain > ports > shared BROKEN`, `Contracts: 4 kept, 1 broken.`, line `mellow.ports._probe -> mellow.domain.trace.events (l.1)` under `mellow.ports is not allowed to import mellow.domain:`. `Analyzed 33 files, 50 dependencies.` |
| Delete the probe, `Test-Path src\mellow\ports\_probe.py`, re-run `lint-imports.exe` | local | `False`; exit 0, `Contracts: 5 kept, 0 broken.` |

Both probe files were deleted before the next step and are not in the working tree.

### Secret checks

| Command | Kind | Result |
| --- | --- | --- |
| `.\.venv\Scripts\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | exit 0, `20 passed in 0.24s` |
| `git check-ignore -v .env` | local | exit 0, `.gitignore:2:.env	.env` |
| `git status --short --untracked-files=all`, lines containing `.env` | local | 0 lines |
| `scripts/guard.py` with JSON piped on stdin, fake key built at run time (`'gsk_' + 'a' * 30`) in the content | local | exit 2: `Blocked by scripts/guard.py: content written to src/mellow/x.py matches a Groq API key pattern (gsk_aaa...). Secrets belong only in the untracked .env.` |
| `scripts/guard.py`, write to path `.env` | local | exit 2: `Blocked by scripts/guard.py: .env holds local secrets and is gitignored. Document variables in .env.example with empty values instead.` |
| `scripts/guard.py`, write to `src/mellow/shared/x.py` with ordinary content | local | exit 0 |
| Key-pattern scan of every new and modified file with the eight patterns in `scripts/guard.py` | local | see "End-of-session checks" below |

### Privacy check against the real code

A throwaway script (kept under `C:\Users\agraw\AppData\Local\Temp`, not in the repository, not committed) built events through the **real** `TraceEmitter`, `Redactor`, `TraceBus` and `SqliteTraceStore` on temporary files. The planted text is a fake sentence, `I think my sister Dana is moving to Lisbon in March`, and a hyphenated version of the same words, `i-think-my-sister-dana-is-moving-to-lisbon-in-march`. After each phase it read every byte of the database, WAL and shm files (while the store was open and again after it was closed) and searched for `lisbon`, `dana` and `sister`. Each phase used a fresh database.

| Phase | What was planted | Accepted | Rejected | Words found in the SQLite files |
| --- | --- | --- | --- | --- |
| 1 | The sentence (with spaces) in every schema field of every one of the nine kinds except `tool.invoked.arguments` (40 probes), in five unknown fields per kind named `text`, `content`, `message`, `prompt`, `reply` (45 probes), and as the whole `data` value (9 probes) | **0** | **94** (all with code `trace_event_invalid`) | none, open or closed |
| 2 | The hyphenated words (no spaces) in every schema field except `tool.invoked.arguments` (40 probes) | **14** | 26 | `lisbon`, `dana`, `sister` found, open and closed |
| 3 | The sentence as a value, as a key, and nested in a list, inside `tool.invoked.arguments` | **3** | 0 | `lisbon`, `dana`, `sister` found, open and closed |
| 4 | An `input.received` event for a request 51 characters long (the sentence's length); then `list_traces()` | accepted | n/a | none. `request_summary` was `chat, 51 chars` |

The 14 fields that accepted the hyphenated words: `context.assembled.tools_offered`, `model.call.provider`, `model.call.model`, `model.call.error_code`, `model.call.finish_reason`, `tool.invoked.tool`, `tool.invoked.call_id`, `tool.result.tool`, `tool.result.call_id`, `tool.result.error_code`, `reply.completed.finish_reason`, `reply.incomplete.error_code`, `health.changed.component`, `health.changed.reason`. All are identifier-like or code-like string fields. Every integer, number, boolean and closed-set field refused it.

What this shows, stated plainly:

- A natural sentence (with spaces or punctuation) cannot be stored in any field except the arguments of a tool call. This is the property Decision 0007 relies on and it held in 94 of 94 attempts.
- It is **not** true that "no conversation text can reach the SQLite file". Two routes exist. (1) `tool.invoked.arguments` is an arbitrary bounded JSON object (requirement 8.7 asks for validated arguments to be recorded). Conversation text can reach the trace through a tool argument, for example a search query. Redaction removes secrets (key shapes, authorization headers, configured secrets, raw provider bodies), not ordinary words, so the words were stored as written. (2) Identifier-like and code-like fields accept a short run of letters, digits and `-_.:/@+`, so a caller that misuses them can store hyphenated words, up to 64 or 200 characters depending on the field.
- Decision 0007's wording ("Nothing to leak by construction", "A field that cannot hold text cannot leak it") is therefore stronger than what the schema enforces for these two routes. The decision record was not edited beyond its date.
- This is a known limitation to report and was not fixed in CP2. The one check made in CP2 for it is a schema test that bans unconstrained text fields (`test_no_schema_field_is_unconstrained_free_text`), and it passes.

### Reading of the closed-loop test (found while auditing for Python 3.12/3.13)

A second throwaway script, `local`, Python 3.14.7:

| Scenario | Result |
| --- | --- |
| The scenario of `tests/unit/test_trace_bus.py::test_publish_after_the_consumer_loop_has_closed_does_not_raise` (a consumer starts waiting, `asyncio.run` returns, then `publish`) | After `asyncio.run` returned, the subscription's waiter was **no longer registered** (`False`). `asyncio.run` cancels the pending task on shutdown, and the cancelled consumer clears its waiter. So `publish` has nothing to wake and the closed-loop branch in `bus.py` (`except RuntimeError` in `_wake`) is not reached by this test |
| A consumer waiting on a loop that is closed without cancelling its task (`loop.close()`), then `publish` | The waiter was registered, `_wake` was called with the closed loop (`loop closed: True`), returned without raising, and `publish` did not raise. The branch works when exercised by hand on 3.14.7 |

The behaviour of `call_soon_threadsafe` on a closed loop (a `RuntimeError`, caught by `_wake`) is therefore **untested by the suite on every Python version**, and checked by hand on 3.14.7 only. The test passes either way. This is a test gap, not a failing behaviour. No test or source file was changed (the task allows no change to `src/` or `tests/` unless a gate step finds a defect, and nothing failed). It is recorded for the Owner and for a later test task.

### Python 3.12 and 3.13 risk audit (a reading, not a test)

**This is a reading of the code and tests, not a run.** Python 3.12 and 3.13 were not installed, not run, and no other Python version was installed. GitHub CI on `windows-latest` with 3.12 and 3.13 is the real check, and it has not run on this code. The last time (CP1) a reading missed a version difference that CI found, so absence of findings here is weak evidence.

Files read in full: `src/mellow/domain/trace/{__init__,events,redaction,store,bus,emitter,replay}.py`, `src/mellow/adapters/sqlite_trace_store.py`, `tests/unit/test_trace_{events,redaction,bus,emitter,replay}.py`, `tests/unit/test_sqlite_trace_store.py`, `tests/unit/test_dataclass_cross_version.py` (the diff), `tests/contract/test_trace_store.py`, `tests/property/test_trace_redaction_properties.py`, `tests/integration/test_trace_pipeline.py`, `tests/integration/test_trace_flow.py`, `tests/conftest.py`, and `pyproject.toml`'s pytest section. A text search over the trace test files for `pytest.raises`, `match=`, `monkeypatch`, `new_event_loop`, `get_event_loop`, `asyncio.timeout`, `TaskGroup`, `time.sleep` and `ResourceWarning` was used to list the assertions below.

| Area | What the code or tests do | Version-specific dependency? |
| --- | --- | --- |
| `dataclasses` with `slots` and `frozen` (the known 3.12 vs 3.13 difference for non-field assignment) | `FieldSpec`, `TraceEvent`, `EmitOutcome`, `RedactionResult`, `Migration`, `TraceSummary`, `Replay` (and `Rig`, `Planted` in tests) are frozen and slotted. Assignment to a real field expects `FrozenInstanceError` (`test_trace_events.py` 458, `test_trace_replay.py` 275, `test_dataclass_cross_version.py` 78). Assignment to a non-field name accepts `(AttributeError, TypeError)` (`test_trace_events.py` 461, `test_trace_replay.py` 277, `test_dataclass_cross_version.py` 85). `test_trace_emitter.py` 436 uses `pytest.raises(Exception)` on a real field with a comment saying why. `Redactor` is not a dataclass; its own `__setattr__` raises `AttributeError` on every version, and its tests accept `(AttributeError, TypeError)`. `TraceEvent` was added to the cross-version suite | No dependency found. No assertion on a non-field assignment pins one exception type |
| `asyncio` event loop and `call_soon_threadsafe` on a closing loop | `bus._wake` calls `loop.call_soon_threadsafe` and catches `RuntimeError` | The behaviour (a `RuntimeError` on a closed loop) is documented and was seen on 3.14.7 only by hand. **Not covered by the suite** (see the section above) |
| `asyncio` task cancellation | `TraceSubscription.__anext__` catches `BaseException`, clears its waiter and re-raises. Tests expect `asyncio.CancelledError` from a cancelled consumer, and `gather(..., return_exceptions=True)` returning a `CancelledError` for a cancelled child | No dependency found. Same observable behaviour expected on 3.12 to 3.14 |
| `asyncio.wait_for`, `asyncio.run` | Used in tests only as a hang guard (`run()` in `test_trace_flow.py`, `published()` in `test_trace_emitter.py`, `drain()` in `test_trace_bus.py`). From memory, not checked here: 3.12 reimplemented `wait_for` on top of `asyncio.timeout`, so the awaited coroutine runs in the caller's task rather than a new one. The code under test sets and resets its context variable inside one coroutine, so it should not matter | Not verified on 3.12. No dependency found by reading |
| Async generator finalisation | The trace code defines no async generator. `ProviderLayer.stream` (CP1 code) is an async generator, and every new test that uses it iterates it to the end. The one test that puts `trace_scope` around the yields of an async generator also consumes it fully | No dependency found. `trace_scope` already tolerates a reset in a different context (`ValueError`) |
| `asyncio.Queue` | Not used. The bus is a `deque` behind a `threading.Lock` | None |
| Task scheduling order | `test_interleaved_requests_keep_independent_contiguous_traces` asserts the live stream switched trace at least twice, which relies on tasks resuming in first-in-first-out order after `asyncio.sleep(0)`. `asyncio.gather` creates ordinary tasks and the eager task factory (new in 3.12) is opt-in and not enabled | Relies on default CPython scheduling, believed the same on 3.12 to 3.14. Not run on 3.12 or 3.13 |
| `sqlite3` autocommit and `isolation_level` | `sqlite3.connect(..., isolation_level=None, check_same_thread=False)`; the code issues `BEGIN IMMEDIATE`, `COMMIT`, `ROLLBACK` itself. The new `autocommit` attribute (3.12) is not set, so the legacy default applies | No dependency found. The module docstring says the same |
| `sqlite3.Connection.backup` | Used to copy the database before a migration to `<name>.pre-v<N>.bak`, then the destination connection is closed in a `finally`. The test reopens the backup and compares rows | No dependency found. `backup` exists since 3.7 |
| `sqlite3` error classes and message text | `_classify` uses `exc.sqlite_errorcode` (available since 3.11) masked to its primary code, and falls back to the lower-cased message text (`locked`, `disk is full`) only if the code is missing. Tests assert `sqlite3.IntegrityError` by class (`test_sqlite_trace_store.py` 140, 151) and never assert on SQLite's message text. The garbage-file test relies on SQLite raising an error at the first `PRAGMA journal_mode = WAL`, which `open` maps to `trace_store_unavailable` through any `sqlite3.Error` | No exact exception type or message text from SQLite is asserted beyond `IntegrityError`. The bundled SQLite library version differs by interpreter build (3.50.4 here; the versions on 3.12 and 3.13 were not observed). The SQL used (`ON CONFLICT DO NOTHING` needs 3.24, `RAISE(ABORT)`, WAL, `PRAGMA table_info`) is old |
| `PRAGMA` behaviour | `foreign_keys`, `journal_mode = WAL`, `synchronous = NORMAL` (read back as `1`), `busy_timeout`. `_configure` reads them back and refuses to open if WAL or foreign keys did not stick | No dependency found. The tests assert `('wal',)` and `(1,)`, the same values on every SQLite release |
| `sqlite3` `ResourceWarning` for an unclosed connection (new in 3.13, per the 3.13 release notes and reports such as [Python 3.13 throws a ResourceWarning for SQLite databases that aren't explicitly closed](https://alexwlchan.net/notes/2025/python3-13-sqlite-warnings/)) | By reading, every connection the new code or tests open is closed: the store's `close()`, the `with` form, `contextlib.closing` in test helpers, `conn.close()` on each failed `open`, and `dest.close()` in `_backup`. `pyproject.toml` has no `filterwarnings` setting, so a warning would not fail the run. The local 3.14.7 runs printed no warnings; 3.14 also has this warning, which is mild evidence for 3.13 | No dependency found. Not run on 3.13 |
| `contextvars` | One module-level `ContextVar`, set and reset by `trace_scope`. `reset` raising `ValueError` (different context) is caught; the `RuntimeError` for a reused token cannot occur. Tasks copy the context at creation, which one test asserts | No dependency found |
| `threading` | `Lock`, `RLock`, `Event`, `Barrier`, `Thread`, all with a 30 second guard. The store uses `check_same_thread=False` behind one `RLock`. Worker-thread assertion failures in tests would surface only as pytest warnings, on every version | No dependency found |
| PEP 695 syntax | `type JsonValue = ...` (`events.py`), `type _Waiter = ...` (`bus.py`), `def ok[T]` and `def run[T]` in tests. All need Python 3.12 and 3.12 is the declared floor. The aliases are never used with `isinstance` or `get_type_hints` | Needs 3.12 or later; satisfied |
| `re` | Patterns use `\b`, lookbehind `(?<![A-Za-z0-9])`, named groups, `DOTALL`, and `fullmatch`. By reading, no character class contains `--`, `&&`, `||`, `~~` or a nested `[` (the shapes that trigger a `FutureWarning`), and every call passes `count` and `flags` by keyword or not at all | No dependency found. One oddity, not version related: `_TIME_RE` uses `\d`, which matches non-ASCII decimal digits in a `str` pattern; `_decode_row` re-formats the parsed time and compares it with the stored text, so a damaged event row is still rejected, but `list_traces` accepts such a `started_at` without re-checking. Not changed |
| `json` | `json.dumps(..., allow_nan=False)` and `separators`; `json.loads` failures caught as `(ValueError, RecursionError)`. Integers in arguments are capped at 2**63 before they reach `json.dumps`, so the integer string-conversion limit cannot be hit. Argument depth is capped at 6 before any recursive walk. No test feeds deeply nested JSON text to `json.loads` | No dependency found |
| `datetime` | `datetime.UTC` (3.11), `astimezone(UTC)`, `timezone`, formatting by hand with `strftime`-free f-strings. No `utcnow`, no `fromisoformat`. Aware datetimes only | No dependency found |
| `pathlib` | `Path.with_name`, `exists`, `unlink(missing_ok=True)`, `glob("*.bak")`, `iterdir`, `read_bytes`. `test_trace_flow.py` builds a read-only SQLite URI from `path.resolve().as_uri()` and reads the `-wal` and `-shm` files while the store is open. It passes on Windows with 3.14.7 | `pathlib` was reworked in 3.13. I did not read the 3.12 or 3.13 sources and did not run it, so `as_uri()` on a runner's temporary path is not verified. No dependency found by reading |
| `hypothesis` | One property test. `conftest.py` sets `deadline=None`, 100 examples and a printed reproduction blob. The generated characters come from the running interpreter's Unicode database, so the examples differ between Python versions; the property does not depend on a particular character | Examples differ by version. No dependency found |
| Exact exception types asserted | `sqlite3.IntegrityError`, `ValueError` (bad migration list, bad buffer size, scope body), `asyncio.CancelledError`, `RuntimeError` (two consumers; type only), `StopAsyncIteration`, `OSError` (propagated from a fake store), `TypeError` (pickling or copying a `Redactor`, a non-string secret, a non-mapping root; all raised by the project's own code), `FrozenInstanceError`, and the tuple or `Exception` forms above | By type only; none of these is raised by a version-dependent standard library path except as listed above |
| Exception message text asserted | None from the standard library or SQLite. Assertions on message text are either on the project's own fixed messages (`"2" in error.safe_message`, `"too large" in result.error.safe_message`) or are *absence* checks (a secret, a path, SQL or an unknown field name must not appear) | None |

Result: **nothing found that depends on a Python 3.12, 3.13 or 3.14 specific detail.** Items marked "not verified" above need a CI run. Remaining risk that a reading cannot remove: the unrun `pathlib.as_uri()` on a runner path, the bundled SQLite version on the runners, `wait_for` and scheduling behaviour on 3.12, and anything this reading missed.

### Decision-record error found at the gate

`docs/decisions/0007-trace-records-shape-not-conversation-text.md` and its row in `docs/decisions/README.md` carried the date `2026-12-06`. The session date is 2026-12-05 (Decision 0008 had the right date). Both were corrected to `2026-12-05`. This was an error, found at the gate, not a decision change. No other text of 0007 was edited.

### End-of-session checks

Run after all documents were written (the privacy and closed-loop scripts live in the Windows temp folder, outside the repository).

| Command | Kind | Result |
| --- | --- | --- |
| `.\.venv\Scripts\mellow-verify.exe` (final re-run) | local | exit 0. architecture PASS, tests PASS (`1234 passed, 2 skipped in 10.56s`), evaluation NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6)) |
| `git log --oneline -1` | local | `18b414a fix(m01): make dataclass immutability tests pass on Python 3.12` (HEAD unchanged; branch `milestone/m01-brain`) |
| `git diff --cached --name-only` | local | empty: nothing is staged |
| `git status --short --untracked-files=all` | local | 8 modified files (`tasks.md` and `tasks.meta.json` marked by the task tool; `docs/decisions/README.md`, `docs/evidence/README.md`, `docs/evidence/m01-cp1-providers.md`, `docs/journal/README.md`, `docs/user-testing/README.md`; `tests/unit/test_dataclass_cross_version.py`) and 22 untracked files (8 trace source files, 10 test files, `docs/decisions/0007-…` and `0008-…`, and the two CP2 documents). No `.env`, no `_probe.py`, no temporary file |
| Key-pattern scan of those 30 files with the eight patterns in `scripts/guard.py` (the new documents included) | local | `patterns: 8; scanned 30 files; hits: 0` |
| `Test-Path src\mellow\domain\trace\_probe.py`, `Test-Path src\mellow\ports\_probe.py` | local | `False`, `False` |
| Search of the repository (outside `.venv` and `.git`) for `_probe*`, `cp2_*`, `*.bak`, `*.tmp` files | local | none found |
| `git check-ignore -v .env` | local | exit 0, `.gitignore:2:.env	.env` |

## Evaluation run

Not run. The Evaluation Harness is m01 tasks 7.1 to 7.6. The evaluation stage of `mellow-verify` is NOT AVAILABLE and fails under `--strict`. No scenario was scored and no report card exists. Evaluation: NOT AVAILABLE.

## Measurements

| Metric | Value | Runs | Notes |
| --- | --- | --- | --- |
| Full offline suite wall time (as printed by pytest) | 10.29 s (pytest), 11.19 s (verify), 10.48 s (verify `--strict`), 10.22 s (`cp1252` run) | 4 | `local`, Python 3.14.7, one machine. A sample, not a benchmark. Not a performance claim |
| Trace flow, bus, emitter and pipeline files together | 0.84 s, 0.84 s, 0.84 s | 3 | Same caveats. The three runs were stable (same result each time) |

No store throughput, latency or live-bus delay was measured. The bus tests assert counts and order, never wall-clock time.

## Property test failures

None seen. `tests/property` holds 4 tests (error safety, settings repr safety, provider error safety, and the new redaction property), and all passed in every run of this session. The new property is `test_redacted_output_has_no_secret_input_untouched_and_idempotent` in `tests/property/test_trace_redaction_properties.py` (100 examples). No seed or counterexample was produced. The design's property list (tasks 8.1 to 8.13) is later work.

## Skipped or deferred checks

| Not verified | Why / where it lands |
| --- | --- |
| GitHub CI on the new code | Nothing is pushed (Decision 0003). **CI has not run on this code.** The last green CI run was `18b414a` (CP1 and fixes) on 3.12 and 3.13 |
| Python 3.12 and 3.13 | Not run. Only 3.14.7 exists on this machine. Only a reading was done (section above) |
| The closed-loop wake path in the live bus | Not covered by the suite; checked by hand on 3.14.7 only (section above). Needs a test that closes the loop without cancelling the consumer |
| The bundled SQLite version on the CI runners | Not observed. Local is 3.50.4 |
| 2 contract skips: `http-configuration`, `http-unknown` | CP1 skips, unchanged. The HTTP adapter does produce `unknown` for a `302` reply; recorded in the CP1 record |
| Evaluation harness, baselines, scenarios | m01 tasks 7.1 to 7.6 |
| Emitting events from a real request | No reasoning loop exists. Only `model.call` can be produced, through the CP1 `ProviderLayer` and scripted models in tests. The other eight kinds are emitted by hand in tests |
| Where the trace file lives, and settings wiring | Not decided or built. Nothing in the running program opens a trace store yet (CP5) |
| Store behaviour under a long run or a large trace | Not measured. The size caps are 8 KiB per event and 2 KiB for tool arguments |
| A real power loss | Not tested. `synchronous = NORMAL` can lose the last few committed events in that case |
| Editor-triggered hooks | Unchanged from CP0; still unconfirmed on save (CP0 T9 skipped) |

## Known limitations

- Conversation text can reach the trace through `tool.invoked.arguments`, for example a search query, because requirement 8.7 asks for validated arguments. Redaction removes secrets, not ordinary words. Confirmed with a fake sentence (Privacy check, phase 3). Known limitation, not fixed here.
- Identifier-like and code-like fields accept short hyphenated words (14 of 40 fields accepted them in phase 2). Decision 0007's wording is stronger than the schema enforces for this route and for tool arguments.
- The redaction guard is pattern based. A secret that is base64-encoded, hex-encoded, split, or shorter than 8 characters glued to other letters and digits is not removed (documented in `redaction.py`). Anything an unlisted pattern covers is not removed.
- The trace is built but nothing emits into it except tests. There is no chat, no Trace terminal, no reasoning loop, and the program does not open a trace file.
- The store is append-only by API: there is no delete or purge. Owner deletion arrives with m02.
- Store calls are synchronous and run on the caller's thread (the event loop, in the Core Service).
- `synchronous = NORMAL` in WAL mode: an application crash loses no committed event, a power loss may lose the last few.
- The live bus drops the oldest event of a subscriber that falls behind. The count is kept; the store keeps everything.
- The migration test covers one forward migration (a v2 added only in a test) and the backup copy. There is no real v2 yet.
- `list_traces` shows a `request_summary` (shape only, such as `chat, 42 chars`) only for a trace whose first appended event is `input.received` (the trace row is created by the first append and not updated afterwards); every other trace shows `None`.
- The `builds`, `eval_runs` and `eval_group_results` tables exist for task 7.3 and have no API yet.
- Only Python 3.14.7 was run. The closed-loop wake path is untested by the suite. See the audit.
- CP2 is uncommitted. The working tree is the only copy until the Owner accepts and the commit is made. `.kiro/specs/m01-brain/tasks.md` and `tasks.meta.json` show as modified in `git status` because the task tool marked tasks, not because they were edited by hand.
- Task 3.7's text ends "Commit ... and push". Decision 0003 overrides it; neither was done.

## Planning note

The wave graph in `tasks.md` groups 3.6 (wave 7) with tasks from later checkpoints (`4.6` in CP3, `5.2` in CP4, and several `8.x`), so the task tool did not list 3.6 as ready even though its `_Depends on_` (3.4 and 3.5) were met. This was reported to this session by the orchestrator; the tool's output was not observed here. Tasks were started by their real dependencies, not by wave. The wave graph is advisory and imprecise. `tasks.md` was not edited for this.

## Working tree notes

- The working tree also carries an **uncommitted, documentation-only change from before CP2**: "Addendum 3: CI green on Python 3.12 and 3.13" appended to `docs/evidence/m01-cp1-providers.md`. It will be committed with CP2.
- `tests/unit/test_dataclass_cross_version.py` is modified (a test file, +7 lines): CP2 added the trace event to its list of frozen types. This was made in task 3.1, before this session.
- `docs/decisions/README.md` is modified: index rows for 0007 and 0008, and the date correction above.
- Files created or changed in this task (3.7), all documents: `docs/user-testing/m01-cp2-trace.md` (new), `docs/evidence/m01-cp2-trace.md` (this file, new), `docs/journal/README.md` (CP2 entry appended), `docs/user-testing/README.md` and `docs/evidence/README.md` (CP2 index rows), `docs/decisions/0007-trace-records-shape-not-conversation-text.md` and `docs/decisions/README.md` (date fix). No file under `src/` or `tests/` was changed in this task. No Decision Record 0009 was written: no process decision came out of this gate.

## Verdict

**Demonstrates:** (`mock` and `local`) the trace event schema, the redaction guard, the SQLite trace store, the live bus, the emitter and replay satisfy 1234 offline tests (1093 unit, 4 property, 117 contract plus 2 CP1 skips, 14 integration, 6 architecture), all stable across three runs of the new trace files and under a `cp1252` console encoding. Every kind of event round-trips exactly through the real store; the store and an in-memory fake pass one shared contract suite; a migration with a backup loses no rows and a failing migration rolls back completely. A whole request played through the real store, bus, redactor and emitter gives the same events live, stored and replayed; planted fake secrets appear in no stored row, live event, replay, error or outcome; a subscriber that leaves mid-stream, a closed bus and a failing store do not stop the emitter, and a store failure shows up as a reported gap. The layer rules reject a `domain` import of an adapter and a `ports` import of `domain`, and recover when the violation is removed. The secret scan, the guard and the `.env` ignore rule behave as before.

**Does not demonstrate:** that the trace is free of conversation text (it can reach it through tool arguments and hyphenated identifier values, shown above); that the secret filter catches anything outside its patterns; any behaviour on Python 3.12 or 3.13 or on GitHub (CI has not run on this code); any real request, since nothing emits into the trace except tests; any chat, Trace terminal, reasoning loop, tool, memory or evaluation capability; any performance. It is not an acceptance claim: the Owner's review (`docs/user-testing/m01-cp2-trace.md`) has not happened, and nothing is committed.

## Owner review and verdict

- **Date:** 2026-12-06
- **Verdict:** Accept
- **Q1:** Shape-only trace accepted. Structured diagnostics are required, including prompt/input tokens, completion/output tokens and total tokens when reported.
- **Q2:** Decision 0008 accepted.
- **Q3:** Capture maximum useful structured detail: provider/model, fallback, latency, first-event latency, token counts, context counts, tools, validated arguments, result status, errors, health transitions, persistence status and replay gaps. Keep raw ordinary conversation text out of the main trace.
- **Optional command:** skipped by the Owner; agent verification remains the evidence for the gate.

The CP2 commit was created after this verdict, per Decision 0003.
