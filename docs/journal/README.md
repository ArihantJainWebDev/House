# Engineering journal

One entry per working session, appended by hand from **real output**. Never generated, never estimated, never written from memory after the fact.

The journal is the project's development record: what was attempted, what the tests actually said, what broke, what was decided and why. It is the source for checkpoint reports, the README's verified-capability list, and any later explanation of how Mellow was built.

## Rules

- Write the entry at the end of the session, before the checkpoint commit.
- Copy numbers from real command output. No approximations, no "about", no filled-in expectations.
- Record failures as prominently as successes, including property-test counterexamples and their seeds.
- Label every result **mock**, **local** or **live**.
- Name skipped checks and known limitations.
- Reference the commit the session produced.

## Entry format

```markdown
## <date> â€” <checkpoint or spec/task> â€” <short title>

**Session goal:** one line.

**Tasks attempted:** task ids from the child spec.

**What was built:** files added or changed, and what each does. Mention anything deliberately not built.

**Tests run:** exact commands and real results.
| Command | Result |
| --- | --- |
| `...` | `N passed, M skipped` |

**Evaluation:** report-card figures if the harness ran, or "not run" and why.

**Bugs found:** what broke, how it was found (property test, example test, architecture check, hook, manual), the seed and counterexample for property failures, and the fix.

**Decisions:** any choice made, with a link to its Decision Record.

**Assumptions still unverified:** anything labelled assumption that a live run has not confirmed.

**Known limitations:** carried into the checkpoint report.

**Commit:** `<sha>` on `<branch>`. Pushed: yes/no.
```

## Entries

Append new entries below, newest last.

## 2026-12-05 â€” Phase 0, process foundation â€” Establish evidence-gated process before feature code

**Session goal:** Put the process controls in place that keep a 108-feature project from drifting, before any m01 feature code is written.

**Tasks attempted:** None from `m01-brain/tasks.md`. This session is Phase 0, the process foundation, recorded in Decision Record 0001.

**What was built:**

- `.gitignore` â€” protects `.env`, all local data stores, backups, trace output, evaluation runs, and scratch files. Written first, because four real API keys were sitting untracked in `.env`.
- `.env.example` â€” documents all variables with empty values. Renamed the local-model variable from the reference project's `LMSTUDIO_BASE_URL` to `LOCAL_BASE_URL`, since the Owner runs Bionic rather than LM Studio and the adapter only needs an OpenAI-compatible `/v1` endpoint.
- Seven steering files in `.kiro/steering/`: `product.md` (identity, constraints, claims policy, anti-gamification), `architecture.md` (layers, one-way dependency rule, one-reasoning-path rule, capabilities-from-code rule), `testing-and-security.md` (eight verification layers, secret controls, release blockers), `privacy-and-data.md` (sensitive data, append-only memory, provenance-based forgetting, permission before action), `trace-and-evaluation.md` (trace rules, evaluation as a build gate, report-card format), `working-rules.md` (spec hierarchy, task and checkpoint rules, scope-change path, honesty rules), and `claims-and-limitations.md` (`inclusion: auto`, loaded on demand when writing any claim).
- `docs/journal/`, `docs/decisions/`, `docs/evidence/` with formats and rules for each.
- `docs/decisions/0001-process-foundation.md` â€” the decision to complete this phase before feature code, with the three reference-project failure modes each mapped to a specific control.
- `scripts/guard.py` â€” pre-write guard blocking `.env` writes, eight API-key and private-key patterns, `.gitignore` edits that would ignore `.kiro`, and any write into the read-only reference projects.
- Three hooks in `.kiro/hooks/`: `guard-secrets-and-kiro` (PreToolUse, **enabled now**), `tests-on-save` and `verify-before-stop` (both **disabled** until their commands exist; m01 task 1.8 enables them).
- Rewrote `.kiro/specs/m01-brain/tasks.md`: 72 tasks across 9 checkpoints, each with an explicit `_Depends on_` line, exact verification commands, and 9 dedicated checkpoint tasks that are the only ones permitted to commit and push.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `git check-ignore -v .env` | local | `.gitignore:2:.env` â€” ignored |
| `git status --short --untracked-files=all` | local | `.env` absent from output |
| `scripts/guard.py` Ã— 7 cases | local | 4 blocks (fake Groq key, `.env` write, `.gitignore` hiding `.kiro`, reference-project write), 3 allows (normal source, `.env.example`, empty stdin) â€” all exit codes as expected |
| `validate_spec_format` on `m01-brain/tasks.md` | local | No format issues found |
| Dependency-graph consistency check | local | 72 declared tasks, 72 graph entries, 121 dependency edges, 21 waves; every task appears exactly once, every dependency is declared and sits in an earlier wave |

**Evaluation:** Not run. The Evaluation Harness is built in m01 task group 7; `tools/verify.py` (task 1.6) reports the eval stage as unavailable until then rather than passing silently.

**Bugs found:** None in the controls. One pre-existing risk was found and closed: `.env` with four live API keys had no `.gitignore` protecting it, so any `git add -A` would have committed it. Fixed before anything else in this session.

**Decisions:** `0001-process-foundation` â€” adopt an evidence-gated process foundation before feature code. Chose per-task dependencies over the reference project's coarser wave-only graph, because m01's true dependencies cross group boundaries (the trace schema is required by the provider, tool and reasoning layers alike).

**Assumptions still unverified:**

- Bionic exposes an OpenAI-compatible `/v1/chat/completions` endpoint at the configured port. m01 task 9.2 probes it and records the observed interface.
- The free hosted tiers support native tool calling well enough for the one-reasoning-path design. m01 tasks 9.1â€“9.4 measure this and pick the brain model from the evidence (open decision O4).
- No hosted-provider behaviour has been measured yet. Every figure in this session is `local`.

**Known limitations:**

- No feature code exists. The project is not installable yet; `pyproject.toml` is m01 task 1.2.
- Two of the three hooks are disabled by design until their commands exist.
- The guard is a pre-write control, not a history scanner. The tracked-file secret scan is m01 task 1.5.

**Commit:** see `docs/evidence/m01-cp0-process-foundation.md`. Branch `milestone/m01-brain`.

## 2026-12-05 â€” CP0 (m01 tasks 1.1â€“1.8) â€” Project foundation, gate and hooks

**Session goal:** Build the installable project foundation and run the CP0 gate, then hand it to the Owner for testing without committing.
**Tasks attempted:** 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7 (built in earlier sessions, uncommitted) and 1.8 (the CP0 gate, this session).
**What was built:**
- `src/mellow/` package skeleton: `shared`, `ports`, `domain`, `application`, `adapters`, `features`, `interfaces`, `bootstrap`, each with `__init__.py`. Also `tests/{unit,property,contract,integration,architecture}`, `evals/scenarios/` and `tools/`, with `.gitkeep` files in the empty ones.
- `pyproject.toml`: metadata, Python >=3.12, pinned dev dependencies, console entry points `mellow`, `mellow-trace` and `mellow-verify`, and the pytest configuration with the `live` marker excluded by default.
- `src/mellow/shared/ids.py`, `errors.py`, `types.py`, `clock.py`: identifiers, typed errors that are safe to print, `Result` (`Ok`/`Err`), and the `Clock` protocol.
- `src/mellow/adapters/system_clock.py`: the default clock.
- `src/mellow/bootstrap/settings.py`: `.env` plus environment loader, `Secret` wrapper that prints as `Secret(***)`, required `MELLOW_TIMEZONE`, loopback-only bind host, provider chains.
- `tests/conftest.py`: the shared Hypothesis profile (100 examples, seed blob printed on failure) and fixtures.
- `tests/architecture/test_layers.py`: drives the five import-linter rules.
- `tests/unit/test_no_secrets_tracked.py`: scans tracked files for key patterns.
- `tests/unit/test_clock.py`, `test_errors.py`, `test_harness.py`, `test_ids.py`, `test_settings.py`, `test_types.py`, `test_verify.py` and `tests/property/test_error_safety.py`, `test_settings_repr_safety.py`.
- `src/mellow/verify.py` and the `mellow-verify` entry point: architecture, tests, then evaluation (NOT AVAILABLE until task 7.6; FAIL under `--strict`).
- `.github/workflows/verify.yml`: `windows-latest`, Python 3.12 and 3.13, runs `mellow-verify`. Never run on GitHub.
- This session (1.8): `.kiro/hooks/tests-on-save.json` and `verify-before-stop.json` enabled and switched to `.venv\Scripts\python.exe`; `docs/decisions/0003-commit-after-owner-test.md`; edits to `.kiro/steering/working-rules.md`, `docs/decisions/README.md` and `docs/user-testing/README.md` for the new commit order; `docs/user-testing/m01-cp0-foundation.md`; `docs/evidence/m01-cp0-foundation.md`.
- Deliberately not built: any model call, memory, trace, tool, chat interface or evaluation harness.
**Tests run:**
| Command | Kind | Result |
| --- | --- | --- |
| `.\.venv\Scripts\mellow-verify.exe` | local | exit 0; architecture PASS, tests PASS (`106 passed in 4.38s`), evaluation NOT AVAILABLE |
| `.\.venv\Scripts\mellow-verify.exe --strict` | local | exit 1; evaluation FAIL (unavailable stage counts as failure) |
| `.\.venv\Scripts\python.exe -m pytest -q` | local | `106 passed in 4.42s` (100 unit, 2 property, 4 architecture) |
| `.\.venv\Scripts\lint-imports.exe` | local | `Contracts: 5 kept, 0 broken.` |
| Deliberate `import mellow.interfaces` in `domain`, then `lint-imports.exe` | local | exit 1, `Contracts: 4 kept, 1 broken.`; after deleting the file, `5 kept, 0 broken.` |
| `tests/unit/test_no_secrets_tracked.py` | local | `20 passed in 0.26s` |
| `scripts/guard.py` Ã— 7 cases | local | 4 blocked (exit 2), 3 allowed (exit 0) |
| Hook commands run by hand from the repo root | local | `102 passed in 3.57s`; `mellow.verify` exit 0 |
**Evaluation:** not run. The harness is m01 tasks 7.1â€“7.6. The evaluation stage reports NOT AVAILABLE.
**Bugs found:**
- Task 1.5: a test of the `live` marker was found to be fragile and was fixed in that task. The failure output is not reproduced here because it was not re-run this session.
- Task 1.4: `tzdata` was found to be needed for `ZoneInfo` and is pinned in `pyproject.toml` (`tzdata==2026.6`).
- A shell virtual environment on this machine was broken, which forced a project-local `.venv`. Plain `python` and `pip` on PATH belong to the old Mellow project.
- Task 1.6: the verify module was placed at `src/mellow/verify.py` rather than `tools/verify.py` as the task text says. `tools/` holds only a `.gitkeep`.
- Task 1.5: test configuration lives in `pyproject.toml`, with no `pytest.ini` file, though the task text names `pytest.ini`.
- Task 1.8: both disabled hook commands called plain `python`, which resolves to the wrong environment on this machine. They now call `.venv\Scripts\python.exe` by relative path. Found by reading the hook files before enabling them.
- No property-test counterexample or seed was produced in this session.
**Decisions:** [0003](../decisions/0003-commit-after-owner-test.md): commit and push of a checkpoint happen only after the agent gate passes and the Owner has tested it. CP0 is therefore left uncommitted. The checkpoint task text in `tasks.md` is not edited, since the task tool keys on that text.
**Assumptions still unverified:**
- The GitHub Actions workflow works on `windows-latest` with Python 3.12 and 3.13. It has not run.
- The editor fires `tests-on-save` and `verify-before-stop` as configured. Only the commands were run by hand.
- The Owner's real `.env` loads with the new settings loader once `MELLOW_TIMEZONE` is added and `LMSTUDIO_BASE_URL` is renamed to `LOCAL_BASE_URL`. The agent did not read that file.
**Known limitations:**
- No model call, memory, trace, tool or evaluation scoring.
- Only Python 3.14.7 was exercised locally.
- `guard-secrets-and-kiro` still calls plain `python`; harmless because `scripts/guard.py` uses only the standard library.
- CP0 exists only in the working tree until the Owner tests and accepts it.
**Commit:** none yet: pending Owner test. HEAD is `b1840be` on `milestone/m01-brain`. Pushed: no.

