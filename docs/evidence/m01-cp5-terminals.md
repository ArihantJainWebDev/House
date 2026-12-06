# m01 CP5 — Chat and Trace terminals

- **Rerun date:** 2026-12-05 21:18:56 +05:30
- **Status:** Agent-verified, uncommitted, pending Owner review
- **HEAD:** `ac8992e` on `milestone/m01-brain`
- **Requirements:** 6.1, 6.2, 6.3, 6.4, 6.5 and CP5 gate coverage
- **Result kinds:** local/mock only. No hosted provider, no real API key, no `.env` read, print, or write.

## Recovery result

Task 6.4 production wiring recovery is present in the working tree. The real local process path now runs **Core Service → Chat CLI + Trace CLI**. Scripted output is explicitly mock/local development output, not a live model response. The real subprocess smoke uses the actual Core Service, Chat CLI and Trace CLI modules, confirms one trace id across Chat and Trace, and checks cleanup. It does not headlessly verify visible Windows terminal rendering.

## Full gate

| Command | Kind | Result |
| --- | --- | --- |
| `.\\.venv\\Scripts\\mellow-verify.exe` | local | exit 0; architecture PASS, 6 contracts kept and 0 broken; tests PASS: `1392 passed, 2 skipped, 1 warning in 16.86s`; evaluation NOT AVAILABLE because m01 task 7.6 is not built |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | local | exit 1; architecture PASS and tests PASS: `1392 passed, 2 skipped, 1 warning in 16.64s`; strict failure is only evaluation unavailable |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | local | `1392 passed, 2 skipped, 1 warning in 17.91s` |
| `.\\.venv\\Scripts\\lint-imports.exe` | local | exit 0; `54 files, 132 dependencies; 6 kept, 0 broken` |

The existing warning is one `StarletteDeprecationWarning` for using `httpx` with `starlette.testclient`.

## CP5 focused matrix

Command in each run:

```powershell
.\\.venv\\Scripts\\python.exe -m pytest tests/unit/test_api_app.py tests/unit/test_cli_chat.py tests/unit/test_cli_trace.py tests/unit/test_launcher.py tests/integration/test_interfaces.py tests/integration/test_wiring.py -q
```

| Interpreter | Run 1 | Run 2 | Run 3 | Warnings |
| --- | --- | --- | --- | --- |
| project `.venv` Python 3.14.7 | `44 passed in 1.29s` | `44 passed in 1.26s` | `44 passed in 1.55s` | 1 Starlette deprecation warning each run |
| external `python-envs\\mellow312` Python 3.12.10 | `44 passed in 1.89s` | not repeated; one installed-environment run requested | not repeated | 1 Starlette deprecation warning |
| external `python-envs\\mellow313` Python 3.13.17 | `44 passed in 1.38s` | not repeated; one installed-environment run requested | not repeated | 1 Starlette deprecation warning |

The focused suite was run three times in the project environment, as required. The external environments were checked once each because dependencies were installed.

## Real subprocess smoke

Command in each available environment:

```powershell
python -m pytest tests/integration/test_real_process_smoke.py -q
```

| Interpreter | Result | Proof |
| --- | --- | --- |
| Python 3.14.7 `.venv` | `2 passed in 4.68s` | real Core Service, Chat CLI and Trace CLI; same trace id; cleanup; production no-provider entrypoint |
| external Python 3.12.10 | `2 passed in 5.88s` | same subprocess proof |
| external Python 3.13.17 | `2 passed in 4.76s` | same subprocess proof |

The smoke asserts that Chat receives streamed `[scripted demo] I received your message and traced the request.` and `[completed: stop]`, Trace receives `input.received`, `model.call` and `reply.completed`, and the same trace id appears on the observed Trace lines. It terminates Core, Chat and Trace, checks that the SQLite store, WAL/SHM files and lock are gone, and verifies that production mode with no provider returns exit 1 with `no_chat_provider` without opening client terminals or creating a store, lock or token artifact.

This is a **mock/local** smoke. It proves the real local process path, not a live model or hosted provider. The exact visible Windows terminal rendering was not headlessly verified.

## Architecture probes and cleanup

Temporary forbidden imports were added and removed:

- `interfaces -> domain` probe: expected failure, Rule 1a broken.
- `application -> adapters` probe: expected failure, Rule 3 broken.
- After deletion: `54 files, 132 dependencies; 6 kept, 0 broken`; `PROBES_CLEANED=TRUE`.

No probe or temporary artifact remains.

## Secret scan and guard checks

