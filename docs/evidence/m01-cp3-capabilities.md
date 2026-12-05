# m01 CP3 — Capability manifest and health

- **Date:** 2026-12-05
- **Commit:** none; CP3 is agent-verified/uncommitted and commit pending Owner review. HEAD `d80ed92` on `milestone/m01-brain`.
- **Machine:** Windows laptop, local project `.venv`, Python 3.14.7. No other Python was installed or used.
- **Requirements covered:** child 7.1, 7.2, 7.3, 7.4, 7.5, 8.2, 8.5, 8.6, 9.1, 9.2, 9.3, 9.5, and checkpoint 1.1/1.2/3.2.

All results below are **local** or **mock**. No live model call, hosted provider call, credential use, or network access was used. No `.env` contents were read or printed.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `\.\.venv\Scripts\mellow-verify.exe` | local | exit 0; architecture PASS; tests PASS: `1304 passed, 2 skipped in 13.92s`; evaluation NOT AVAILABLE: `evaluation harness not built yet (m01 task 7.6)` |
| `\.\.venv\Scripts\mellow-verify.exe --strict` | local | exit 1 as designed; architecture PASS; tests PASS: `1304 passed, 2 skipped in 13.98s`; evaluation FAIL because unavailable stage counts as failure under `--strict` |
| `\.\.venv\Scripts\python.exe -m pytest -q` | local | exit 0; `1304 passed, 2 skipped in 15.05s` |
| `\.\.venv\Scripts\lint-imports.exe` | local | exit 0; analyzed 45 files and 82 dependencies; `Contracts: 5 kept, 0 broken.` |
| `\.\.venv\Scripts\python.exe -m pytest tests/unit/test_registry_and_manifest.py tests/unit/test_health_monitor.py tests/unit/test_queries.py tests/unit/test_m01_tools.py tests/unit/test_manifest.py tests/unit/test_tool_registry.py tests/unit/test_tool_health_ports.py -q` (run 1) | local/mock | exit 0; `70 passed in 0.38s` |
| Same CP3 focused command (run 2) | local/mock | exit 0; `70 passed in 0.48s` |
| Same CP3 focused command (run 3) | local/mock | exit 0; `70 passed in 0.48s` |
| Temporary `src/mellow/domain/tooling/_probe.py` importing `mellow.adapters.http_model`, then lint | local | exit 1; Rule 2 and Rule 3 BROKEN; `Contracts: 3 kept, 2 broken.` |
| Probe deleted; lint rerun | local | exit 0; `Contracts: 5 kept, 0 broken.` |
| Temporary `src/mellow/ports/_probe.py` importing `mellow.domain.self_model.manifest`, then lint | local | exit 1; Rule 1 BROKEN; `Contracts: 4 kept, 1 broken.` |
| Probe deleted; lint rerun | local | exit 0; `Contracts: 5 kept, 0 broken.` |
| `\.\.venv\Scripts\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | not run separately; the repository scan is included in the full suite, which passed. |
| Eight-pattern scan over 22 changed/untracked files | local | `files=22 patterns=8 hits=0` |
| `git check-ignore -v .env` | local | `.gitignore:2:.env .env` |
| `git status --short --untracked-files=all`, filtered for `.env` | local | `status-env-lines=0`; no `.env` path is tracked or reported. Filesystem `Test-Path .env` returned `True`; its contents were intentionally not inspected. |
| `scripts/guard.py` fake Groq key case | local | exit 2; blocked Groq API key pattern |
| `scripts/guard.py` `.env` path case | local | exit 2; blocked `.env` write |
| `scripts/guard.py` ordinary source case | local | exit 0; allowed |

## CP3 implementation inspection

The new capability, manifest, health, query, and port data models contain bounded identifiers, descriptions, permission categories, closed health/result states, safe short reason/error codes, schemas, timestamps, and structured mappings. They do not carry raw conversation fields, raw provider bodies, or provider exception text. Health monitor and query exception handlers return fixed safe status/error codes rather than exception strings.

The screen stub source imports only `__future__`, `Mapping`, the registry, and Tool/Health types. It contains no screenshot, clipboard, network, socket, OS capture, `PIL`, `pyautogui`, `win32`, `ctypes`, or subprocess imports. Its health is always unavailable with `not_implemented`; its invocation returns `screen_unavailable` without capture.

## Python 3.12/3.13 audit

The CP3 source and tests were read for version-sensitive APIs, exact exception assertions, and provider/error text leakage. Frozen dataclass tests use cross-version-safe `(AttributeError, TypeError)` assertions for non-field assignment; exact assertions otherwise target project-owned validation errors, cancellation, or fixed custom messages. No new Python-version defect was found by inspection. This is an audit, not a test. Python 3.12 and 3.13 were not installed or run. The next push's CI matrix is the real check.

## Evaluation run

Not run. The Evaluation Harness is m01 tasks 7.1–7.6. `mellow-verify` reports it as NOT AVAILABLE, and `--strict` correctly rejects the unavailable stage. No acceptance claim is made.

## Measurements

| Metric | Value | Runs | Notes |
| --- | --- | --- | --- |
| Full suite | 1304 passed, 2 skipped | 1 direct run; also verify and strict runs | Local Python 3.14.7; a sample, not a benchmark |
| CP3 focused suite | 70 passed | 3 | Stable result on all three local runs; a sample, not a benchmark |
| Architecture contracts | 5 kept, 0 broken | 2 clean reruns plus full gate | Local import-linter result |

## Property test failures

None. CP3 task 4.7 adds unit tests only; no CP3 property task was run and no counterexample or seed exists.

## Skipped or deferred checks

- Evaluation and baselines: deferred to m01 tasks 7.1–7.6.
- Python 3.12/3.13 execution and GitHub CI: not run on uncommitted CP3; next push is the real CI check.
- Live providers and model calls: no network or credentials used; live qualification is task group 9.
- No UI/manual interaction exists at CP3. Capability status is exercised only by tests.
- CP2's two HTTP contract skips remain unchanged (`http cannot produce configuration` and `http cannot produce unknown`).

## Known limitations

- The health monitor and manifest are implemented but not wired into a Core Service or reasoning loop yet.
- `screen_observation` is a registered unavailable stub, not screen understanding.
- CP2's trace privacy limitation remains: validated tool arguments can contain ordinary query text, and some identifier-like fields accept hyphenated words.
- The local `.env` file exists according to `Test-Path` but was not read, printed, modified, or included in status; only its ignore/status controls were checked.
- Only Python 3.14.7 ran locally. CI is not run on CP3 until the Owner permits commit/push after review.

## Verdict

This evidence demonstrates that CP3's registry, generated manifest, status tool, unavailable screen seam, health monitor, queries, focused tests, architecture rules, and secret/privacy checks pass locally in the uncommitted working tree.

It does **not** demonstrate a user-facing capability UI, a working reasoning loop, a real screen observation, live provider behavior, an evaluation score, Python 3.12/3.13 execution, GitHub CI, or Owner acceptance. CP3 remains agent-verified/uncommitted and awaits the Owner's review verdict.

## Owner review and verdict

- **Date:** 2026-12-06
- **Verdict:** Accept
- **Q1:** Accepted. Mellow must distinguish nonexistent, unavailable and available capabilities. The old ?I cannot see your screen; tell me what is there? behavior is not acceptable when a screen capability is registered.
- **Q2:** Accepted: `capability_status` and `screen_observation`.
- **Q3:** Accepted the recommendation: keep maximum useful structured health data internally and expose only relevant details in ordinary replies. Full diagnostics belong in the Trace Interface and later Dashboard.

The CP3 commit was created after this verdict, per Decision 0003.
