# m01 CP1 — Providers (Provider Layer and fallback)

- **Date:** 2026-12-05
- **Commit:** none yet: pending Owner test (HEAD is still `0b7c922` on `milestone/m01-brain`, the CP0 commit; all CP1 work is uncommitted, Decision 0003)
- **Machine:** Windows laptop, 12 GB RAM, RTX 3050 6 GB. Python 3.14.7 in the project-local `.venv`. Hardware figures are the project's standing description and were not re-measured.
- **Requirements covered:** child 1.1, 1.2, 1.6, 2.3, 3.2, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 5.1, 5.2, 5.3, 5.4, 5.5 (the requirement ids named by tasks 2.1 to 2.8) → parent requirements per `m01-brain/requirements.md` (not re-traced in this record)

Every result below is `mock` (scripted fake, `httpx.MockTransport`) or `local` (a real run on this machine, including one run against a stub HTTP server on `127.0.0.1`). **No result is `live`.** No hosted provider was called, no real key was used, and the real `.env` was not read.

## Commands and results

### Part A: the CP0 CI defect (GitHub run `47497360718`)

| Command | Kind | Result |
| --- | --- | --- |
| Old `tests/architecture` run with the base interpreter `...\Python314\python.exe` (no virtualenv), project packages via `PYTHONPATH` for that process only | local | exit 1, `4 failed in 0.42s`. `FileNotFoundError: [WinError 2]` in the three contract tests; `Failed: lint-imports not found next to the interpreter: C:\Users\agraw\AppData\Local\Programs\Python\Python314\lint-imports.exe` in the existence test |
| Old full suite, same base-interpreter layout | local | exit 1, `4 failed, 860 passed, 2 skipped in 11.32s`. Only the 4 architecture tests failed |
| Old full suite and `mellow-verify.exe` with `PYTHONIOENCODING=cp1252` and `PYTHONUTF8=0`, output redirected to a file (so the encoding applies) | local | pytest exit 0, `864 passed, 2 skipped in 7.27s`; `mellow-verify` exit 0. The encoding hypothesis is **not** supported |
| New `tests/architecture` run with the venv | local | exit 0, `6 passed in 4.21s` (a first run of the new code had 2 failures in the throwaway-package tests caused by `_run` overwriting `PYTHONPATH`; `_run` now prepends to it) |
| New full suite, base-interpreter layout | local | exit 0, `866 passed, 2 skipped in 11.75s` |
| The two new regression tests with the OLD command builder substituted (a temporary copy of the test file, deleted afterwards; `Test-Path` printed `False`) | local | `2 failed, 4 passed in 4.10s`. Failures: `test_command_uses_the_interpreter_and_no_script_path` and `test_contracts_run_through_an_interpreter_with_no_script_beside_it` (`FileNotFoundError`) |

**CONFIRMED by reproduction:** the old test logic fails on every interpreter that has no `lint-imports.exe` beside it, which is the layout of a system Python, and the new logic passes there. **INFERRED, not confirmed:** that this is what failed on GitHub. The job log was not readable. The only observations from GitHub are: run `47497360718`, commit `0b7c922`, failure on 3.12 and 3.13, install succeeded, `Verify` step exit 1 after about 5 seconds. **CI is not claimed to be fixed.** The definitive check is the next CI run after the Owner approves a push. Python 3.12 and 3.13 cannot be run here (only 3.14.7 exists on this machine).

Audit result (hypothesis 3): files read in full: `tests/architecture/test_layers.py`, `tests/unit/test_harness.py`, `tests/unit/test_verify.py`, `tests/unit/test_no_secrets_tracked.py`, `src/mellow/verify.py`, `.github/workflows/verify.yml`, `pyproject.toml`, `tests/conftest.py`. A text search (PowerShell `Select-String`) over `src`, `tests` and `scripts` for `os.environ`, `cwd`, `.env`, `Path.home`, sockets and sleeps found no other layout assumption. A script over the 46 `.py` files found: no file that fails to parse at the 3.12 grammar level (four test files start with a UTF-8 byte order mark, which Python accepts), no t-string, `annotationlib`, `warnings.deprecated`, `copy.replace` or unparenthesised `except A, B:`, and no annotation in a file lacking `from __future__ import annotations` that names something defined later. Constructs that need 3.12 or newer and are present: `type X = ...` statements (3.12) and `StrEnum` (3.11). Nothing seen needs 3.13 or 3.14. This is reading, not a run on 3.12 or 3.13.