| Check | Kind | Result |
| --- | --- | --- |
| `.\\.venv\\Scripts\\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | `20 passed in 0.38s` |
| `git check-ignore -v .env` | local | `.gitignore:2:.env .env` |
| `scripts/guard.py` fake-secret payload | local | exit 2, blocked |
| `scripts/guard.py` `.env` path payload | local | exit 2, blocked |
| `scripts/guard.py` ordinary documentation payload | local | exit 0, allowed |
| `scripts/guard.py` read-only `hauntproof` path payload | local | exit 2, blocked |

No `.env` contents were accessed. No provider key or network/live provider was used.

## Deferred and known limitations

- The user-visible Windows terminal arrangement was not headlessly verified. Launcher ordering, readiness, token handling, cleanup and duplicate-store locking remain covered by focused tests.
- Scripted output is mock/local and never calls a model. Live provider behavior, real model routing, live latency/token behavior and hosted-provider failure behavior remain unverified.
- The evaluation harness is not built; strict verification therefore fails only at the unavailable evaluation stage.
- Screen observation remains registered but unavailable with `not_implemented`. Durable memory, vision, Dashboard, avatar, voice, external actions and evaluation scoring remain outside CP5.
- GitHub CI was audited but not executed in this rerun.
- Owner answers and the acceptance verdict remain intentionally empty.

## Verdict

This rerun demonstrates a real local Core Service → Chat CLI + Trace CLI process path, streamed scripted output, same-trace structured Trace delivery, safe production no-provider failure, process/store cleanup and architecture/secret guards. It does not demonstrate visible Windows terminal rendering, a live model/provider, or evaluation scoring. CP5 remains agent-verified and uncommitted pending Owner hands-on review of Chat clarity, Trace usefulness, cancellation and the two-terminal arrangement.

## CP5 recovery addendum — one-command demo

- **Working tree:** uncommitted CP5 recovery; no commit or push performed.
- **Exact command:** ` .\.venv\Scripts\mellow.exe --demo` (run from `house`; leading space shown only for readability).
- **Observed result:** exit 0. The launcher selected a loopback ephemeral port, started one Core Service in scripted mode, forwarded Core output with `[core]` prefixes, reported `Core ready in scripted mode. Chat and Trace terminals opened.`, and then cleanly shut down on EOF.
- **Scripted response:** `[scripted demo] I received your message and traced the request.`
- **Focused tests:** `.\.venv\Scripts\python.exe -m pytest tests/integration/test_wiring.py tests/integration/test_real_process_smoke.py -q` → `6 passed, 1 warning`.
- **Process cleanup:** after the exact command, no project-local Python, cmd, lock, token, SQLite, WAL, SHM, or demo-temp process/artifact remained. The demo store is under the system temp directory and is removed on shutdown or startup failure.
- **Production separation:** production without a configured provider now prints an actionable error to stderr and exits 1; it does not select scripted mode.
- **Remaining manual judgment:** visible Windows console rendering, typing in the opened Chat window, and the usefulness of the two-terminal layout must still be judged by the Owner. These changes do not declare CP5 accepted.

## CP5 repeated-message failure and recovery addendum

- **Investigation date:** 2026-12-07
- **Scope:** real local scripted process only; no network, provider credentials, `.env` access, commit, or push.
- **Reproduction:** the actual Core Service subprocess, Trace CLI subprocess, and Chat CLI subprocess were launched with three fictional messages. Before the fix, Chat produced one scripted completion, then `[failed: provider_unavailable]`, then `[failed: internal_error]`. The first failure was caused by reusing one `httpx.AsyncClient` across a fresh `asyncio.run` event loop for each Chat message. The second message therefore failed at the client transport boundary. The provider queue also contained one script, so direct repeated calls to the scripted model would exhaust it after the first request. Trace CLI independently treated sequence numbers as global, so it suppressed sequence 1–5 for later request trace IDs.
- **Fix:** scripted demo wiring now opts into repeat-last deterministic responses; Chat CLI runs all requests and client cleanup on one persistent event loop; Trace CLI tracks rendered sequence numbers per trace ID; unexpected Chat client/API exceptions render as safe `internal_error` rather than `provider_unavailable`.
- **Regression command:** `.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_provider_fake.py tests/unit/test_cli_chat.py tests/unit/test_cli_trace.py tests/integration/test_real_process_smoke.py tests/integration/test_wiring.py`
- **Regression result:** `38 passed, 1 warning in 7.25s`.
- **Regression proof:** the real subprocess smoke sent three sequential fictional messages through Chat CLI/API. Each produced the labelled scripted text and `[completed: stop]`; Trace CLI observed three `reply.delta` and three `reply.completed` events with three distinct trace IDs, including `input.received` for each. No observed Chat or Trace output contained `provider_unavailable` or `internal_error`. Store, WAL/SHM, lock, and child processes were cleaned up.
- **Production boundary:** production wiring remains real-provider-only. `build_core(..., provider_mode="production")` still rejects an empty chat-provider configuration, and no production fallback was changed.
- **Owner state:** Owner answers and CP5 verdict remain empty. CP5 remains agent-verified and uncommitted.

## CP5 task 6.6 rerun after repeated-message recovery

- **Rerun date:** 2026-12-08
- **Status:** Agent-verified, uncommitted, pending Owner review
- **Scope:** CP5 task 6.6 only. No task metadata edits, commit, push, `.env` access, network/live provider, or reference-project changes.

### Exact verification results

| Command | Kind | Result |
| --- | --- | --- |
| `.\\.venv\\Scripts\\mellow-verify.exe` | local | exit 0; architecture PASS, 6 contracts kept and 0 broken; tests PASS: `1394 passed, 2 skipped, 1 warning in 24.78s`; evaluation NOT AVAILABLE because m01 task 7.6 is not built |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | local | exit 1; architecture PASS and tests PASS: `1394 passed, 2 skipped, 1 warning in 24.67s`; strict failure is only evaluation unavailable |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | local | `1394 passed, 2 skipped, 1 warning in 27.28s` |
| `.\\.venv\\Scripts\\lint-imports.exe` | local | exit 0; `54 files, 132 dependencies; 6 kept, 0 broken` |
| CP5 focused suite, project Python 3.14.7, run 1 | local | `45 passed, 1 warning in 1.85s` |
| CP5 focused suite, project Python 3.14.7, run 2 | local | `45 passed, 1 warning in 2.10s` |
| CP5 focused suite, project Python 3.14.7, run 3 | local | `45 passed, 1 warning in 1.91s` |
| CP5 focused suite, external Python 3.12.10 | local | `45 passed, 1 warning in 1.98s` |
| CP5 focused suite, external Python 3.13.17 | local | `45 passed, 1 warning in 1.94s` |
| `mellow-verify` architecture probe, interfaces importing domain and application importing adapters | local | expected failure; Rule 1a and Rule 3 broken; after deleting probes, `54 files, 132 dependencies; 6 kept, 0 broken` |
| `tests/integration/test_real_process_smoke.py -q`, project Python 3.14.7 | mock/local | `2 passed in 7.31s` |
| `tests/integration/test_real_process_smoke.py -q`, external Python 3.12.10 | mock/local | `2 passed in 7.49s` |
| `tests/integration/test_real_process_smoke.py -q`, external Python 3.13.17 | mock/local | `2 passed in 7.12s` |
| `.\\.venv\\Scripts\\mellow.exe --demo` with EOF | mock/local | exit 0; Core readiness, `[core]` forwarding, and terminal launch path observed |
| post-demo process/artifact check | local | `demo_temp_dirs_remaining=0`; `mellow_processes_remaining=0` |
| `.\\.venv\\Scripts\\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | `20 passed in 0.63s` |
| `git check-ignore -v .env` | local | `.gitignore:2:.env .env` |
| `scripts/guard.py` fake-secret, `.env` path, ordinary documentation, read-only `hauntproof` path | local | exits `2`, `2`, `0`, `2` respectively |