## 2026-12-05 â€” CP1 (m01 tasks 2.1â€“2.8) â€” Provider layer and fallback, plus a CP0 CI defect

**Session goal:** Close the CP1 gate for the provider layer and hand it to the Owner uncommitted. First investigate and fix the failed GitHub Actions run for CP0.
**Tasks attempted:** 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7 (built earlier this session by sub-agents, uncommitted) and 2.8 (the CP1 gate). Also an unplanned fix to a CP0 test (task 1.5/1.6 area): see Bugs found.
**What was built:**
- `src/mellow/ports/chat_model.py` (2.1): the `ChatModel` protocol and its types: `ModelRef`, `Message`, `ToolSpec`, `CallOptions`, `ModelRequest`, the five events (`TextDelta`, `ToolCallEvent`, `UsageReport`, `Completed`, `ErrorEvent`), `ModelTask`, `is_terminal`. Types only.
- `src/mellow/adapters/provider_fake.py` (2.2): `ScriptedChatModel` and script builders (text, truncated, tool call, error, text then error). One script per `stream()` call; counts cancelled and completed streams.
- `src/mellow/adapters/http_model.py` and `src/mellow/adapters/sse.py` (2.3): one httpx-based OpenAI-compatible adapter for Groq, OpenRouter, NVIDIA and the local server, with a line splitter and a stream translator. `Completed` needs a `finish_reason` and `[DONE]`. Failed responses are classified from the status number only.
- `src/mellow/domain/providers/errors.py` (2.4): eleven `ProviderErrorCode` values with one table giving each a fixed retryable flag and safe message; classification by HTTP status and by exception class names.
- `src/mellow/domain/providers/selection.py` (2.5): pure `resolve_chain` and `decide_next` (`TryNext`, `FailFast`, `Exhausted`).
- `src/mellow/domain/providers/layer.py` (2.6): `ProviderLayer`, which streams over the chain, fails over only before any content has been forwarded, and writes one `ModelCallRecord` per attempt to an injected recorder.
- Tests (2.2 to 2.7): `tests/unit/test_chat_model_types.py`, `test_provider_fake.py`, `test_http_model.py`, `test_sse_parser.py`, `test_provider_errors.py`, `test_provider_selection.py`, `test_provider_layer.py`; `tests/property/test_provider_error_safety.py`; `tests/contract/test_chat_model.py` (one suite, run against the fake and the HTTP adapter).
- This session (2.8): `tests/architecture/test_layers.py` changed (the CI fix); `docs/user-testing/m01-cp1-providers.md`, `docs/evidence/m01-cp1-providers.md`, `docs/decisions/0004-ci-defect-in-accepted-checkpoint.md`; dated addenda on the two CP0 records; index rows in `docs/user-testing/README.md`, `docs/evidence/README.md` and `docs/decisions/README.md`.
- Deliberately not built: any wiring from settings to the layer, any trace, any chat command, tools, memory.
**Tests run:**
| Command | Result |
| --- | --- |
| `.\.venv\Scripts\mellow-verify.exe` | `local`: exit 0; architecture PASS (`Contracts: 5 kept, 0 broken.`), tests PASS (`866 passed, 2 skipped in 11.50s`), evaluation NOT AVAILABLE |
| `.\.venv\Scripts\mellow-verify.exe --strict` | `local`: exit 1; evaluation FAIL (unavailable counts as failure) |
| `.\.venv\Scripts\python.exe -m pytest -q` | `mock`/`local`: `866 passed, 2 skipped in 12.64s` (778 unit, 3 property, 79 contract + 2 skipped, 6 architecture) |
| `.\.venv\Scripts\python.exe -m pytest tests/contract -v -rs` | `mock`: `79 passed, 2 skipped`; `fake` 39 passed, `http` 37 passed + 2 skipped, 3 HTTP-only timeout checks |
| `.\.venv\Scripts\lint-imports.exe` | `local`: exit 0, `5 kept, 0 broken.` |
| Probe `import mellow.adapters.http_model` in `domain/providers`, then lint, delete, lint | `local`: exit 1, `3 kept, 2 broken` (Rules 2 and 3 both forbid it); after deleting, `5 kept, 0 broken.` |
| Suite with `PYTHONIOENCODING=cp1252`, `PYTHONUTF8=0`, output to a file | `local`: `866 passed, 2 skipped in 9.08s` |
| Old CP0 suite under the system-Python layout (base interpreter, no venv) | `local`: `4 failed, 860 passed, 2 skipped`; all 4 in `tests/architecture/test_layers.py` |
| New suite under the same layout | `local`: `866 passed, 2 skipped in 11.75s` |
| Guide snippets T2 to T7 extracted from the guide and run | `mock` (T3, T4, T5), `local` (T6, T7 stub run): output matched the guide's Expect text |
**Evaluation:** not run. The harness is m01 tasks 7.1â€“7.6; the stage reports NOT AVAILABLE.
**Bugs found:**
- **CP0 CI failure (real).** GitHub Actions `verify`, run `47497360718`, commit `0b7c922`: failure on Python 3.12 and 3.13, `Verify` step exit 1 after about 5 seconds. The log could not be read. The suspected cause, reproduced here: `tests/architecture/test_layers.py` built the path `Path(sys.executable).parent / "lint-imports.exe"`, which exists only inside a virtualenv. Under a system-Python layout the 4 architecture tests fail with `FileNotFoundError`. Found by auditing the tests after the failure report, and reproduced by running the old suite with the base interpreter. Fix: build `[sys.executable, "-c", "from importlinter.cli import lint_imports_command; lint_imports_command()", "--config", "pyproject.toml"]`, as `mellow.verify` already did. The existence test became "the interpreter can import `importlinter.cli`". Two regression tests were added and fail (`2 failed, 4 passed`) when the old builder is substituted. While fixing it a helper `_run` was found to overwrite `PYTHONPATH` instead of extending it; it now prepends. **Confirmed:** the defect and the fix locally. **Inferred:** that this is what failed on GitHub. **Not verified:** any GitHub run. The cp1252 hypothesis was tested and not supported.
- The CP0 evidence had listed the workflow as "never run on GitHub". CP0 was accepted on local verification; the workflow failed on its first run. This is recorded as an addendum, not by editing the earlier text.
- Observed while documenting: the HTTP adapter yields `ErrorEvent(code='unknown')` for a `302` reply (mock transport), although the contract test's docstring says `unknown` is not reachable through HTTP. The contract suite therefore skips an `unknown` case that the adapter can produce. Not fixed in this task; listed in the evidence record.
- Observed from the code: after a normal `Completed` through `ProviderLayer`, the fake model reports `cancelled_streams 1`, `completed_streams 0`, because the layer closes the upstream stream after the final event. Real, harmless, and recorded as a limitation; the `ModelCallRecord` outcome is `completed`.
- Observed from the code: `OSError` is in the connection class names, so any `OSError` in the adapter's request path is classed `connection` and is retryable.
- Observed from the code: one defensive branch in `ProviderError.__post_init__` is unreachable by design (`pragma: no cover`). No other unreachable branch was identified by this session.
- No property-test counterexample or seed was produced in this session.
**Decisions:** [0004](../decisions/0004-ci-defect-in-accepted-checkpoint.md): a CI defect in an accepted, pushed checkpoint is fixed forward in the next checkpoint's uncommitted tree with a dated addendum, not by an early push or by rewriting history. The Owner's recorded CP0 answers and verdict were not changed.
**Assumptions still unverified:**
- The CP0 CI failure is caused by the interpreter-layout defect and the fix turns CI green. Unverified until a push is approved and a GitHub run is green.
- Python 3.12 and 3.13 run the code. Not run anywhere.
- The three hosted base URLs (Groq, OpenRouter, NVIDIA) are right. Written from memory.
- Real providers send `[DONE]`, a non-null `finish_reason` before it, and a final usage chunk when asked. Only a hand-written stub stream was parsed.
- No result in this entry is `live`.
**Known limitations:**
- No chat, trace, tool, memory or evaluation scoring. The layer is not wired to settings; `MELLOW_CHAT_MODELS` is read and unused.
- The contract suite exercises the HTTP adapter through `httpx.MockTransport`, not a socket (task 2.7 says "local stub server").
- Fallback only before content is forwarded; an unrecognised error is fatal.
- CP1 exists only in the working tree until the Owner tests and accepts it.
**Commit:** none yet: pending Owner test. HEAD is `0b7c922` on `milestone/m01-brain` (the CP0 commit). Pushed: no.


## 2026-12-05: Task 2.8 reopened, Python 3.12 CI failure in pushed CP1 commit 142f453

**What happened:** the Owner pasted the log for run 47504777738, job `verify (3.12)`: `2 failed, 864 passed, 2 skipped`; 3.13 passed. Both failures were `TypeError: super(type, obj): obj must be an instance or subtype of type`, raised when a test assigned a name that is not a field on a `@dataclass(frozen=True, slots=True)` instance: `test_error_event_has_only_safe_fields` and `test_results_are_frozen`.
**Cause:** CONFIRMED: those two tests, that message, and the common factor. INFERRED, not run on 3.12: on CPython 3.12 the generated frozen `__setattr__` still refers to the pre-slots class, so a non-field assignment raises `TypeError` where 3.13+ raises `AttributeError`. The local 3.14.7 `dataclasses.py` rewrites that class reference after slotting, which is consistent with the inference but is the 3.14 source. Product code is judged correct (the attribute is rejected and not set); the tests pinned an exception type that differs by version.
**Fix:** tests only. The two tests now expect `(AttributeError, TypeError)` for a non-field name and assert the attribute is not set; `test_results_are_frozen` mutates a real field and expects `FrozenInstanceError`. Added `tests/unit/test_dataclass_cross_version.py` (7 types, 3 checks each, 21 tests). The audit found no other version-dependent assertion and no `src/` code that depends on the exception type.
**Verified locally (Python 3.14.7 only):** `mellow-verify` exit 0, `887 passed, 2 skipped`; `lint-imports` 5 kept, 0 broken; secret-scan test passes. `ruff` and `mypy` are not installed here and were not run.
**Not verified:** any run on Python 3.12 (not installed here, and none was installed). The new suite cannot fail on 3.14 for the old assertion style. Only the next CI run on 3.12 and 3.13 proves the fix.
**Decisions:** [0006](../decisions/0006-oldest-python-runs-only-in-ci.md).
**Commit:** none. HEAD is `142f453`. Pushed: no.

## 2026-12-05 â€” CP2 (m01 tasks 3.1â€“3.7) â€” Trace schema, redaction, SQLite store, live bus, replay