### Part B: the CP1 gate

| Command | Kind | Result |
| --- | --- | --- |
| `.\.venv\Scripts\mellow-verify.exe` | local | exit 0. architecture: PASS (`Analyzed 24 files, 18 dependencies.`, `Contracts: 5 kept, 0 broken.`). tests: PASS (`866 passed, 2 skipped in 11.50s`). evaluation: NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6)) |
| `.\.venv\Scripts\mellow-verify.exe --strict` | local | exit 1. architecture: PASS, tests: PASS (`866 passed, 2 skipped in 11.43s`), evaluation: FAIL (evaluation harness not built yet (m01 task 7.6) (--strict: unavailable stage counts as failure)) |
| `.\.venv\Scripts\python.exe -m pytest -q` | mock + local | exit 0, `866 passed, 2 skipped in 12.64s` |
| Same, by directory: `tests/unit`, `tests/property`, `tests/architecture`, `tests/contract` | mock + local | `778 passed in 3.98s`; `3 passed in 0.83s`; `6 passed in 3.30s`; `79 passed, 2 skipped in 0.79s` (sum 866 passed, 2 skipped). `tests/integration` holds no tests yet: `no tests ran`, exit 5 (pytest's code for "no tests collected"; the full run is unaffected) |
| `.\.venv\Scripts\python.exe -m pytest tests/contract -v -rs` | mock | exit 0, `79 passed, 2 skipped in 1.19s`. By implementation: `fake` 39 passed; `http` 37 passed, 2 skipped; 3 further passes are HTTP-only timeout checks (`test_http_request_uses_call_options_timeout`). 39 + 37 + 3 = 79. `SKIPPED [1] tests\contract\test_chat_model.py:541: http cannot produce configuration` and `... http cannot produce unknown` |
| `.\.venv\Scripts\lint-imports.exe` | local | exit 0, `Contracts: 5 kept, 0 broken.` (24 files, 18 dependencies) |
| Full suite with `PYTHONIOENCODING=cp1252`, `PYTHONUTF8=0`, output to a file | local | exit 0, `866 passed, 2 skipped in 9.08s` |
| `src\mellow\domain\providers\_probe.py` containing `import mellow.adapters.http_model`, then `.\.venv\Scripts\lint-imports.exe` | local | exit 1. `Rule 2: domain does not import adapters BROKEN`, and also `Rule 3: only bootstrap imports adapters BROKEN` (Rule 3's source list includes `mellow.domain`, so both rules forbid this import). `Contracts: 3 kept, 2 broken.` Line: `mellow.domain.providers._probe -> mellow.adapters.http_model (l.1)` under each broken rule. Analysed 25 files, 19 dependencies |
| Delete the probe, `Test-Path src\mellow\domain\providers\_probe.py`, re-run `lint-imports.exe` | local | `False`; exit 0, `Contracts: 5 kept, 0 broken.` (24 files, 18 dependencies) |
| `.\.venv\Scripts\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | exit 0, `20 passed in 0.33s` |
| `git check-ignore -v .env` | local | exit 0, `.gitignore:2:.env	.env` |
| `git status --short --untracked-files=all` | local | 0 lines mention `.env` |
| `scripts/guard.py`, fake key built at run time (`'gsk_' + 'a'*30`) in content | local | exit 2, `Blocked by scripts/guard.py: content written to src/mellow/x.py matches a Groq API key pattern (gsk_aaa...). Secrets belong only in the untracked .env.` |
| `scripts/guard.py`, write to path `.env` | local | exit 2, `Blocked by scripts/guard.py: .env holds local secrets and is gitignored. Document variables in .env.example with empty values instead.` |
| `scripts/guard.py`, write to `src/mellow/shared/x.py` | local | exit 0 |

### End-of-session checks

| Command | Kind | Result |
| --- | --- | --- |
| `.\.venv\Scripts\mellow-verify.exe` (final re-run, after all documents were written) | local | exit 0. architecture PASS, tests PASS (`866 passed, 2 skipped in 8.62s`), evaluation NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6)) |
| `git log --oneline -1` | local | `0b7c922 checkpoint(m01): establish project foundation` (HEAD unchanged; branch `milestone/m01-brain`) |
| `git diff --cached --name-only` | local | empty: nothing is staged |
| `git status --short --untracked-files=all` | local | 9 modified files (`tasks.md` and `tasks.meta.json` marked by the task tool, six documents including the decision index, and `tests/architecture/test_layers.py`) and 20 untracked files (CP1 source, tests and the three new documents). No `.env`, no `_probe.py`, no temporary file |
| Key-pattern scan of those 29 files with the eight patterns in `scripts/guard.py` | local | `scanned 29 files; hits: 0` |
| `Test-Path src\mellow\domain\providers\_probe.py` | local | `False` |

### Snippets run for the user test guide

Every code and command block in `docs/user-testing/m01-cp1-providers.md` (Setup, T2 to T7; T1 is the gate run above) was extracted from the file and run. Their output matched the Expect text. The T7 block as written (placeholder `MODEL`) can only print the "Edit MODEL" line; the stub results come from the same code with `PROVIDER` and `MODEL` edited, as the guide instructs.

| Guide test | Kind | Result |
| --- | --- | --- |
| T2 contract counts | mock | `79 passed, 2 skipped`; `fake passed: 39`; `http passed: 37`; the two `SKIPPED` lines above |
| T3 fallback (scripted fakes) | mock | caller saw `TextDelta`, `TextDelta`, `UsageReport(5, 2, 7)`, `Completed('stop')`. Records: `groq model-a fallback=False error error=rate_limited tokens=(None, None, None)` and `local model-b fallback=True completed error=None tokens=(5, 2, 7)` |
| T4 fatal error (scripted fakes) | mock | one `ErrorEvent(code='auth', ..., retryable=False)`, one record, `requests received by the second model: 0` |
| T5 exhaustion and secret safety (`httpx.MockTransport`; the fake secret in an exception message, a response header and a response body; also passed as the API key) | mock | one `ErrorEvent(code='rate_limited', ...)`; records `error=connection` then `error=rate_limited`; `number of events: 1`; `fake secret visible anywhere: False` (checked against the repr of the events, the records and both model objects) |
| T6 layer rule bites | local | as in the Part B table: exit 1 with `3 kept, 2 broken`; then `False`, exit 0 and `5 kept, 0 broken` |
| T7 live snippet, unedited (`MODEL` placeholder) | local | prints `Edit MODEL at the top of the snippet first.`, exit 2. It stops before the settings are loaded, so it did not touch `.env` |
| T7 snippet logic against a stub server (`http.server` on `127.0.0.1`, a real local socket, port chosen by the OS; a fake `.env` with a timezone and the stub's `LOCAL_BASE_URL` in a temporary directory, deleted afterwards; provider `local`, model `stub-model`; the real `.env` was not read) serving an SSE stream (two text chunks, a `finish_reason` chunk, a usage chunk, `[DONE]`) | local | exit 0. `event types: ['TextDelta', 'TextDelta', 'UsageReport', 'Completed']`, `streamed text: 'ready'`, `finish_reason: stop`, `usage (prompt, completion, total): (11, 2, 13)`. The stub saw path `/v1/chat/completions`, `stream: True`, model `stub-model`, no `Authorization` header (provider `local` with no key), and the prompt `Reply with the single word: ready` |
| T7 logic, stub answering HTTP 429 | local | exit 1. `event types: ['ErrorEvent']`, `streamed text: ''`, `ERROR code: rate_limited`. Nothing else printed |

The stub run proves the snippet's logic and the adapter's parsing of one hand-written OpenAI-style stream over a real socket. It is a `local` result, written from the same assumptions as the adapter. It does not show that any real provider behaves this way.

## Evaluation run

Not run. The Evaluation Harness is m01 tasks 7.1 to 7.6. The evaluation stage of `mellow-verify` reports NOT AVAILABLE, and fails under `--strict`. No scenario was scored and no report card exists.

## Measurements

| Metric | Value | Runs | Notes |
| --- | --- | --- | --- |
| Full offline suite wall time (as printed by pytest) | 11.50 s, 11.43 s, 12.64 s (venv); 9.08 s (cp1252 run); 11.75 s (system-Python layout run) | 5 | `local`, Python 3.14.7, one machine. A sample, not a benchmark. Not a performance claim |
| Contract suite wall time | 1.48 s, 1.19 s, 0.79 s, 0.82 s | 4 | Same caveats |

No latency, throughput, token or quality measurement of any provider was taken.

## Property test failures

None seen. The `tests/property` directory holds 3 tests (error safety, settings repr safety, provider error safety) and all passed in every run of this session. The Hypothesis profile is 100 examples with the seed blob printed on failure. No seed or counterexample was produced. The design's property list (m01 tasks 8.1 to 8.13) is later work.

## Skipped or deferred checks

| Not verified | Why / where it lands |
| --- | --- |
| GitHub CI on the new code | Nothing is pushed (Decision 0003). The CP0 run failed (run `47497360718`); the fix is unverified on GitHub until the next approved push |
| The CI failure log | Not retrievable without authentication. The cause is INFERRED from a local reproduction |
| Python 3.12 and 3.13 | Not run. Only 3.14.7 exists on this machine. No 3.13/3.14-only construct was seen when reading the code |
| The HTTP adapter against any real provider | Not run. The three hosted base URLs (`https://api.groq.com/openai/v1`, `https://openrouter.ai/api/v1`, `https://integrate.api.nvidia.com/v1`) were written from memory and are unverified. Guide T7 is the Owner's optional first live check; live verification tasks are 9.x |
| Wire-format assumptions: `[DONE]` is sent, `finish_reason` arrives before it, usage arrives in a final chunk when `stream_options.include_usage` is set, the error object shape mid-stream | Assumptions until a live run records them |
| Contract suite against a stub **server** | Task 2.7 says "a local stub server". The suite uses `httpx.MockTransport`, which exercises the adapter's request and stream code but opens no socket. The one real-socket run is the manual stub run in the table above, not part of the suite |
| 2 contract skips: `http-configuration`, `http-unknown` | The contract test's own docstring says `configuration` and `unknown` "are not reachable through HTTP", so its http driver declines them. That is true for `configuration` (the layer raises it when no model can be built or no chain exists). It is **not strictly true for `unknown`**: observed with `httpx.MockTransport`, a `302` response makes the adapter yield `ErrorEvent(code='unknown', ..., retryable=False)` (redirects are off, and `classify_http_status` returns `unknown` outside 400 to 599). So the HTTP side of the `unknown` case is untested at contract level; `tests/unit/test_provider_errors.py` covers the classification function itself. The fake produces both codes and passes |
| Evaluation harness, baselines, scenarios | m01 tasks 7.1 to 7.6 |
| Trace, memory, tools, chat command | Later checkpoints. `ModelCallRecord` goes to an injected recorder only; CP2 connects the trace |
| Settings wiring | `MELLOW_CHAT_MODELS` is parsed by the settings loader (CP0) and nothing consumes it. `bootstrap.settings.ModelRef` and `ports.chat_model.ModelRef` are separate, structurally identical types |
| Editor-triggered hooks | Unchanged from CP0; still unconfirmed on save (CP0 T9 skipped) |

## Known limitations

- There is no way to chat. `mellow` fails with `ModuleNotFoundError: No module named 'mellow.interfaces.launcher'`.
- The Provider Layer is a library only. It is not wired to settings, the trace or any command.
- Fallback happens only before any content was forwarded. After the first text or tool call has reached the caller, a retryable error ends the stream with one final error event, by design.
- An unrecognised error code or exception is classed `unknown` and is fatal (no fallback), by design.
- Any `OSError` raised inside the adapter's request path is classed `connection` (retryable). That includes errors that are not about the network. The code list is by class name along the exception's base classes.
- With the fake model, a stream closed by the layer after `Completed` is counted in the fake's `cancelled_streams` and not in `completed_streams` (observed: after one normal reply through `ProviderLayer`, `cancelled_streams: 1 completed_streams: 0`), because the layer closes the upstream stream once it has the final event. The counters describe the fake's own iteration, not whether the reply succeeded; the `ModelCallRecord` outcome (`completed`) is the authoritative one.
- A defensive branch in `ProviderError.__post_init__` (`safe_message not in SAFE_MESSAGES`) is marked `pragma: no cover` as unreachable by design; no test reaches it.
- The `finish_reason` `length` is reported as `Completed("length")`. The reasoning loop (later) decides whether it is an incomplete reply.
- CP1 is uncommitted. The working tree is the only copy until the Owner accepts and the commit is made. `.kiro/specs/m01-brain/tasks.md` and `tasks.meta.json` show as modified in `git status` because the task tool marked tasks 2.1 to 2.7 done; they were not edited by hand.
- Task 2.8's text ends "Commit ... and push". Decision 0003 overrides it; neither was done.

## Verdict

**Demonstrates:** (`mock`) the `ChatModel` port, the shared error table, chain selection, the Provider Layer and the scripted fake satisfy 866 offline tests (778 unit, 3 property, 79 contract plus 2 skips, 6 architecture), and the fake and the HTTP adapter pass one shared contract suite. A retryable failure before any content fails over and marks the second record `fallback=True`; a fatal failure stops at once and the next model receives no request; exhaustion yields exactly one final error event with a fixed safe message; a fake secret placed in an exception message, response header, response body and API key does not appear in any event, record or model repr. (`local`) the `domain -> adapters` import is rejected by two layer rules and the check recovers when the violation is removed; the secret scan, the guard and the `.env` ignore rule behave as in CP0; the HTTP adapter parsed one hand-written stream from a stub server over a real local socket; the CP0 test that failed in a system-Python layout is reproduced, fixed and covered by regression tests that fail on the old logic.

**Does not demonstrate:** any behaviour of a real provider (no `live` result exists); that the hosted base URLs or the stream assumptions are right; that CP0's GitHub CI failure is fixed (the fix is reproduced locally only, the GitHub log was never read, and Python 3.12/3.13 were not run); any chat, trace, tool, memory or evaluation capability; any latency or quality. It is not an acceptance claim: the Owner's test (`docs/user-testing/m01-cp1-providers.md`) has not been run, and nothing is committed.


## Addendum: first GitHub Actions result for this commit

- **Date:** 2026-12-05
- **Commit:** `142f453` on `milestone/m01-brain`, run id 47504777738 (run number 2)
- **Kind:** live (real GitHub-hosted `windows-latest` runner)

| Job | Result | Detail |
| --- | --- | --- |
| `verify (3.13)` | **success** | Install, Verify and post steps all succeeded. This is the first live run of the CP1 code, and of the CP0 fix: the four architecture tests that failed in run 1 no longer fail. |
| `verify (3.12)` | **failure** | Install succeeded; the `Verify` step failed about 7 seconds after it started. A step of that length means the test stage ran, so something in the suite failed on 3.12. |

### What is known and not known

- **Known:** the CP0 CI fix is confirmed on Python 3.13. The CP1 provider layer ran its full offline suite on Python 3.13 without failure.
- **Known:** the 3.12 job fails in the `Verify` step, not in setup or install. The annotation reads only "Process completed with exit code 1".
- **Not known:** which test failed on 3.12 and why. The log was not retrievable by the agent (GitHub requires a login for job logs; `gh` is not installed).
- **Correction to earlier claims:** the CP1 gate reported, from reading the code, that no construct needing Python 3.13 or later was found. That reading did not cover behavioural differences between 3.12 and 3.13 (for example asyncio cancellation, async generator closing or Hypothesis behaviour), and it did not predict this failure. It was an inference, not a test, and it was incomplete.
- **Consequence:** the CP1 acceptance stands for what was tested (offline behaviour on Python 3.14.7 and, now, 3.13), but the claim "works on Python 3.12" does not hold until the failure is understood and fixed. `pyproject.toml` declares `requires-python = ">=3.12"`, so 3.12 is a supported target.
- **Next step:** read the 3.12 failure, reproduce it, fix it with a regression test, push, and check CI again before starting CP2.


## Addendum 2: Python 3.12 failure diagnosed

- **Date:** 2026-12-05
- **Commit under test:** `142f453` (CI run 47504777738, job `verify (3.12)`, Windows, Python 3.12)
- **Source of the failure facts:** the CI log pasted by the Owner.
- **Kind:** the failure is **live** (GitHub runner). The fix was verified **local** on Python 3.14.7 only.

**Correction to the first addendum.** That addendum's "Not known: which test failed on 3.12 and why" is now answered by the log the Owner pasted. The earlier lines are kept as history; this section supersedes them. The first addendum's statement that the 3.12 job fails "in the `Verify` step" still stands.

### CONFIRMED (from the CI log and from files read here)

- Python 3.12 result: `2 failed, 864 passed, 2 skipped` (866 total). Python 3.13 passed.
- The two failing tests:
  1. `tests/unit/test_chat_model_types.py::test_error_event_has_only_safe_fields`: `error.body = "raw"` on a frozen, slotted `ErrorEvent`, expected `pytest.raises(AttributeError)`.
  2. `tests/unit/test_provider_selection.py::test_results_are_frozen`: `obj.index = ...` where `obj` is a `FailFast` or `Exhausted` (`index` is a field of `TryNext` only), expected `pytest.raises(dataclasses.FrozenInstanceError)`.
- Both raised `TypeError: super(type, obj): obj must be an instance or subtype of type`, from dataclass-generated code (`<string>:5`).
- Common factor: assignment of a name that is not a dataclass field, on a `@dataclass(frozen=True, slots=True)` instance. Both classes are declared that way in `src/mellow/ports/chat_model.py` and `src/mellow/domain/providers/selection.py`.
- In the local Python 3.14.7 `dataclasses.py` (the 3.14 source, not 3.12), the generated frozen `__setattr__` raises `FrozenInstanceError` when `type(self) is __class__` or the name is a field, and otherwise calls `super(__class__, self).__setattr__(name, value)`. After `slots=True` rebuilds the class, 3.14 rewrites the `__class__` cell of the generated functions to the new class (`_update_func_cell_for__class__`, called from the slots path).

### INFERRED (not run on 3.12)

- On 3.12 the cell is not rewritten, so `__class__` still names the pre-slots class. A non-field assignment then skips the first branch (the instance is of the new class and the name is not a field) and reaches `super(old_class, self)`, which raises the `TypeError` seen in CI. A real field still raises `FrozenInstanceError`, because the `name in {fields}` test is true. 3.13 and later fix this, which matches 3.13 passing. This explains the CI evidence and agrees with the 3.14 source, but the 3.12 `dataclasses` source was not read and 3.12 was not run here.
- Therefore the product code is judged correct: on every version the instance rejects the unknown attribute and does not set it. Only the exception type differs.

### Fix (tests only; no file under `src/` changed)

- `test_error_event_has_only_safe_fields`: the field-list assertion is kept. The assignment now expects `(AttributeError, TypeError)`, then asserts `not hasattr(error, "body")` and `not hasattr(error, "__dict__")`.
- `test_results_are_frozen`: it now sets the first real field (from `dataclasses.fields(obj)`) and expects `FrozenInstanceError`, then separately assigns an unknown name, expects `(AttributeError, TypeError)` and asserts the name is not set.
- New `tests/unit/test_dataclass_cross_version.py`: parametrised over `ErrorEvent`, `ModelRef`, `TryNext`, `FailFast`, `Exhausted`, `ProviderError` and `ModelCallRecord`; for each it pins (a) a real field raises `FrozenInstanceError`, (b) an unknown name raises `AttributeError` or `TypeError` and is not set, (c) no `__dict__`. Adding a type is one list entry.
- **What this suite can and cannot show.** On 3.14 the old assertion style (`pytest.raises(AttributeError)` for a non-field name) also passes, so the new tests cannot fail on 3.14 for that style. The old pattern would fail under 3.12 semantics because 3.12 raises `TypeError`, which `pytest.raises(AttributeError)` does not catch. That is explained, not demonstrated here. The guard value of the new suite is on the 3.12 CI job.

### Audit (every test and module under `tests/` and `src/` read by search and by file)

| Location | What | Kind |
| --- | --- | --- |
| `tests/unit/test_chat_model_types.py:82-83` | `setattr(value, <first field>, None)`, 10 types | field, stable |
| `tests/unit/test_chat_model_types.py:108-109` | `error.body = "raw"` | **non-field, version-dependent** (fixed) |
| `tests/unit/test_provider_selection.py:135-136` | `obj.index = ...` on `TryNext` | field, stable |
| `tests/unit/test_provider_selection.py:135-136` | same line on `FailFast` and `Exhausted` | **non-field, version-dependent** (fixed) |
| `tests/unit/test_provider_errors.py:111-112` | `err.retryable = True` (an `init=False` field of `ProviderError`) | field, stable |
| `tests/unit/test_provider_layer.py:316-317` | `rec.records[0].provider = "x"` | field, stable |
| `tests/unit/test_types.py:18-21` | `Ok(1).value`, `Err(1).error` (frozen, not slotted) | field, stable |

- The `TypeError` expectations at `test_provider_errors.py:113-117` are on constructor calls, not on attribute assignment. They do not depend on this behaviour.
- `src/` has no `except` of `AttributeError`, `TypeError` or `FrozenInstanceError` and no code that depends on the exception type. `ProviderError.__post_init__` uses `object.__setattr__`, which is version-independent. `shared`, `ports`, `domain/providers`, `adapters` and `bootstrap/settings.py` tests had no other non-field assignment inside `pytest.raises`.
- Other 3.12/3.13 differences: tests use `asyncio.run`, `task.cancel()` with `pytest.raises(asyncio.CancelledError)`, and `aclose()` on async generators. The 3.12 run passed all of them, so there is no evidence of an issue; I did not find one by reading. `type X = ...` appears only in `src/mellow/shared/types.py` (`Result`) and `tests/contract/test_chat_model.py:75` (`Observed`), used as annotations, with no runtime introspection found. The only 3.12 failures were the two above.

### Local verification (Python 3.14.7 only)

- `mellow-verify`: architecture PASS, tests PASS (`887 passed, 2 skipped`), evaluation NOT AVAILABLE (harness not built; task 7.6); exit code 0. The 21 added tests are the 7 types times 3 checks.
- `lint-imports`: 5 kept, 0 broken. The secret-scan test passes (20 passed). No key-shaped strings were added.
- `ruff` and `mypy` are not installed in this environment, so lint and type checks were not run.

### Status of the claim

The fix is verified locally on **Python 3.14.7 only**. Python 3.12 was not available and not run. It is proven only by the next CI run on **both 3.12 and 3.13**, which has not happened. Until that run is green, "works on Python 3.12" stays unproven. Nothing is committed or pushed.


## Addendum 3: CI green on Python 3.12 and 3.13

- **Date:** 2026-12-05
- **Commit:** `18b414a` (`fix(m01): make dataclass immutability tests pass on Python 3.12`) on `milestone/m01-brain`, run id 47506645161
- **Kind:** live (real GitHub-hosted `windows-latest` runner)

| Job | Install (non-editable) | Verify | Job conclusion |
| --- | --- | --- | --- |
| `verify (3.12)` | success | success (about 8 s) | **success** |
| `verify (3.13)` | success | success (about 8 s) | **success** |

### What this confirms

- The fix for the CP0 failure (architecture tests assuming `lint-imports.exe` beside `python.exe`) holds on both versions.
- The fix for the Python 3.12 failure (two tests pinning an exception type for non-field assignment on frozen slotted dataclasses) holds on 3.12. Together with the earlier log, this supports the inferred cause: the tests, not the product code, were wrong.
- The full offline suite (architecture, tests) runs on Python 3.12 and 3.13 from a non-editable install on a clean runner, with no credentials.

### What it does not confirm

- Which exact test count ran on each job: only job conclusions were read, not the log text.
- The evaluation stage, which reports NOT AVAILABLE until the harness exists (m01 task 7.6).
- Any real provider behaviour. No live provider has been called; the CP1 T7 check is still open and carries forward to m01 task group 9.
- Python 3.14: CI does not run it; it is exercised locally only.

### Sequence of CI results for the record

| Run | Commit | Result |
| --- | --- | --- |
| 1 | `0b7c922` (CP0) | failure on 3.12 and 3.13 (lint-imports path) |
| 2 | `142f453` (CP1 + CP0 fix) | 3.13 success, 3.12 failure (frozen slotted dataclass tests) |
| 3 | `18b414a` (3.12 fix) | success on 3.12 and 3.13 |