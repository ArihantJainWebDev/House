# m01 CP6 — Evaluation regression gate

- **Date:** 2026-12-08
- **Status:** Agent-verified, uncommitted; final m01 review deferred to CP8
- **HEAD before documentation:** `c6b77ed` on `milestone/m01-brain`
- **Machine:** Windows, project `.venv`, Python 3.14.7
- **Requirements covered:** 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 3.2
- **Result kinds:** offline evaluation is **mock/local** with fictional fixtures and scripted provider fakes. No `.env` was read, no credentials were used, and no network/live provider was used.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.\\.venv\\Scripts\\mellow-verify.exe` | local | exit 0; architecture PASS, `6 kept, 0 broken`; tests PASS, `1439 passed, 2 skipped, 1 warning in 80.43s`; evaluation PASS |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | local | exit 0; architecture PASS, tests PASS, evaluation PASS |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | local | `1439 passed, 2 skipped, 1 warning` |
| `.\\.venv\\Scripts\\lint-imports.exe` | local | exit 0; `Analyzed 60 files, 164 dependencies`; `6 kept, 0 broken` |
| `.\\.venv\\Scripts\\python.exe -m pytest tests/unit/test_eval_gate.py -q`, run 1 | local | `4 passed in 5.55s` |
| Same CP6 evaluation test command, run 2 | local | `4 passed in 5.34s` |
| Same CP6 evaluation test command, run 3 | local | `4 passed in 4.85s` |
| `.\\.venv\\Scripts\\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | exit 0; no secret-test failures reported |
| `scripts/guard.py` ordinary documentation payload | local | exit 0, allowed |
| `scripts/guard.py` `.env` path payload | local | exit 2, blocked |
| `git check-ignore -v .env` | local | `.gitignore:2:.env` |

The full suite emitted one existing `StarletteDeprecationWarning` from `tests/integration/test_interfaces.py` for `httpx` with `starlette.testclient`.

## Evaluation report card

The following is pasted from the real `mellow-verify` evaluation stage:

```text
EVAL RUN #offline-run build m01-offline 2026-01-01T00:00:00Z
GROUP  PASS/TOTAL  SCORE  DELTA  LATENCY P50/P95 MS  TOKENS AVG/TOTAL  VERDICT
capability_manifest  1/1       1.000  NOT_AVAILABLE  334.24/334.24             —/—          PASS
health_isolation  2/2       1.000  NOT_AVAILABLE  76.96/95.78             —/—          PASS
paraphrase_routing  10/10       1.000  NOT_AVAILABLE  86.20/119.77             —/—          PASS
provider_fallback  2/2       1.000  NOT_AVAILABLE  66.95/73.45             —/—          PASS
stream_completion  2/2       1.000  NOT_AVAILABLE  90.29/115.51             —/—          PASS
trace_integrity  2/2       1.000  NOT_AVAILABLE  83.96/113.28             —/—          PASS
trace_safety  2/2       1.000  NOT_AVAILABLE  82.96/85.73             —/—          PASS
unavailable_screen  1/1       1.000  NOT_AVAILABLE  115.32/115.32             —/—          PASS
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

`NOT_AVAILABLE` in the DELTA column means this isolated run had no previous persisted run to compare against. It is not the evaluation verdict. The evaluation verdict is real `PASS`.

## Groups, scenarios and baselines

All eight registered groups passed their recorded baseline of `1.000`:

| Group | Scenarios | Result | Baseline |
| --- | --- | --- | --- |
| `capability_manifest` | `manifest-registered-availability` | 1/1, 1.000 | 1.000 |
| `health_isolation` | `health-timeout-isolated`, `health-error-isolated` | 2/2, 1.000 | 1.000 |
| `paraphrase_routing` | `route-capability-01`–`05`, `route-screen-01`–`05` | 10/10, 1.000 | 1.000 |
| `provider_fallback` | `fallback-retryable-then-success`, `fallback-fatal-stops` | 2/2, 1.000 | 1.000 |
| `stream_completion` | `stream-normal-completion`, `stream-truncated-incomplete` | 2/2, 1.000 | 1.000 |
| `trace_integrity` | `trace-complete-and-ordered`, `trace-replay-shape` | 2/2, 1.000 | 1.000 |
| `trace_safety` | `trace-redacts-configured-secret`, `trace-redacts-body-and-authorization` | 2/2, 1.000 | 1.000 |
| `unavailable_screen` | `screen-registered-but-unavailable` | 1/1, 1.000 | 1.000 |

The report has no token measurements because the scripted offline provider supplies none. Latencies are local scenario-run measurements, not a production benchmark.

## Deliberate regression demonstration

No committed source or scenario asset was edited. A one-process Python monkeypatch replaced the scorer for `trace-complete-and-ordered` with a temporary scorer returning `0.0` and `passed=False`; the real `run_offline_evaluation()` and `evaluate_gate()` path then ran unchanged.

The isolated gate output was:

```text
trace_integrity  1/2       0.500  NOT_AVAILABLE  ...  FAIL
OVERALL score 0.938 verdict FAIL
GATE_VERDICT=fail
FAILING_GROUPS=trace_integrity
FAILING_TESTS=trace_integrity:trace-complete-and-ordered
PYTHON_EXIT_CODE=0
Exit Code: 1
```

The final shell exit was non-zero (`1`). The temporary monkeypatch ended with that process; no file or fixture was left behind. This proves that a lowered scenario score rejects the build and names both its group and scenario.

## Persistence, cleanup and security checks

- Default `run_offline_evaluation()` returned `DEFAULT_VERDICT=pass`; before and after listing of `evals/runs` was empty. The default gate does not write repository run output. Explicit persistence paths remain covered by the existing persistence tests.
- Architecture lint passed after cleanup. A repository search found `ARCHITECTURE_PROBES_REMAINING=0` under `src`.
- The tracked-file secret suite passed. The guard allowed ordinary documentation and blocked a `.env` path. `.env` remained ignored.
- No `.env` access, provider key, network call, or live provider check occurred.

## Python matrix

| Interpreter | Status | Reason |
| --- | --- | --- |
| Project `.venv` Python 3.14.7 | PASS | Full suite, gate and CP6 stability runs executed |
| System Python 3.12 | Skipped | Interpreter is installed, but no dependency-complete project environment was available |
| System Python 3.13 | Skipped | Interpreter is installed, but no dependency-complete project environment was available |

## Known limitations

- This is a deterministic offline evaluation using fictional scenarios and a scripted provider. It does not measure real model quality, hosted-provider behavior, live routing accuracy, or production latency/token usage.
- No Owner acceptance claim is made here. Per Decisions 0005 and 0010, CP6 receives a short review guide; final real Chat/Trace quality review is deferred to CP8.
- GitHub Actions was not run in this task.
- The existing Starlette deprecation warning remains.
- The working tree contains pre-existing unstaged CP6 implementation and task-metadata changes. This task did not edit `tasks.md` or `tasks.meta.json`, did not stage anything, and did not commit or push.

## Verdict

CP6 demonstrates a real PASS evaluation stage, baseline comparison, report-card output, stable focused gate tests, and a deliberate regression that rejects and names the failing group and scenario. It does not demonstrate live provider quality or milestone acceptance. The final m01 review remains deferred to CP8.