**Session goal:** Close the CP2 gate for the trace layer and hand it to the Owner uncommitted, with a short review guide (Decision 0005).
**Tasks attempted:** 3.1, 3.2, 3.3, 3.4, 3.5, 3.6 (built earlier by sub-agents, uncommitted) and 3.7 (the CP2 gate, this session). 3.7's text ends "Commit ... and push"; Decision 0003 overrides it and neither was done.
**What was built:**
- `src/mellow/domain/trace/events.py` (3.1): `TraceEvent`, nine `EventKind` values, a per-kind schema table (`EVENT_SCHEMAS`) with closed field types (int, number, bool, identifier, code, enum, identifier list, and one bounded JSON object for tool arguments), `make_event` returning a `Result`, `model_call_data`, JSON round trip with `TRACE_SCHEMA_VERSION = 1`, caps on size (8 KiB per event, 2 KiB for arguments) and depth (6).
- `src/mellow/domain/trace/redaction.py` (3.2): `Redactor`, a pure guard that removes configured secrets (plain, URL-quoted, JSON-escaped), credential-shaped patterns, authorization headers and raw provider bodies, with bounds on depth and size.
- `src/mellow/domain/trace/store.py` (3.3, Decision 0008): the `TraceStore` protocol, `TraceSummary`, typed errors and stable codes. It sits in `domain` because it is written in terms of `TraceEvent`.
- `src/mellow/adapters/sqlite_trace_store.py` (3.3): `SqliteTraceStore` with WAL, foreign keys, `BEGIN IMMEDIATE` writes, versioned forward-only migrations, an online-backup copy before migrating an existing database, downgrade protection, and typed errors that carry no SQL, path or event data. Tables `traces`, `trace_events`, `builds`, `eval_runs`, `eval_group_results` (the last three have no API yet).
- `src/mellow/domain/trace/bus.py` and `emitter.py` (3.4): `TraceBus` (bounded, drop-oldest, non-blocking, thread-safe publish), `TraceEmitter` and `RequestTrace` (number, redact, validate, persist, publish; fail closed on an invalid event; a store failure still publishes), `trace_scope` over a `ContextVar`, and `ContextTraceRecorder` that turns each provider-layer attempt into a `model.call` event.
- `src/mellow/domain/trace/replay.py` (3.5): `replay_trace` with gap and terminal-event facts, `latest_trace_id`, `replay_equals`.
- Tests: `tests/unit/test_trace_events.py`, `test_trace_redaction.py`, `test_sqlite_trace_store.py`, `test_trace_bus.py`, `test_trace_emitter.py`, `test_trace_replay.py`; `tests/property/test_trace_redaction_properties.py`; `tests/contract/test_trace_store.py`; `tests/integration/test_trace_pipeline.py` and `test_trace_flow.py` (3.6). `tests/unit/test_dataclass_cross_version.py` was changed (7 lines) to add the trace event to its frozen-type list.
- Decision Records `0007` and `0008`, and their index rows.
- This session (3.7): `docs/user-testing/m01-cp2-trace.md`, `docs/evidence/m01-cp2-trace.md`, this entry, CP2 rows in `docs/user-testing/README.md` and `docs/evidence/README.md`, and the date fix in 0007 and its index row.
- Deliberately not built: the Trace terminal, the Core Service, any wiring from settings to the store, the reasoning loop, any purge or delete, an API for the `builds` and `eval_*` tables.
**Tests run:**
| Command | Result |
| --- | --- |
| `.\.venv\Scripts\mellow-verify.exe` | `local`: exit 0; architecture PASS (`Contracts: 5 kept, 0 broken.`), tests PASS (`1234 passed, 2 skipped in 11.19s`), evaluation NOT AVAILABLE |
| `.\.venv\Scripts\mellow-verify.exe --strict` | `local`: exit 1; evaluation FAIL (unavailable counts as failure); tests `1234 passed, 2 skipped in 10.48s` |
| `.\.venv\Scripts\python.exe -m pytest -q` | `mock`/`local`: `1234 passed, 2 skipped in 10.29s` (1093 unit, 4 property, 117 contract + 2 skipped, 14 integration, 6 architecture) |
| `.\.venv\Scripts\lint-imports.exe` | `local`: exit 0, `5 kept, 0 broken.` |
| The four trace test files (bus, emitter, pipeline, flow) three times in a row | `local`: `69 passed in 0.84s` each time |
| Suite with `PYTHONIOENCODING=cp1252`, output to a file | `local`: `1234 passed, 2 skipped in 10.22s` |
| Probe `import mellow.adapters.sqlite_trace_store` in `domain/trace`, lint, delete, lint | `local`: exit 1, `3 kept, 2 broken` (Rules 2 and 3); after deleting, `5 kept, 0 broken.` |
| Probe `import mellow.domain.trace.events` in `ports`, lint, delete, lint | `local`: exit 1, `4 kept, 1 broken` (Rule 1); after deleting, `5 kept, 0 broken.` |
| `tests/unit/test_no_secrets_tracked.py` | `local`: `20 passed in 0.24s` |
| `scripts/guard.py`, three cases | `local`: fake key content exit 2; `.env` path exit 2; normal source write exit 0 |
| Privacy check with a planted fake sentence, real emitter, redactor and store (throwaway script, not committed) | `local`: sentence with spaces refused in 94 of 94 attempts, nothing in the files; hyphenated words accepted by 14 of 40 identifier or code fields; the sentence accepted in all 3 forms inside `tool.invoked.arguments` and stored as written |
**Evaluation:** not run. The harness is m01 tasks 7.1â€“7.6; the stage reports NOT AVAILABLE.
**Bugs found:** real ones only.
- **Decision 0007 carried the wrong date.** It said `2026-12-06`; the session date is 2026-12-05 (0008 was right). Found at the gate by comparing the two records. Fixed in 0007 and in its index row.
- **Port location (found while building task 3.3).** The trace store interface is written in terms of `TraceEvent` (a domain type), and the layer rule does not allow `ports` to import `domain`, so the planned `ports/trace_store.py` could not be written without a duplicate event type. Resolved by Decision 0008: the interface lives in `domain/trace/store.py`. All five rules stay kept. Reported from the earlier task, not re-derived this session.
- **A test that does not reach the path it is named for.** `test_publish_after_the_consumer_loop_has_closed_does_not_raise` passes, but after `asyncio.run` returns the consumer's waiter has already been cleared by the shutdown cancellation, so the closed-loop branch in `bus._wake` is not run. A hand script on 3.14.7 reached it and it behaved as designed. Not fixed (no failing behaviour, and this task changes no test file); listed for a later test task.
- **Decision 0007's wording is stronger than the schema.** The privacy check showed that hyphenated words pass in 14 identifier or code fields and that `tool.invoked.arguments` takes any bounded JSON, including a sentence. 0007 was not edited beyond its date. Reported to the Owner as Q1 in the guide.
- **Test corrections reported by the building agents.** The sub-agents that built tasks 3.1 to 3.6 reported correcting some of their own tests while building. Their reports were not part of this session's input, so none is itemised here, and none is invented. The final state of those tests is what the gate ran.
- No property-test counterexample or seed was produced. No test failed in any gate run this session.
**Decisions:** [0007](../decisions/0007-trace-records-shape-not-conversation-text.md): the trace records the shape of a request, not conversation text; no event kind has a free-text field. [0008](../decisions/0008-trace-store-port-location.md): the Trace Store interface lives in `domain/trace/store.py`. No Decision 0009: nothing from this gate called for a new process rule. Planning note: the wave graph in `tasks.md` groups 3.6 (wave 7) with tasks from later checkpoints (`4.6`, `5.2`, `8.x`), so the task tool did not list 3.6 as ready though its dependencies were met (reported by the orchestrator; not observed here). Tasks were started by their real dependencies. The wave graph is advisory and imprecise; `tasks.md` was not edited.
**Assumptions still unverified:**
- The new code runs on Python 3.12 and 3.13. Only a reading was done; the CI run is the check and has not happened. In particular: `Path.as_uri()` of a runner temp path in the read-only SQLite URI of `test_trace_flow.py`, the bundled SQLite version on the runners, `asyncio.wait_for` and task scheduling order on 3.12.
- Redaction patterns cover the key shapes real providers use. Only the eight shapes in the repository scan and a few header shapes are covered.
- `synchronous = NORMAL` in WAL mode is acceptable for a diagnostic trace (a design choice, not measured).
- No result in this entry is `live`.
**Known limitations:**
- Conversation text can reach the trace through tool arguments (for example a search query), because requirement 8.7 asks for validated arguments; redaction removes secrets, not ordinary words. Hyphenated words also pass in identifier and code fields.
- Nothing emits into the trace except tests; no Trace terminal, no reasoning loop, no wiring.
- No delete or purge; append-only by API.
- Only Python 3.14.7 was run locally. CI has not run on this code.
- CP2 exists only in the working tree until the Owner reviews it and the commit is made. The working tree also carries an uncommitted, documentation-only change from before CP2: "Addendum 3: CI green on Python 3.12 and 3.13" appended to `docs/evidence/m01-cp1-providers.md`. It will be committed with CP2.
- Observed, not changed: the CP1 row of the Records table in `docs/evidence/README.md` still says the 3.12 fix is "pending a push and a green CI run", although Addendum 3 of that record reports the green run.
**Commit:** none yet: pending Owner verdict. HEAD is `18b414a` on `milestone/m01-brain`. Pushed: no.

## 2026-12-05 â€” CP3 (m01 task 4.8) â€” Capability manifest and health

**Session goal:** Run the CP3 checkpoint gate for the registry, generated capability manifest, status and screen-stub tools, health monitor, and queries, then leave the result uncommitted for Owner review.

**Tasks attempted:** 4.8, with tasks 4.1â€“4.7 already present and uncommitted. No task text or `tasks.meta.json` content was intentionally edited; the task tool's existing status changes remain in the working tree.

**What was built:** The CP3 source and tests were already present: `ports/tool.py`, `ports/health.py`, `domain/tooling/registry.py`, `domain/self_model/manifest.py`, `domain/health/monitor.py`, `features/capability_status`, `features/screen_stub`, `application/queries.py`, and seven focused unit-test files. This session added `docs/user-testing/m01-cp3-capabilities.md`, `docs/evidence/m01-cp3-capabilities.md`, this journal entry, and CP3 index rows. CP3 has no UI or model call yet; capability status is exercised only by tests.

**Tests run:**

| Command | Result |
| --- | --- |
| `\.\.venv\Scripts\mellow-verify.exe` | **local:** exit 0; architecture PASS; `1304 passed, 2 skipped in 13.92s`; evaluation NOT AVAILABLE |
| `\.\.venv\Scripts\mellow-verify.exe --strict` | **local:** exit 1; architecture and tests PASS; evaluation FAIL only because task 7.6 has not built the harness |
| `\.\.venv\Scripts\python.exe -m pytest -q` | **local:** exit 0; `1304 passed, 2 skipped in 15.05s` |
| `\.\.venv\Scripts\lint-imports.exe` | **local:** exit 0; `5 kept, 0 broken` after probe cleanup |
| CP3 focused tests, run three times | **local/mock:** `70 passed` each time: 0.38s, 0.48s, 0.48s |
| Domain adapter probe, then removal | **local:** expected Rule 2 and Rule 3 broken; clean rerun `5 kept, 0 broken` |
| Ports-to-domain probe, then removal | **local:** expected Rule 1 broken; clean rerun `5 kept, 0 broken` |
| Eight-pattern scan | **local:** 22 changed/untracked files, 8 patterns, 0 hits |
| Guard fake-key, `.env`, normal source cases | **local:** exits 2, 2, and 0 respectively |

**Evaluation:** Not run. `mellow-verify` reports the evaluation stage NOT AVAILABLE until m01 tasks 7.1â€“7.6. No acceptance claim is made.

**Bugs found:** None. No test failed and no production source or test change was needed. No property test ran, so there is no seed or counterexample. The filesystem `.env` exists, but it was not read or printed; `git check-ignore` passed and `git status` reported zero `.env` lines.

**Decisions:** No new Decision Record. Decision 0005 governs this short review guide because CP3 has no user-facing behavior. Decision 0003 keeps CP3 uncommitted until the Owner's verdict. Decision 0006 was applied: Python 3.14.7 was the only local interpreter, and 3.12/3.13 are an audit-only risk until CI. CP2's known trace limitation (ordinary text may enter bounded tool arguments and some hyphenated identifier fields) remains unchanged; CP2's two HTTP contract skips remain unchanged.