The focused suite's repeated-message real-process smoke sends three sequential fictional messages through the actual Core Service, Chat CLI and Trace CLI modules. Each produces `text.delta`/`reply.delta` and `completed`/`reply.completed`, three distinct rendered trace IDs, no `provider_unavailable` or `internal_error`, and cleanup of the store, WAL/SHM, lock and child processes.

### Repeated-message root cause and fix

The first message had worked, but later messages failed because Chat reused one `httpx.AsyncClient` across fresh `asyncio.run` event loops. The scripted provider also held only one queued script, and Trace CLI treated sequence numbers as global instead of per trace. The recovery keeps all Chat requests and client cleanup on one persistent event loop, opts scripted demo wiring into repeat-last deterministic responses, and tracks rendered sequence numbers per trace ID. The safe internal-error rendering remains separate from provider-unavailable reporting.

### Remaining judgment and limitations

Scripted mode is mock/local development behavior, not a live model or provider. The actual Windows terminal rendering, typing experience, cancellation feel and two-terminal layout remain the Owner's judgment. Live providers, live model routing, live latency/token behavior, evaluation scoring and GitHub CI are unverified. Owner answers and the verdict remain empty. No commit or push was made.

## Owner review and verdict

- **Date:** 2026-12-06
- **Verdict:** Accept with limits
- **Observed:** Chat opened, Trace opened, multiple messages worked, correct events appeared, cancellation was usable, and the two-terminal arrangement was fine.
- **Not yet assessable:** Chat clarity and Trace usefulness, because the current provider is scripted mock/local rather than a real model.
- **Owner direction:** Complete the remaining m01 checkpoints and test the real chat at the end of m01 after live provider qualification.
