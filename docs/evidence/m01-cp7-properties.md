# m01 CP7 — correctness properties

- **Date:** 2026-12-06
- **Status:** Agent-verified, committed and pushed automatically under Decision 0010; final m01 review deferred to CP8
- **Commit:** `ea276274a4f1afba09c66746b620ea86a9cdb785` (`checkpoint(m01): verify m01 correctness properties`)
- **Remote head at checkpoint:** `ea276274a4f1afba09c66746b620ea86a9cdb785` on `origin/milestone/m01-brain`
- **Machine:** Windows, project `.venv`, Python 3.14.7
- **Branch:** `milestone/m01-brain`
- **Requirements covered:** 1.1, 1.2, 3.2, 4.4–4.6, 5.4, 6.1–6.6, 7.2–7.4, 8.2, 8.5, 8.7, 9.2–9.5, 10.4
- **Result kinds:** property tests and the offline gate are **mock/local**. They use fictional inputs, scripted provider fakes, temporary local stores and no hosted provider. No `.env` contents or credentials were read.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_provider_fallback.py` | mock/local | `100 passing, 0 failing, 6 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_no_secret_leak.py` | mock/local | `100 passing, 0 failing, 0 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_model_call_traced.py` | mock/local | `100 passing, 0 failing, 78 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_trace_order.py` | mock/local | `100 passing, 0 failing, 0 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_trace_replay.py` | mock/local | `100 passing, 0 failing, 10 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_tools_equal_manifest.py` | mock/local | `100 passing, 0 failing, 10 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_manifest_completeness.py` | mock/local | `100 passing, 0 failing, 19 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_tool_invocation_traced.py` | mock/local | `100 passing, 0 failing, 0 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_health_degrades_safely.py` | mock/local | `100 passing, 0 failing, 12 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_health_transitions.py` | mock/local | `100 passing, 0 failing, 7 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_timestamps.py` | mock/local | `100 passing, 0 failing, 0 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_truncated_incomplete.py` | mock/local | `100 passing, 0 failing, 16 invalid`; `1 passed` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q --hypothesis-show-statistics tests\\property\\test_eval_gate_faithful.py` | mock/local | `100 passing, 0 failing, 29 invalid`; `1 passed` |
| Combined 13-file property command with `--hypothesis-show-statistics` | mock/local | exit `0`; `13 passed`; each property remained configured for `100` passing examples |
| `.\\.venv\\Scripts\\mellow-verify.exe --strict` | local | exit `0`; architecture PASS, tests PASS, evaluation PASS |
| `.\\.venv\\Scripts\\python.exe -m pytest -q` | local | `1452 passed, 2 skipped, 1 warning in 106.03s` |
| `.\\.venv\\Scripts\\lint-imports.exe` | local | exit `0`; `Analyzed 60 files, 164 dependencies`; `6 kept, 0 broken` |

The property files produced no failing examples or Hypothesis failure seeds. The `invalid` counts above are generator rejections, not failed examples; every property reached its configured `100 passing` examples.

## Evaluation run

The strict `mellow-verify` run produced this real offline report card:

```text
EVAL RUN #offline-run build m01-offline 2026-01-01T00:00:00Z
GROUP  PASS/TOTAL  SCORE  DELTA  LATENCY P50/P95 MS  TOKENS AVG/TOTAL  VERDICT
capability_manifest  1/1       1.000  NOT_AVAILABLE  158.62/158.62             —/—          PASS
health_isolation  2/2       1.000  NOT_AVAILABLE  48.21/54.25             —/—          PASS
paraphrase_routing  10/10       1.000  NOT_AVAILABLE  64.43/108.88             —/—          PASS
provider_fallback  2/2       1.000  NOT_AVAILABLE  85.84/114.60             —/—          PASS
stream_completion  2/2       1.000  NOT_AVAILABLE  81.78/103.28             —/—          PASS
trace_integrity  2/2       1.000  NOT_AVAILABLE  62.72/70.43             —/—          PASS
trace_safety  2/2       1.000  NOT_AVAILABLE  52.18/54.39             —/—          PASS
unavailable_screen  1/1       1.000  NOT_AVAILABLE  56.90/56.90             —/—          PASS
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

All eight groups passed their recorded `1.000` baselines. Token measurements were unavailable because the scripted provider supplies none. Latencies are local scenario-run measurements, not a production benchmark.

## Python matrix

| Interpreter | Status | Reason |
| --- | --- | --- |
| Project `.venv` Python 3.14.7 | PASS | Individual properties, combined properties, full suite, architecture lint and strict gate ran successfully |
| External Python 3.12 | Skipped | Installed, but `pytest` is not installed; no network packages were installed |
| External Python 3.13 | Skipped | Installed, but `pytest` is not installed; no network packages were installed |

## Property test failures

None. No counterexample or failure seed was produced.

## Secret scan and scope checks

The tracked-file secret test was included in the full suite and passed. The checkpoint documentation and property files contain no credentials. `.env` was not read or modified. The staged/changed-file scan and `git diff --check` were run before commit.

## Skipped or deferred checks

- External Python 3.12 and 3.13 execution was skipped because their installations lack the project test dependencies. Dependencies were not installed from the network.
- Live hosted-provider qualification, local-model qualification, and real model-quality measurements were not run. They belong to CP8.
- Owner Chat/Trace quality review was not requested. Decision 0010 defers it until CP8.
- The existing Starlette deprecation warning remains.

## Known limitations

CP7 proves the 13 design invariants against generated fictional inputs and the deterministic offline build gate. It does not prove hosted-provider behavior, live tool-call accuracy, production latency, token usage, or milestone acceptance. The final real Chat and Trace review remains deferred to CP8. This record makes no Owner acceptance claim.

## Verdict

All 13 CP7 correctness properties passed with at least 100 Hypothesis examples each. The combined property suite, full offline pytest suite, architecture lint, and strict `mellow-verify` gate passed. CP7 is agent-verified under Decision 0010; it does not demonstrate live provider quality or Owner acceptance.