**Assumptions still unverified:** Python 3.12 and 3.13 execution, the next GitHub CI run, the evaluation harness, live-provider behavior, and any reasoning-loop consumption of the manifest. None of these is claimed by CP3.

**Known limitations:** The manifest and health monitor are not wired into a Core Service or reasoning loop. The screen capability is registered but unavailable and performs no capture. No UI exists. The evaluation harness is unavailable. Only Python 3.14.7 ran locally. CP3 changes remain uncommitted.

**Commit:** none; pending Owner review. HEAD is `d80ed92` on `milestone/m01-brain`. Pushed: no.

## 2026-12-06 ? CP3 user review ? Capability meaning accepted

**Owner verdict:** Accept.

The Owner clarified that Mellow must not repeat the old blind-chatbot behavior: ?I cannot see your screen; tell me what is there.? The Capability Manifest must distinguish a capability that does not exist, one that is registered but unavailable, and one that is available. The names `capability_status` and `screen_observation` were accepted.

The Owner accepted the recommendation to retain maximum useful structured health data internally while showing only relevant details in normal chat. Future structured details include provider/model, availability, reason, last check, latency, fallback, trace store, tool registry, token usage and persistence state as those systems become available. Full diagnostics belong in the Trace Interface and Dashboard.

## 2026-12-05 â€” CP4 (m01 task 5.7) â€” Single reasoning loop and context

**Session goal:** Run the CP4 checkpoint gate for time context, bounded context assembly, the single native tool-calling reasoning loop and trace wiring, then leave the result uncommitted for Owner review.

**Tasks attempted:** 5.7, with tasks 5.1â€“5.6 already present and uncommitted. The task tool's existing status changes remain in the working tree; `tasks.md` and `tasks.meta.json` were not edited by this session.

**What was built:** The CP4 source and tests were already present: `domain/time_context.py`, `application/context_assembler.py`, `application/reasoning_loop.py`, `tests/unit/test_time_context.py`, `tests/unit/test_context_assembler.py`, `tests/unit/test_reasoning_loop.py`, `tests/integration/test_reasoning_trace.py`, `tests/integration/test_reasoning_loop.py` and `tests/integration/test_routing_paraphrases.py`. This session added `docs/user-testing/m01-cp4-reasoning.md`, `docs/evidence/m01-cp4-reasoning.md`, this journal entry and CP4 index rows. CP4 has no UI or live model yet; routing tests use scripted fakes.

**Tests run:**

| Command | Result |
| --- | --- |
| `.\\.venv\\Scripts\\mellow-verify.exe` | **local/mock:** exit 0; architecture PASS; `1346 passed, 2 skipped in 16.80s`; evaluation NOT AVAILABLE |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | **local/mock:** exit 1; architecture and tests PASS; evaluation FAIL only because task 7.6 is unavailable |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | **local/mock:** exit 0; `1346 passed, 2 skipped in 17.68s` |
| `.\\.venv\\Scripts\\lint-imports.exe` | **local:** exit 0; `5 kept, 0 broken` after probe cleanup |
| CP4 focused tests, run 1 | **local/mock:** `42 passed in 0.83s` |
| CP4 focused tests, run 2 | **local/mock:** `42 passed in 0.82s` |
| CP4 focused tests, run 3 | **local/mock:** `42 passed in 0.69s` |
| Full suite with `PYTHONIOENCODING=cp1252` | **local/mock:** `1346 passed, 2 skipped in 14.38s` |
| `tests/unit/test_no_secrets_tracked.py` | **local:** `20 passed in 0.69s` |
| Eight-pattern scan | **local:** 13 changed/untracked files, 8 patterns, 0 hits |
| Guard fake key, `.env`, ordinary source | **local:** exits 2, 2 and 0 |

**Architecture probes:** A temporary application probe importing `mellow.adapters.http_model` broke Rule 3 as expected (`4 kept, 1 broken`), was removed, and the clean rerun returned `5 kept, 0 broken`. The requested temporary interface probe importing `mellow.domain.tooling.registry` did **not** break Rule 1 under the current layers contract; lint stayed `5 kept, 0 broken`. It was removed and the clean rerun again reported `5 kept, 0 broken`. No production or test change was made to alter this contract during CP4; the mismatch is recorded in the evidence and guide.

**Evaluation:** Not run. `mellow-verify` reports the evaluation stage NOT AVAILABLE until m01 tasks 7.1â€“7.6. No scenario score, baseline or acceptance claim exists.

**Bugs found:** No failing product or test defect. One gate deviation was found: the specified interfaces-to-domain negative probe did not fail Rule 1 with the existing import-linter configuration. This is an architecture enforcement observation, not silently marked as a pass. No property test ran, so there is no seed or counterexample. The repository secret test passed, the changed-file scan had zero hits, and the trace tests confirmed fictional prompt/reply bodies are absent from trace representations; bounded tool arguments remain the CP2 limitation.

**Decisions:** No new Decision Record. Decision 0005 governs this short review guide because CP4 has no user-facing behavior. Decision 0003 keeps CP4 uncommitted until the Owner's verdict. Decision 0006 was applied: only Python 3.14.7 ran locally; 3.12/3.13 are CI-only targets. Decisions 0007 and 0008 remain applicable to shape-only trace data and Trace Store placement.

**Assumptions still unverified:** Python 3.12 and 3.13 execution, the next GitHub CI run (CP3 CI was not checked in this session), the evaluation harness, hosted-provider behavior, live model routing quality, and all future UI behavior. None is claimed by CP4.

**Known limitations:** The screen capability is registered but unavailable and performs no capture. There is no UI, Core API, Trace terminal or real model yet. Evaluation is unavailable. Trace tool arguments may contain ordinary query text. Only Python 3.14.7 ran locally. CP4 changes remain uncommitted and pending Owner review.

**Commit:** none; pending Owner verdict. HEAD is `246feee` on `milestone/m01-brain`. Pushed: no.

## 2026-12-06 â€” CP4 gate remediation â€” Enforce the interfaces-to-domain boundary

**Session goal:** Remediate the CP4 gate finding that the existing Rule 1 layers contract allowed a direct `interfaces -> domain` import, without changing product source or starting CP5.

**Tasks attempted:** CP4 gate remediation only. CP5 and later tasks were not started. `tasks.md` and `tasks.meta.json` were not edited.

**What was built:**

- `pyproject.toml` â€” added the minimal forbidden import-linter contract `Rule 1a: interfaces do not import domain directly`, while preserving the valid layer tree.
- `tests/architecture/test_layers.py` â€” expanded `RULE_NAMES` to six contracts and added a direct interfaces-to-domain import to the throwaway violating package. The focused architecture suite now has six tests passing.
- `docs/evidence/m01-cp4-reasoning.md` â€” corrected the old gap, recorded the real failing probe and clean six-contract result.
- This journal entry â€” records the architecture-only remediation and verification output.
- No Mellow, Mellow-Gyrlick, hauntproof or `.env` files were modified. No temporary probe remains.

**Tests run:**

| Command | Result |
| --- | --- |
| `.\\.venv\\Scripts\\python.exe -m pytest tests\\architecture\\test_layers.py -q` | `6 passed in 2.68s` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | `1346 passed, 2 skipped in 12.14s` |
| `.\\.venv\\Scripts\\python.exe -c "from importlinter.cli import lint_imports_command; lint_imports_command()" --config pyproject.toml` | exit 0; `Analyzed 48 files, 101 dependencies`; `Contracts: 6 kept, 0 broken.` |
| `.\\.venv\\Scripts\\mellow-verify.exe` | exit 0; architecture PASS with `6 kept, 0 broken`; tests PASS: `1346 passed, 2 skipped in 11.86s`; evaluation NOT AVAILABLE because m01 task 7.6 is not built |

**Architecture regression probe:** The old direct interface probe had exited 0 with Rule 1 KEPT and `5 kept, 0 broken`. After the fix, a temporary `src/mellow/interfaces/_probe.py` containing `import mellow.domain.tooling.registry` exited 1, reported `Rule 1a: interfaces do not import domain directly BROKEN`, and reported `Contracts: 5 kept, 1 broken`. After deletion, the rerun exited 0 with all six contracts KEPT and `Contracts: 6 kept, 0 broken.`

**Bugs found:** The CP4 gate finding was real: the layers contract did not reject skipped layers. The smallest safe fix was an explicit forbidden contract rather than a product-code change or a broader refactor. The regression fixture now proves the contract detects the violation.

**Decisions:** No new Decision Record. The existing architecture rule in `.kiro/steering/architecture.md` is now enforced by the named Rule 1a contract. CP4 remains uncommitted pending Owner review, per Decision 0003. No Owner answers or verdict were filled in.

**Known limitations:** Evaluation remains unavailable until m01 task 7.6. Only Python 3.14.7 was run locally; Python 3.12/3.13 remain CI targets. No CP5 or later task was started.

**Commit:** none; CP4 remains uncommitted pending Owner review. Pushed: no.

## 2026-12-06 ? CP4 user review ? Reasoning behavior accepted

**Owner verdict:** Accept.

The Owner accepted one reasoning path for every wording, including screen questions, and accepted the distinction between nonexistent, registered-but-unavailable and available capabilities. For the future Trace terminal, the Owner chose E: show all useful structured information while emphasizing errors, fallbacks, tool calls, latency and token usage.

## 2026-12-05 â€” CP5 (m01 task 6.6) â€” API and terminal seam gate

**Session goal:** Run the CP5 gate, verify the new API/CLI/launcher seams, record the honest production wiring limitation, and hand the checkpoint to the Owner uncommitted.

**Tasks attempted:** 6.6 only. Tasks 6.1â€“6.5 were present in the uncommitted working tree before this session. No CP6 or task 7.1 work was started.

**What was built:**

- `docs/user-testing/m01-cp5-terminals.md` â€” first hands-on CP5 guide, explicitly describing the tested seam and the missing real Core Service/client wiring. It asks the Owner about stream/trace clarity, the usefulness of two terminals, and structured trace emphasis. The answer and verdict tables are empty.
- `docs/evidence/m01-cp5-terminals.md` â€” exact CP5 commands, results, matrix status, security checks, architecture probes, manual observation, and limitations. It labels results local or mock and leaves Owner answers empty.
- This journal entry and the CP5 rows in the user-testing and evidence indexes.

The implementation itself was not changed by task 6.6. The existing CP5 source and tests remain uncommitted. The temporary architecture probes were removed after each negative check.

**Tests run:**

| Command | Result |
| --- | --- |
| `& '.\\.venv\\Scripts\\mellow-verify.exe'` | local: exit 0; architecture `6 kept, 0 broken`; `1386 passed, 2 skipped`; evaluation NOT AVAILABLE |
| `& '.\\.venv\\Scripts\\mellow-verify.exe' --strict` | local: exit 1 only because evaluation is unavailable; architecture and tests passed (`1386 passed, 2 skipped`) |
| `& '.\\.venv\\Scripts\\python.exe' -m pytest -q` | local/mock: `1386 passed, 2 skipped` |
| CP5 focused tests, three runs | local/mock: `40 passed` each run |
| `$env:PYTHONIOENCODING='cp1252'; & '.\\.venv\\Scripts\\python.exe' -m pytest -q` | local/mock: `1386 passed, 2 skipped` |
| CP5 focused tests under `mellow312` | local/mock: `40 passed` |
| CP5 focused tests under `mellow313` | local/mock: `40 passed` |
| `& '.\\.venv\\Scripts\\lint-imports.exe'` | local: `6 kept, 0 broken` after cleanup |
| Interface-to-domain temporary probe | local: exit 1; Rule 1a broken as intended; removed |
| Application-to-adapter temporary probe | local: exit 1; Rule 3 broken as intended; removed |
| `tests/unit/test_no_secrets_tracked.py` | local: `20 passed` |
| Eight-pattern scan | local: `160` files, `8` patterns, `0` hits |
| Guard cases | local: fake key exit 2, `.env` path exit 2, ordinary source exit 0 |
| CP5 launcher ordering smoke | local/mock: `1 passed, 6 deselected` |
| Safe user-facing commands | local: `mellow --help` exit 0; `mellow-trace` exit 0 with `Trace client is not configured; use the Mellow launcher.` |

**Evaluation:** NOT AVAILABLE. The Evaluation Harness is not built until task group 7. Strict mode fails only for that unavailable stage. No score, baseline, or report card was produced.

**Bugs found:** No CP5 test or product failure. The manual smoke confirmed a known wiring gap rather than a defect in the tested seam: `mellow.bootstrap.wiring:app` is absent and `cli_chat.main` defers concrete client wiring. A real two-terminal conversation therefore was not run or claimed. The existing Starlette/httpx deprecation warning appeared in the tests.

**Decisions:** No new Decision Record was needed. Decision 0003 keeps CP5 uncommitted until Owner review. Decision 0005 requires an observable guide here, but also requires the guide to say plainly when the user-facing flow is not connected. Decision 0007 keeps ordinary prompt/reply text out of the main trace.

**Assumptions still unverified:** The intended production Core Service bootstrap and authenticated terminal clients still need to be connected. No live provider behavior, hosted routing quality, or CI result for this uncommitted tree was observed.

**Known limitations:** CP5 demonstrates tested local/mock API, rendering, authentication, trace, cancellation, and launcher ordering seams, not a real two-terminal conversation. Evaluation is unavailable. Full suites were not run under Python 3.12/3.13; only the focused CP5 suite was run there. CP5 remains agent-verified/uncommitted and awaits the Owner's review.

**Commit:** none; pending Owner test. HEAD is `ac8992e` on `milestone/m01-brain`. Pushed: no.

## 2026-12-05 â€” CP5 task 6.6 re-run â€” Recover Core Service wiring and re-gate terminals

**Session goal:** Re-run the CP5 checkpoint after wiring recovery, verify the real local scripted Core Service path, and leave the checkpoint agent-verified and uncommitted for Owner review.

**Tasks attempted:** 6.6. Tasks 6.1â€“6.5 and the recovery changes were already present in the working tree. This session did not edit `tasks.md` or `tasks.meta.json`.

**What was built:** The recovery state now includes `src/mellow/bootstrap/wiring.py`, the authenticated API, Chat and Trace clients, launcher readiness/order/lock behavior, focused tests, and CP5 documentation. This session updated `docs/user-testing/m01-cp5-terminals.md`, `docs/evidence/m01-cp5-terminals.md`, `docs/evidence/README.md`, and this journal. No source implementation change was needed during the gate. The guide now states that scripted local API chat and trace replay are genuinely available, while Windows terminal spawning and live providers remain unverified.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `.\\.venv\\Scripts\\mellow-verify.exe` | local | exit 0; architecture PASS with 6 kept/0 broken; tests `1390 passed, 2 skipped, 1 warning in 10.82s`; evaluation NOT AVAILABLE |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | local | exit 1; architecture and tests PASS with `1390 passed, 2 skipped, 1 warning in 12.33s`; strict failed only because evaluation is unavailable |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | local | `1390 passed, 2 skipped, 1 warning in 15.02s` |
| `.\\.venv\\Scripts\\lint-imports.exe` | local | `54 files, 132 dependencies; 6 kept, 0 broken` after probe cleanup |
| `.\\.venv\\Scripts\\python.exe -m pytest tests\\unit\\test_no_secrets_tracked.py -q` | local | `20 passed in 0.47s` |
| CP5 focused suite, Python 3.12 external environment, three runs | local/mock | `44 passed` each run; `4.57s`, `2.08s`, `1.74s`; one Starlette deprecation warning each |
| CP5 focused suite, Python 3.13 external environment, three runs | local/mock | `44 passed` each run; `4.24s`, `1.70s`, `1.94s`; one Starlette deprecation warning each |
| Authenticated scripted Core Service ASGI smoke | mock/local | `/health` 200, `/manifest` 200, `/chat` 200; NDJSON kinds `text.delta`, `completed`; replay returned `input.received`, `context.assembled`, `reply.delta`, `model.call`, `reply.completed`; same trace id confirmed |
| Production no-provider and launcher fake probe | local | `no_chat_provider`; no store created; launch order `core`, `ready`, `mellow.interfaces.cli_chat`, `mellow.interfaces.cli_trace`; second launch `already_running` |
| Interfaces-to-domain architecture probe, delete, clean rerun | local | expected Rule 1a failure, then clean `6 kept, 0 broken` |
| Application-to-adapters architecture probe, delete, clean rerun | local | expected Rule 3 failure, then clean `6 kept, 0 broken` |
| `git check-ignore -v .env` | local | `.gitignore:2:.env .env` |

**Evaluation:** Not available. The harness is not built until tasks 7.1â€“7.6. Strict verification fails only for this unavailable stage; no evaluation score or baseline is claimed.

**Bugs found:** No product or test failure. The existing `StarletteDeprecationWarning` appeared in each relevant run. The attempted `scripts/guard.py --help` invocation reads stdin by design and was interrupted; the secret test and `.env` ignore check passed. No property test ran, so there is no seed or counterexample.

**Decisions:** No new decision record. The existing CP5 WebSocket client decision (0009) remains applicable. The Owner's commit/push rule remains in force. Actual Windows terminal creation is not claimed from fake opener tests.

**Assumptions still unverified:** GitHub Actions on `windows-latest` was audited but not run in this session. Hosted provider behavior, live model routing, and live token/latency measurements are unverified. The scripted result is mock/local only.

**Known limitations:** The scripted response is `[mock scripted reply]`; no model is called. The replay proves same-trace identity and structured event kinds, but this session used replay rather than a headless real Windows Trace terminal. Screen observation remains registered but unavailable. Evaluation, durable memory, vision, Dashboard, avatar, voice and external actions remain outside CP5. The working tree remains uncommitted and includes pre-existing task metadata changes that this session did not edit.

**Commit:** none. HEAD is `ac8992e` on `milestone/m01-brain`. Pushed: no. Status: agent-verified/uncommitted, pending Owner review.

## 2026-12-05 â€” CP5 task 6.6 rerun â€” Production wiring recovery checkpoint

**Session goal:** Re-run CP5 task 6.6 after task 6.4 production wiring recovery, using real local Core Service, Chat CLI and Trace CLI processes without committing or pushing.

**Tasks attempted:** 6.6 rerun. Existing task metadata and task text were not edited.

**What was built:** No runtime changes in this rerun. The working tree already contains the recovered `src/mellow/bootstrap/wiring.py`, API, Chat/Trace CLIs, launcher, real subprocess smoke and focused tests. Updated `docs/evidence/m01-cp5-terminals.md`, `docs/user-testing/m01-cp5-terminals.md`, this journal, and the two checkpoint index READMEs. The user guide now states that the real scripted local process path is Core Service â†’ Chat CLI + Trace CLI, while scripted output is mock/local rather than a live model.

**Tests run:**

| Command | Result |
| --- | --- |
| `.\\.venv\\Scripts\\mellow-verify.exe` | **local:** exit 0; 6 architecture contracts kept, 0 broken; `1392 passed, 2 skipped, 1 warning in 16.86s`; evaluation NOT AVAILABLE |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | **local:** exit 1; architecture and tests passed; strict failure only because evaluation is unavailable until task 7.6 |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | **local:** `1392 passed, 2 skipped, 1 warning in 17.91s` |
| `.\\.venv\\Scripts\\lint-imports.exe` | **local:** `54 files, 132 dependencies; 6 kept, 0 broken` |
| CP5 focused suite, project Python 3.14.7, three runs | **local:** `44 passed` each; `1.29s`, `1.26s`, `1.55s`; one Starlette deprecation warning each |
| CP5 focused suite, external Python 3.12.10 | **local:** `44 passed in 1.89s`, one Starlette deprecation warning |
| CP5 focused suite, external Python 3.13.17 | **local:** `44 passed in 1.38s`, one Starlette deprecation warning |
| `tests/integration/test_real_process_smoke.py`, Python 3.14.7 | **mock/local:** `2 passed in 4.68s` |
| `tests/integration/test_real_process_smoke.py`, Python 3.12.10 | **mock/local:** `2 passed in 5.88s` |
| `tests/integration/test_real_process_smoke.py`, Python 3.13.17 | **mock/local:** `2 passed in 4.76s` |
| Temporary `interfaces -> domain` and `application -> adapters` probes | **local:** expected import-linter failure; Rule 1a and Rule 3 broken; after deletion `6 kept, 0 broken`; probes cleaned |
| `tests/unit/test_no_secrets_tracked.py -q` | **local:** `20 passed in 0.38s` |
| `git check-ignore -v .env` | **local:** `.gitignore:2:.env .env` |
| Guard fake-secret, `.env` path, ordinary documentation, read-only `hauntproof` cases | **local:** exits `2`, `2`, `0`, `2` respectively |

**Evaluation:** Not run. `mellow-verify` reports evaluation NOT AVAILABLE because the evaluation harness is not built yet (m01 task 7.6). Strict verification fails only for that unavailable stage.

**Bugs found:** None in this rerun. The subprocess smoke confirmed the same trace id in Chat and Trace, child-process cleanup, no remaining store locks/artifacts, and safe production no-provider failure. One existing `StarletteDeprecationWarning` remains. No `.env` contents were accessed or printed, no provider key was used, and no network/live provider was used.

**Decisions:** No new Decision Record. CP5 documentation now makes the local scripted process claim explicit and keeps the visible Windows terminal-rendering claim unverified. Owner hands-on review is directed to Chat clarity, Trace usefulness, cancellation and the two-terminal arrangement.

**Assumptions still unverified:** Visible Windows terminal rendering, live provider behavior, real model routing, GitHub CI execution in this rerun, and evaluation scoring.

**Known limitations:** Scripted output is mock/local, not a live model. Live provider behavior remains unverified. The evaluation harness is unavailable. Screen observation remains a registered unavailable stub. Owner answers and the checkpoint verdict are empty. The working tree remains uncommitted and unpushed.

**Commit:** none. HEAD is `ac8992e` on `milestone/m01-brain`. Pushed: no.

## 2026-12-05 â€” CP5 recovery â€” restore the one-command scripted demo

**Session goal:** Recover the visible local vertical slice without modifying Mellow, Mellow-Gyrlick or hauntproof, and without committing or pushing.

**Tasks attempted:** CP5 task 6.4 recovery and its focused verification. `tasks.md` and `tasks.meta.json` were not edited.

**What was built:** `src/mellow/interfaces/launcher.py` now supports `--demo`, selects an ephemeral loopback port, uses a temporary store, forwards Core output with a `[core]` prefix, reports actionable startup failures, cleans child processes and demo artifacts, and opens Windows terminals directly with `CREATE_NEW_CONSOLE` instead of `cmd.exe start`. `src/mellow/bootstrap/wiring.py` supplies a deterministic labelled scripted response. Chat and Trace startup status identifies scripted demo mode. The CP5 Owner guide now contains only the real one-command user test.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `\.\.venv\Scripts\python.exe -m pytest tests/integration/test_wiring.py tests/integration/test_real_process_smoke.py -q` | local/mock | `6 passed, 1 warning` |
| `\.\.venv\Scripts\mellow.exe --demo` with EOF | local/mock | exit 0; Core readiness and `[core]` forwarding observed; Chat and Trace launch path invoked; cleanup completed |
| `python -m compileall -q src/mellow` | local | passed |

The initial focused test run exposed two expected stale assertions: the old mock response label and the old stdout-only production error. Both tests were updated to the new scripted response and safe stderr error contract.

**Evaluation:** not run. The m01 evaluation harness remains unavailable until its later task group.

**Bugs found:** The launcher previously discarded all Core stdout/stderr, returned exit 0 for some startup failures, used `cmd.exe start` quoting, defaulted the scripted response to an unhelpful mock label, and left the user guide focused on agent/API checks. These were corrected. No real provider, key, `.env` contents, network call or live model was used.

**Assumptions still unverified:** The Owner must judge actual visible Windows terminal rendering, typing into Chat after the launcher opens it, trace readability, and Ctrl+C/close behavior in the visible arrangement. External Python 3.12 and 3.13 recovery smoke was not run in this session.

**Known limitations:** The scripted provider is mock/local and supports the deterministic demo request path, not live model quality. CP5 remains agent-verified and is not accepted.

**Commit:** none. Pushed: no.

## 2026-12-08 â€” CP5 task 6.6 rerun â€” repeated-message recovery verified

**Session goal:** Re-run CP5 task 6.6 after the repeated-message recovery without committing or pushing.

**Tasks attempted:** CP5 task 6.6 only. No task metadata was edited.

**What was built:** No new runtime changes in this rerun. The existing recovery was verified: persistent Chat event-loop/client lifecycle, repeat-last scripted demo responses, per-trace Trace sequence tracking, and safe separation of internal client failures from provider-unavailable failures. The user guide now contains one real user command and observable behavior only.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `.\\.venv\\Scripts\\mellow-verify.exe` | local | exit 0; architecture PASS; `1394 passed, 2 skipped, 1 warning in 24.78s`; evaluation NOT AVAILABLE |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | local | exit 1; architecture/tests PASS; strict failure only because evaluation is unavailable |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | local | `1394 passed, 2 skipped, 1 warning in 27.28s` |
| `.\\.venv\\Scripts\\lint-imports.exe` | local | `54 files, 132 dependencies; 6 kept, 0 broken` |
| CP5 focused suite, project Python 3.14.7, three runs | local | `45 passed` each run; `1.85s`, `2.10s`, `1.91s` |
| CP5 focused suite, external Python 3.12.10 | local | `45 passed, 1 warning in 1.98s` |
| CP5 focused suite, external Python 3.13.17 | local | `45 passed, 1 warning in 1.94s` |
| Real-process smoke, project Python 3.14.7 | mock/local | `2 passed in 7.31s` |
| Real-process smoke, external Python 3.12.10 | mock/local | `2 passed in 7.49s` |
| Real-process smoke, external Python 3.13.17 | mock/local | `2 passed in 7.12s` |
| `.\\.venv\\Scripts\\mellow.exe --demo` with EOF | mock/local | exit 0; Core readiness and terminal launch path observed |
| Architecture probes, then clean lint | local | expected Rule 1a/Rule 3 failure; after cleanup `6 kept, 0 broken` |
| Secret scan, `.env` ignore and guard cases | local | `20 passed`; `.env` ignored; guard exits `2,2,0,2` for fake secret, `.env`, ordinary text, reference path |

**Evaluation:** Not run. `mellow-verify` reports evaluation NOT AVAILABLE because m01 task 7.6 is not built. Strict verification fails only at that unavailable stage.

**Bugs found:** The repeated-message defect's root cause was confirmed from the prior recovery: one `httpx.AsyncClient` was reused across separate `asyncio.run` event loops, the scripted provider had one queued response, and Trace CLI used a global sequence cursor. The fix keeps requests on one event loop, repeats the deterministic scripted response, and tracks sequence numbers per trace ID. The rerun's three-message smoke found no regression: every message produced streamed text and completion, each trace ID was distinct and rendered, and no provider/internal error appeared.

**Decisions:** No new Decision Record. Evidence states that scripted mode is mock/local, actual Windows terminal rendering remains Owner judgment, and live providers are unverified.

**Assumptions still unverified:** Visible Windows terminal rendering, user typing/cancellation feel, live provider behavior, real model routing, evaluation scoring and GitHub CI.

**Known limitations:** The evaluation harness is not built. Screen observation remains unavailable. The smoke is a real local process path with scripted provider behavior, not live-provider qualification. Owner answers and the CP5 verdict remain empty.

**Commit:** none. Pushed: no.

## 2026-12-06 ? CP5 user review ? Local two-terminal flow accepted

**Owner verdict:** Accept with limits.

Chat opened, Trace opened, multiple messages worked, the expected structured events appeared, cancellation was usable and the two-terminal arrangement was fine. Chat clarity and Trace usefulness were not assessable because CP5 uses a scripted mock/local provider. Decision 0010 records the Owner's direction to continue CP6?CP8 automatically and perform the final real Chat review at the end of m01 after live provider qualification.

## 2026-12-08 â€” CP6 task 7.8 â€” Evaluation regression gate

**Session goal:** Run CP6's real offline evaluation/build gate, prove deliberate regression rejection, and leave the checkpoint uncommitted for the deferred final m01 review.

**Tasks attempted:** 7.8 only. Tasks 7.1â€“7.7 were already present in the working tree. `tasks.md` and `tasks.meta.json` were not edited by this session.

**What was built:**

- `docs/evidence/m01-cp6-evaluation.md` records the exact gate results, report card, groups, scenarios, baselines, regression proof, matrix status and limitations.
- `docs/user-testing/m01-cp6-evaluation.md` is a short read-only review guide asking only whether the metrics and regression signal are understandable.
- The CP6 rows in the evidence and user-testing indexes were added.
- No runtime source, scenario fixture, task file or task metadata was changed by this checkpoint run.

**Tests run:**

| Command | Result |
| --- | --- |
| `.\\.venv\\Scripts\\mellow-verify.exe` | **local:** exit 0; architecture `6 kept, 0 broken`; `1439 passed, 2 skipped, 1 warning in 80.43s`; evaluation PASS |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | **local:** exit 0; architecture, tests and evaluation PASS |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | **local:** `1439 passed, 2 skipped, 1 warning` |
| `.\\.venv\\Scripts\\lint-imports.exe` | **local:** `60 files, 164 dependencies; 6 kept, 0 broken` |
| `tests/unit/test_eval_gate.py -q`, three runs | **local:** `4 passed` each; `5.55s`, `5.34s`, `4.85s` |
| `tests/unit/test_no_secrets_tracked.py -q` | **local:** exit 0; no secret-test failures |
| `scripts/guard.py` ordinary documentation / `.env` path | **local:** exits `0` / `2` |
| default `run_offline_evaluation()` and `evals/runs` listing | **local:** verdict `pass`; no run files before or after |
| temporary architecture-probe search | **local:** `ARCHITECTURE_PROBES_REMAINING=0` |

**Evaluation:** Real offline report card, pasted verbatim in the evidence record. All 8 groups passed their `1.000` baselines: capability manifest 1/1, health isolation 2/2, paraphrase routing 10/10, provider fallback 2/2, stream completion 2/2, trace integrity 2/2, trace safety 2/2 and unavailable screen 1/1. Overall score `1.000`, verdict `PASS`. Report latencies are local scripted measurements; token values are unavailable because the fake supplies none.

**Bugs found:** No product failure. The deliberate temporary monkeypatch of `trace-complete-and-ordered` produced a real gate failure: `trace_integrity` fell to `1/2`, score `0.500`, overall score `0.938`, `GATE_VERDICT=fail`, failing test `trace_integrity:trace-complete-and-ordered`, and final shell exit `1`. The monkeypatch was process-local and left no artifact. One existing `StarletteDeprecationWarning` remains. No property-test counterexample exists because CP7 was not run.

**Decisions:** Decisions [0005](../decisions/0005-user-observable-testing-only.md) and [0010](../decisions/0010-defer-final-chat-review-to-m01-end.md) were followed. CP6 gets a short read-only review guide, with no repeated command request. Final real Chat/Trace quality review is deferred to CP8.

**Assumptions still unverified:** System Python 3.12 and 3.13 are installed, but no dependency-complete project environments were available, so those matrix runs were skipped. GitHub Actions and live providers were not run. Real model quality and production latency/token behavior remain unverified.

**Known limitations:** Evaluation is mock/local and uses fictional scenarios with scripted provider fakes. It proves the gate and deterministic offline behavior, not live provider quality. The working tree contains pre-existing unstaged CP6 implementation and task-metadata changes; this session did not edit or stage them. No `.env` contents were accessed.

**Commit:** none. No push. HEAD before documentation was `c6b77ed` on `milestone/m01-brain`. Final m01 review is deferred to CP8.

## 2026-12-06 â€” CP7 task 8.14 â€” Correctness properties

**Session goal:** Run all 13 m01 correctness properties with real Hypothesis example counts, run the full offline gate, record CP7 evidence, and commit/push automatically under Decision 0010.

**Tasks attempted:** 8.14 only. Tasks 8.1â€“8.13 were already present in the working tree. The task files and task metadata were not edited by this session.

**What was built:**

- `docs/evidence/m01-cp7-properties.md` records each property command, exact Hypothesis counts, the combined run, strict gate, full suite, matrix skips, limitations and the absence of an Owner acceptance claim.
- `docs/user-testing/m01-cp7-properties.md` is a short review-only guide. It asks only whether the Owner wants a property explained; it does not repeat commands or fill in an answer or verdict.
- `docs/journal/README.md` and the evidence/user-testing indexes were updated for CP7.
- The 13 property files already present in `tests/property/` were included in the checkpoint commit. No runtime source, `.env`, references or task metadata was changed by this checkpoint run.

**Tests run:**

| Command | Result |
| --- | --- |
| The 13 property files run individually with `--hypothesis-show-statistics` | `13 passed`; every file reported `100 passing, 0 failing`; invalid-generation counts were recorded in the evidence file |
| Combined 13-file property command with `--hypothesis-show-statistics` | exit `0`; `13 passed`; every property reached `100` passing examples |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | exit `0`; architecture, tests and evaluation PASS |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | `1452 passed, 2 skipped, 1 warning in 106.03s` |
| `.\\.venv\\Scripts\\lint-imports.exe` | `Analyzed 60 files, 164 dependencies; 6 kept, 0 broken` |
| External Python 3.12 check | skipped; installed but `pytest` is unavailable |
| External Python 3.13 check | skipped; installed but `pytest` is unavailable |

**Evaluation:** The strict offline report card passed all eight groups at `1.000` baselines. Overall score was `1.000`, verdict `PASS`; exact report output is in the evidence record. The run is mock/local, uses fictional scenarios and scripted providers, and reports no token measurements.

**Bugs found:** No product or property failure. No counterexample or Hypothesis failure seed was produced. The full suite retains one existing `StarletteDeprecationWarning` from the Starlette test client. External Python 3.12/3.13 matrix runs were skipped because dependency-complete environments were unavailable; no packages were installed.

**Decisions:** Decision [0010](../decisions/0010-defer-final-chat-review-to-m01-end.md) was followed. CP7 was agent-run without an intermediate Owner command repetition or acceptance claim. Final real Chat/Trace review remains deferred to CP8.

**Assumptions still unverified:** Hosted-provider behavior, local-model behavior, live routing accuracy, production latency/token usage, and the Python 3.12/3.13 results remain unverified. GitHub Actions was not run in this task.

**Known limitations:** CP7 proves generated offline invariants and the local deterministic gate, not live model quality or milestone acceptance. The Owner may request an explanation of any property through the review guide.

**Commit:** `ea276274a4f1afba09c66746b620ea86a9cdb785` on `milestone/m01-brain`; pushed: yes. Remote head matched at checkpoint time.

## 2026-12-06 â€” m01 task 9.3 â€” Live provider benchmark attempt

**Session goal:** Run the credential-safe live provider benchmark and record only shape metrics and safe limitations.

**Tasks attempted:** 9.3 only. Task 9.4 model selection, Decision O4, clean-install task 9.5 and CP8 task 9.6 were not attempted.

**What was built:** `docs/evidence/m01-cp8-live-benchmark.md` records the real benchmark attempt, zero live samples, the local Bionic limitation carried from task 9.2, and the offline verification results. No provider adapter, `ChatModel` contract, configuration, or benchmark code was changed.

**Tests run:**

| Command | Result |
| --- | --- |
| `.venv\\Scripts\\python.exe tools\\benchmark_providers.py --samples 1 --output "C:\\Users\\agraw\\AppData\\Local\\Temp\\m01-cp8-live-benchmark.json"` | **live qualification attempt**: `no_candidates`; no provider/model sample was run |
| `.venv\\Scripts\\python.exe -m pytest tests\\unit\\test_benchmark_providers.py -q` | **local**: `10 deselected in 0.33s` |
| `.venv\\Scripts\\mellow-verify.exe` | **local**: architecture `6 kept, 0 broken`; `1452 passed, 2 skipped, 10 deselected, 1 warning in 34.58s`; evaluation `OVERALL score 1.000 verdict PASS`; exit 0 |

**Evaluation:** No live evaluation row was produced because `MELLOW_CHAT_MODELS` was empty. The live attempt observed 0 provider samples and 0 scenarios. A single live run is a sample, not a benchmark or guarantee; this attempt did not reach a provider sample.

**Bugs found:** The benchmark tool has no model-list discovery path when the configured candidate list is empty. No provider or adapter defect was measured. Direct unauthenticated discovery was blocked before execution by the execution safety boundary, so no provider endpoint result is claimed.

**Decisions:** None. No model or fallback order was selected; Decision O4 remains for task 9.4.

**Assumptions still unverified:** Hosted candidate IDs, tool-call behaviour, first-event and completion latency, token usage, fallback behaviour, and free-tier limits remain unmeasured. Local Bionic availability and interface remain unverified as recorded in the task 9.2 evidence.

**Known limitations:** This is a **live qualification attempt**, not a live benchmark. There are no live provider/model figures to compare. The result cannot support model selection.

**Commit:** none on `milestone/m01-brain`. Pushed: no.

## 2026-12-08 â€” m01 task 9.3 recovery â€” Safe live discovery retry

**Session goal:** Recover task 9.3 after the first empty-candidate attempt, without guessing model IDs or exposing credentials.

**Tasks attempted:** 9.3 only. Task 9.4 was not attempted.

**What was built:** Updated `docs/evidence/m01-cp8-live-benchmark.md` and appended this journal entry. No runtime code, `.env`, contract, task metadata, or git state was changed. The hosted discovery command was blocked by the host execution safety guard before any authenticated request ran. The configured local endpoint was probed without credentials and was unavailable.

**Tests run:**

| Command | Result |
| --- | --- |
| Safe in-memory local `/models` probe using settings wrapper | **local:** `transport_ConnectError`; no local model ID recovered and no local process started |
| Hosted model-list discovery attempt | **live:** blocked by execution safety guard before request; no response body, status, model ID, or credential material exposed |
| `.venv\\Scripts\\mellow-verify.exe` | **local:** architecture `6 kept, 0 broken`; tests `1452 passed, 2 skipped, 10 deselected, 1 warning in 35.50s`; evaluation `OVERALL score 1.000 verdict PASS`; exit 0 |

**Evaluation:** Offline evaluation passed with overall score `1.000`. Live evaluation was not run because no safe candidate model ID was recovered.

**Bugs found:** None in product code. The hosted discovery retry was prevented by the execution safety guard. The first attempt's empty `MELLOW_CHAT_MODELS` condition remains unresolved without a permitted authenticated discovery path.

**Decisions:** None. No model or fallback order was selected; task 9.4 remains pending.

**Assumptions still unverified:** Hosted model IDs, tool-call correctness, first-event and completion latency, token usage, fallback behavior, and free-tier limits. Bionic/LM Studio availability and interface remain unverified because the local endpoint returned safe transport classification `ConnectError`.

**Known limitations:** This recovery has **0 live provider samples / 0 scenarios**. It is a live qualification attempt, not a benchmark. No model ID was guessed, and no raw provider content was recorded.

**Commit:** none. Branch unchanged. Pushed: no.

## 2026-12-17 â€” m01 engineering closeout â€” Offline gate and interface regressions

**Session goal:** Finish m01 engineering before Owner testing by resolving the two stale smoke expectations, verifying the recent settings/session/terminal changes, and consolidating the working tree.

**Tasks attempted:** Final m01 engineering closeout and CP8 verification support. No Owner acceptance was recorded.

**What was built or fixed:**

- `src/mellow/application/session.py` isolates in-process conversation state from the interface layer so the architecture contracts remain valid.
- `src/mellow/application/reasoning_loop.py`, `src/mellow/bootstrap/wiring.py`, and `src/mellow/interfaces/api/app.py` use the isolated session type while preserving same-session context and process-only lifetime.
- `tests/integration/test_real_process_smoke.py` now expects quiet normal Chat completion and verifies production launch from a temporary `.env` with a fictional local provider, rather than asserting failure in the repository-root environment where `.env` supplies a provider.
- Acceptance and user-test documentation now uses `MELLOW_TIMEZONE`, records the final gate counts, and describes the Trace terminal's aggregated `reply.streaming` rendering separately from persisted `reply.delta` events.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m pytest tests/unit/test_reasoning_loop.py tests/integration/test_reasoning_loop.py tests/integration/test_wiring.py tests/unit/test_settings.py tests/unit/test_cli_chat.py tests/unit/test_cli_trace.py tests/unit/test_launcher.py tests/integration/test_real_process_smoke.py -q` | mock/local | `106 passed, 1 warning in 7.81s` |
| `.venv\\Scripts\\mellow-verify.exe` | local | architecture `6 kept, 0 broken`; tests `1460 passed, 2 skipped, 10 deselected, 1 warning in 43.48s`; evaluation `OVERALL score 1.000 verdict PASS`; exit 0 |
| Python 3.12.10 dependency check | local | interpreter present; pytest and project dependencies unavailable; no install attempted |
| Python 3.13.17 dependency check | local | interpreter present; pytest and project dependencies unavailable; no install attempted |
| Python 3.14.7 project `.venv` check | local | full gate above passed; system interpreter had pytest but lacked Hypothesis/import-linter, so the project `.venv` was used |

**Evaluation:** Offline evaluation passed every registered group at score `1.000`; the gate reported `OVERALL score 1.000 verdict PASS`. Live provider calls were not made in this closeout.

**Bugs found:** The full gate initially caught one architecture regression caused by the API importing `ConversationState` from `reasoning_loop`, whose domain imports violated the interface isolation contract. Moving session state into `application/session.py` restored all six contracts. The two stale smoke expectations then passed after being updated to the intended behavior.

**Decisions:** No new product decision. The existing settings propagation, process-only session context, quiet Markdown completion, and aggregated Trace presentation behavior were retained because focused and full tests exercise them.

**Assumptions still unverified:** Python 3.12 and 3.13 have not run the suite because their local interpreters lack dependencies. Hosted-provider quality and Owner-observed Windows terminal behavior remain for the Owner's manual test. No live API call was made in this session.

**Known limitations:** One Starlette/httpx deprecation warning remains in the offline suite. The Owner must still perform the manual two-terminal acceptance test; m01 is not accepted by this engineering closeout.

**Commit:** `b1285cb` on `milestone/m01-brain`; pushed: no (Owner review is required before the milestone checkpoint push).

## 2026-12-27 — M02 Owner acceptance and M03 spec authoring — Acceptance recorded, docs updated, m03-self-awareness specified

**Session goal:** Record the Owner's M02 acceptance consistently across all status documents, then author the `m03-self-awareness` child specification (requirements, design, tasks) without starting implementation.

**Tasks attempted:** None from a child spec for the docs phase. M02 acceptance was recorded earlier in `docs/evidence/m02-acceptance.md` and pushed as `89fd66d`; this session propagated that acceptance to the documents that still said "Owner review pending".

**What was built:**

- `README.md` — current status, capability table, verification counts (final gate 1823 passed), roadmap: M02 now Owner-accepted 2026-12-27; M03 marked as specification-authored, not implemented.
- `docs/evidence/README.md` — the `m02-acceptance` index row now names the Owner acceptance, the final gate counts, and commits `02e5370` / `89fd66d`.
- `docs/evidence/m02-visual-explainer.html` — status badge, commit line, test counts, notice box, and footer stamp now state Owner-accepted 2026-12-27.
- `.kiro/specs/mellow-platform/tasks.md` — milestone 1 and milestone 2 checkboxes checked; both milestones have dated Owner acceptance records (`docs/evidence/m01-acceptance.md`, `docs/evidence/m02-acceptance.md`), per the file's own rule.
- `.kiro/specs/m03-self-awareness/` — new child specification: `requirements.md` (child Requirements 1–5 traced to parent Requirements 20–24 / F23–F28), `design.md` (Self Model extension, Learning Engine, ports, data models, 10 correctness properties), `tasks.md` (50 tasks, CP0–CP10 checkpoint map, requirement-to-task map, dependency graph), `.config.kiro`, and `tasks.meta.json`.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `git log --oneline -12` | local | HEAD `89fd66d` on `main`; working tree clean before this session's edits |
| Documentation-only session | local | No code or test files changed; no gate re-run required |

**Evaluation:** Not run. Documentation and specification authoring only; the last recorded gate remains architecture 6 kept / 0 broken, tests 1823 passed, 3 skipped, 10 deselected, evaluation 1.000 PASS (M02 acceptance record).

**Bugs found:** None. One documentation inconsistency was found and fixed: `docs/evidence/README.md` and the visual explainer still described M02 as "Owner review pending" after the acceptance was recorded in `m02-acceptance.md`.

**Decisions:** No new Decision Record. The m03 child spec inherits the parent design without contradicting it; no new dependencies are introduced by the spec.

**Assumptions still unverified:** The m03 specification is authored but unbuilt; every claim inside it is a plan, not a verified capability. M03 implementation has not started and awaits Owner instruction.

**Known limitations:** M02's known limitations (recorded in its acceptance record) are unchanged by this session. The m03 spec's checkpoint plan will need its own evidence as tasks execute.

**Commit:** `docs(m03): record m02 acceptance in docs and author m03 self-awareness spec` on `main` (this commit). Pushed: yes.

## 2026-12-27 — M03 CP1 — Build history and manifest diff — Checkpoint committed and pushed

**Session goal:** Complete M03 CP1: build history, manifest diff, life story view, and startup build recording. Gate passed and checkpoint committed.

**Tasks attempted:** 2.1–2.6 (all CP1 tasks).

**What was built:**

- `src/mellow/adapters/sqlite_build_store.py` — `SqliteBuildStore` adapter over the Trace Store's SQLite connection. Records builds + manifests, reads latest build, reads manifest by build id, lists builds since a timestamp. Idempotent schema creation (`manifests` table, `builds.build_ref` column). Typed `LearningFailure` errors; closed-connection safe.
- `src/mellow/domain/self_model/service.py` — `SelfModelService`: `record_build()` (degrades on store errors), `life_story()` (builds + capability deltas over a window), `weak_groups()` (empty at CP1, wired at CP3).
- `src/mellow/bootstrap/wiring.py` — `build_core` records the build and stores its manifest after every feature tool is registered, diffs against the previous build, appends one Mellow-subject Memory Record per capability delta through `MemoryService`. All steps wrapped in `try/except` so store errors never fail the launch.
- `src/mellow/bootstrap/settings.py` — M03 settings (announcements, self-context budget, weakness disclosure, feedback payload limit, derivation rules, gate policy).
- Tests: `tests/unit/test_sqlite_build_store.py`, `tests/unit/test_self_model_service.py`, `tests/integration/test_m03_build_history.py` (20 new tests).
- `docs/evidence/m03-cp1-build-history.md` — evidence record from real output.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\mellow-verify.exe` | local | architecture `6 kept, 0 broken`; tests `1874 passed, 3 skipped, 10 deselected`; evaluation `OVERALL score 1.000 verdict PASS`; exit 0 |

**Evaluation:** Full gate passed: architecture PASS, tests PASS, evaluation PASS.

**Bugs found:** One architecture coupling bug found and fixed: `sqlite_memory_store.py` imports `MIGRATIONS` from `sqlite_trace_store.py`, so adding a v2 migration to the trace store broke the memory store's migration sequence. Reverted the trace store migration; `SqliteBuildStore` now ensures its schema idempotently on creation instead.

**Decisions:** No new Decision Record. Build version label (`"m03"`) and commit (`"000000"`) are placeholders for now; real build metadata is a future enhancement.

**Assumptions still unverified:** CP1 is built and gate-passed but not Owner-reviewed. The manifest diff, life story view, and startup build recording are untested with real builds (only fictional data).

**Known limitations:** Weak-group data is empty at CP1 (evaluation history wired at CP3). Build version/commit are placeholders.

**Commit:** `369775d` on `main`; pushed: yes.

## 2026-12-27 — M03 CP2 — Trace-based self-explanation — Checkpoint committed and pushed

**Session goal:** Complete M03 CP2: self-explanation from recorded traces through the single Reasoning Loop. Gate passed and checkpoint committed.

**Tasks attempted:** 3.1–3.5 (all CP2 tasks).

**What was built:**

- `src/mellow/domain/self_model/service.py` — `SelfModelService.explain(trace_id)` replays a stored trace and assembles a `SelfExplanation` view: model used, tool calls with results, context counts, usage totals, sensitivity decisions. Missing traces return `trace_unavailable=True`.
- `src/mellow/learning/types.py` — `SelfExplanation`, `ToolCallSummary`, `ContextSummary`, `UsageSummary`, `SensitivitySummary` types.
- `src/mellow/application/context_assembler.py` — `assemble()` accepts `self_explanation` parameter; `_serialize_system` emits shape-only explanation section in system context.
- `src/mellow/application/reasoning_loop.py` — `self_model` dependency; `_self_explanation_command()` recognizes "why did you say that" variants; explain result passed to context assembly.
- `src/mellow/bootstrap/wiring.py` — `SelfModelService` constructed before ReasoningLoop and passed in.
- Tests: `tests/unit/test_self_explanation.py`, `tests/unit/test_reasoning_loop.py`, `tests/unit/test_context_assembler.py`, `tests/integration/test_m03_self_explanation.py` (27 new tests).
- `docs/evidence/m03-cp2-self-explanation.md` — evidence record from real output.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\mellow-verify.exe` | local | architecture `6 kept, 0 broken`; tests `1896 passed, 3 skipped, 10 deselected`; evaluation `OVERALL score 1.000 verdict PASS`; exit 0 |

**Evaluation:** Full gate passed: architecture PASS, tests PASS, evaluation PASS.

**Bugs found:** Three bugs found and fixed during CP2: (1) `explain()` passed the `Ok` wrapper instead of `.value` to `_build_explanation`; (2) `UsageSummary` is frozen so token fields had to be collected in locals and constructed at end; (3) `_self_explanation_command` used `rstrip(".!")` which missed `?`, fixed to `rstrip(".!?")`.

**Decisions:** No new Decision Record. Self-explanation stays in the single Reasoning Loop path; no separate answer path is added.

**Assumptions still unverified:** CP2 is built and gate-passed but not Owner-reviewed. Self-explanation is untested with real Owner conversations (only fictional data).

**Known limitations:** Build version/commit are placeholders. Weak-group data empty at CP2 (evaluation history wired at CP3).

**Commit:** `checkpoint(m03): answer why from recorded traces` on `main` (this commit). Pushed: yes.

## 2026-12-27 — M03 CP3 — Weakness awareness from evaluation — Checkpoint committed and pushed

**Session goal:** Complete M03 CP3: weakness awareness from evaluation history. Gate passed and checkpoint committed.

**Tasks attempted:** 4.1–4.5 (all CP3 tasks).

**What was built:**

- `src/mellow/adapters/sqlite_evaluation_history.py` — `SqliteEvaluationHistoryStore` adapter over the Trace Store's existing `eval_runs` and `eval_group_results` tables. Reads latest run id, per-group score/baseline tuples, runs since a timestamp. Typed `LearningFailure` errors; closed-connection safe.
- `src/mellow/domain/self_model/service.py` — `weak_groups()` (compares latest run scores to baselines, returns below-target groups), `weakness_disclosure()` (same data for context injection), `life_story()` now includes weak groups.
- `src/mellow/application/context_assembler.py` — `assemble()` accepts `weakness_disclosure` parameter; `_serialize_system` emits shape-only `weakness_disclosure` section in system context.
- `src/mellow/application/reasoning_loop.py` — injects weakness disclosure into context assembly so the model can state uncertainty where it performs poorly.
- `src/mellow/bootstrap/wiring.py` — `SqliteEvaluationHistoryStore` constructed and passed to `SelfModelService` before the ReasoningLoop.
- Tests: `tests/unit/test_sqlite_evaluation_history.py`, `tests/unit/test_weakness_disclosure.py`, `tests/unit/test_context_assembler.py`, `tests/integration/test_m03_weakness_awareness.py` (32 new tests).
- `docs/evidence/m03-cp3-weakness-awareness.md` — evidence record from real output.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\mellow-verify.exe` | local | architecture `6 kept, 0 broken`; tests `1914 passed, 3 skipped, 10 deselected`; evaluation `OVERALL score 1.000 verdict PASS`; exit 0 |

**Evaluation:** Full gate passed: architecture PASS, tests PASS, evaluation PASS.

**Bugs found:** None new. One test fix: `_insert_eval_run` helper needed to insert a build row first due to the `eval_runs.build_id` foreign key to `builds.id`; `group_results` returns 3-tuples so dict construction was adjusted.

**Decisions:** No new Decision Record. Weakness disclosure reads from the latest stored evaluation run only (windowed queries available via `runs_since()` but not yet wired into context injection).

**Assumptions still unverified:** CP3 is built and gate-passed but not Owner-reviewed. Weakness awareness is untested with real Owner conversations (only fictional data).

**Known limitations:** Build version/commit are placeholders. Weakness disclosure is for the latest run only.

**Commit:** `checkpoint(m03): disclose weak areas from evaluation` on `main` (this commit). Pushed: yes.

## 2026-12-27 — M03 CP4 — Mellow personality records — Checkpoint committed and pushed

**Session goal:** Complete M03 CP4: personality capture, subject separation, Owner trait correction. Gate passed and checkpoint committed.

**Tasks attempted:** 5.1–5.5 (all CP4 tasks).

**What was built:**

- `src/mellow/memory/service.py` — Extended `extract_exchange` with personality capture. After regular extraction completes, the assistant turn is scanned for stable self-statements (patterns like "I like", "I prefer", "I always", "I never", "I am", "I'm"). Each matching statement becomes a Mellow-subject Memory Record (subject key `mellow`, record kind `self_opinion` or `self_habit`) through `MemoryService.append_record`. Private Mode suppresses capture. Sensitivity Gate runs on statement content.
- `tests/unit/test_m03_personality.py` — 6 tests covering personality capture, Private Mode suppression, subject separation, forgetting Mellow records, trait supersession.
- `docs/evidence/m03-cp4-personality.md` — evidence record from real output.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\mellow-verify.exe` | local | architecture `6 kept, 0 broken`; tests `1920 passed, 3 skipped, 10 deselected`; evaluation `OVERALL score 1.000 verdict PASS`; exit 0 |

**Evaluation:** Full gate passed: architecture PASS, tests PASS, evaluation PASS.

**Bugs found:** None new.

**Decisions:** No new Decision Record. Personality capture uses deterministic substring matching on fictional data; a production extractor would use a Local Model classifier (deferred to the extractor port contract).

**Assumptions still unverified:** CP4 is built and gate-passed but not Owner-reviewed. Personality capture is untested with real Owner conversations (only fictional data).

**Known limitations:** Build version/commit are placeholders.

**Commit:** `checkpoint(m03): add separated personality records` on `main` (this commit). Pushed: yes.

## 2026-12-27 — M03 CP5 — Feedback capture, gated learned changes, revert — Checkpoint committed and pushed

**Session goal:** Complete M03 CP5: feedback capture, bounded learned changes, evaluation gate, activation, revert. Gate passed and checkpoint committed.

**Tasks attempted:** 6.1–6.7 (all CP5 tasks).

**What was built:**

- `src/mellow/learning/service.py` — `LearningEngine` coordinating feedback capture, deterministic derivation, evaluation gating, activation, and revert.
- `src/mellow/adapters/sqlite_feedback_store.py` — `FeedbackStore` adapter over a new `feedback` table.
- `src/mellow/adapters/sqlite_learned_change_store.py` — `LearnedChangeStore` adapter over a new `learned_changes` table (append-oriented: revert marks `reverted`).
- `src/mellow/adapters/sqlite_behavior_settings.py` — `BehaviorSettings` adapter over a new `behavior_settings` table with bounded settings (reply_detail, tool_detail, memory_recency_weight, range [0,1]).
- `src/mellow/bootstrap/wiring.py` — `build_core` constructs all M03 stores and `LearningEngine`, exposes `learning_engine` on `CoreApplication`.
- `src/mellow/learning/types.py` — Added `__str__` to `SettingKey` and `SettingValue` for correct string round-trips.
- `src/mellow/adapters/sqlite_learned_change_store.py` — Fixed missing `FeedbackId` import.
- Tests: `tests/unit/test_learning_engine.py` (12 tests), `tests/integration/test_m03_feedback_learning.py` (3 tests).
- `docs/evidence/m03-cp5-feedback-learning.md` — evidence record from real output.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\mellow-verify.exe` | local | architecture `6 kept, 0 broken`; tests `1935 passed, 3 skipped, 10 deselected`; evaluation `OVERALL score 1.000 verdict PASS`; exit 0 |

**Evaluation:** Full gate passed: architecture PASS, tests PASS, evaluation PASS.

**Bugs found and fixed during CP5:**

1. **Missing `FeedbackId` import** in `sqlite_learned_change_store.py` — `_row_to_change` used `FeedbackId(f)` but `FeedbackId` was not imported, causing `NameError` ? `STORAGE` error on every `active()` call.
2. **Timestamp format mismatch** — `_stamp()` used `isoformat(timespec="seconds")` (no microseconds) but `parse_timestamp()` requires microseconds (`\.\d{6}Z`). Fixed both `sqlite_learned_change_store._stamp` and `sqlite_feedback_store.append` to use `timespec="microseconds"`.
3. **`str(SettingKey)` returned dataclass repr** — `str(SettingKey("reply_detail"))` returned `"SettingKey(value='reply_detail')"` instead of `"reply_detail"`. Added `__str__` to `SettingKey` and `SettingValue` returning `self.value`/`self.text`.
4. **`__str__` also needed for `SettingValue`** — used in `SqliteBehaviorSettings.apply` for key comparison.

**Decisions:** No new Decision Record. Learned changes are bounded data-level adjustments to named settings (reply_detail, tool_detail, memory_recency_weight), each range-validated to [0, 1]. No code or prompt self-modification.

**Assumptions still unverified:** CP5 is built and gate-passed but not Owner-reviewed. Feedback learning is untested with real Owner conversations (only fictional data).

**Known limitations:** Build version/commit are placeholders. The feedback tool/API/CLI boundary (tool registration, Chat CLI command) is not yet wired; `LearningEngine.record_feedback` is the programmatic entry point.

**Commit:** `checkpoint(m03): add gated feedback learning` on `main` (this commit). Pushed: yes.
