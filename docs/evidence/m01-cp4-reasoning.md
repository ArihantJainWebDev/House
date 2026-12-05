# m01 CP4 — Single reasoning loop and context

- **Date:** 2026-12-05
- **Commit:** none; CP4 is agent-verified/uncommitted and commit pending Owner review. HEAD `246feee` on `milestone/m01-brain`.
- **Machine:** Windows laptop, project-local `.venv`, Python 3.14.7. No other Python was installed or used.
- **Requirements covered:** child 5.1, 5.2, 5.3, 5.4, 5.5, 5.6 and checkpoint requirements 1.1, 1.2, 3.2.

All results below are **local** or **mock**. The scripted provider, temporary SQLite stores and fictional prompts are **mock**; pytest, import-linter and repository controls are **local**. No result is **live**. No network access, live model call, credential use or `.env` read/print was used. The `.env` file was checked only for ignore/status controls.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `& '.\\.venv\\Scripts\\mellow-verify.exe'` | local/mock | exit 0; architecture PASS with `6 kept, 0 broken`; tests PASS: `1346 passed, 2 skipped in 11.86s`; evaluation `NOT AVAILABLE: evaluation harness not built yet (m01 task 7.6)` |
| `& '.\\.venv\\Scripts\\python.exe' -c "from importlinter.cli import lint_imports_command; lint_imports_command()" --config pyproject.toml` | local | exit 0; `Analyzed 48 files, 101 dependencies`; `Contracts: 6 kept, 0 broken.` |
| `& '.\\.venv\\Scripts\\python.exe' -m pytest tests\\architecture\\test_layers.py -q` | local | exit 0; `6 passed in 2.68s` |
| `& '.\\.venv\\Scripts\\python.exe' -m pytest -q` | local/mock | exit 0; `1346 passed, 2 skipped in 12.14s` |
| CP4 focused pytest command, run 1 | local/mock | exit 0; `42 passed in 0.83s` |
| CP4 focused pytest command, run 2 | local/mock | exit 0; `42 passed in 0.82s` |
| CP4 focused pytest command, run 3 | local/mock | exit 0; `42 passed in 0.69s` |
| `$env:PYTHONIOENCODING='cp1252'; & '.\\.venv\\Scripts\\python.exe' -m pytest -q` | local/mock | exit 0; `1346 passed, 2 skipped in 14.38s` |
| `& '.\\.venv\\Scripts\\python.exe' -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | exit 0; `20 passed in 0.69s` |

The focused CP4 command was:

```text
.\\.venv\\Scripts\\python.exe -m pytest tests/unit/test_time_context.py tests/unit/test_context_assembler.py tests/unit/test_reasoning_loop.py tests/integration/test_reasoning_trace.py tests/integration/test_reasoning_loop.py tests/integration/test_routing_paraphrases.py -q
```

## Architecture probes

| Probe | Kind | Result |
| --- | --- | --- |
| Temporary `src/mellow/application/_probe.py` importing `mellow.adapters.http_model`, then lint | local | exit 1; Rule 3 BROKEN; `Contracts: 4 kept, 1 broken.` The clean application-to-adapter violation was reported as `mellow.application._probe -> mellow.adapters.http_model`. |
| Probe removed, lint rerun | local | exit 0; `Contracts: 5 kept, 0 broken.` |
| Temporary `src/mellow/interfaces/_probe.py` importing `mellow.domain.tooling.registry`, then lint | local | exit 1; `Rule 1a: interfaces do not import domain directly BROKEN`; `Contracts: 5 kept, 1 broken.` The violation was reported as `mellow.interfaces._probe -> mellow.domain.tooling.registry (l.1)`. |
| Interface probe removed, lint rerun | local | exit 0; all six contracts KEPT; `Contracts: 6 kept, 0 broken.` |

The original gap was that Rule 1's layers contract allowed a direct interface-to-domain skip. The architecture-only remediation adds the explicit Rule 1a forbidden contract and tests it in the throwaway violating package. Both probes were removed and no `_probe.py` remains. The strict architecture rule is now enforced.

## Secret and privacy checks

| Check | Kind | Result |
| --- | --- | --- |
| Repository secret test | local | `20 passed in 0.69s` |
| Eight-pattern scan over changed/untracked files | local | `files=13 patterns=8 hits=0` |
| `git check-ignore -v .env` | local | `.gitignore:2:.env .env` |
| `Test-Path .env` plus status filtering | local | `env_exists=True env_status_lines=0`; contents were not inspected or printed |
| Guard fake Groq key | local | exit 2; blocked `gsk_aaa...` Groq key pattern |
| Guard `.env` path | local | exit 2; blocked `.env` write |
| Guard ordinary source | local | exit 0; allowed ordinary source |

The reasoning trace tests inspect the real persisted trace and assert that fictional prompt text and reply text do not appear in its representation. Trace data records shape and diagnostics: input character count, context/message counts, offered tool names, model metadata, reply chunk sizes, tool names/validated arguments/status/duration and terminal outcomes. The CP2 limitation remains: validated tool arguments are bounded JSON and may contain ordinary query text; this is not claimed to be absent.

The CP4 gate finding was remediated after review. The old Rule 1 layers contract allowed a direct `interfaces -> domain` skip. `pyproject.toml` now adds the explicit forbidden contract `Rule 1a: interfaces do not import domain directly`, and the architecture tests include that contract in their six-rule set and deliberately violate it in the throwaway package. No product source was changed.

## CP4 implementation reading

The new code and tests were read for the requested Python 3.12/3.13 audit and for exact exception assertions. The CP4 files use project-owned `ValidationError`/typed-result paths and fixed result codes, not version-sensitive standard-library exception messages. No `sys.version` branching or exact standard-library exception assertion was found in the focused CP4 tests. `ContextAssembler` validates the token budget and retains recent turns only when they fit; `ReasoningLoop` offers available registry tools, validates JSON arguments through the registry, bounds tool rounds, closes provider streams, emits trace stages, and distinguishes complete/incomplete/cancelled/failed outcomes. `TimeContextProvider` reads the injected UTC clock once, converts using configured `ZoneInfo`, tracks elapsed time per instance and emits no instruction to mention elapsed time.

This is a **reading audit**, not a test on Python 3.12 or 3.13. Local execution was Python 3.14.7 only, following Decision 0006. CP3 CI was not checked in this session; if an earlier CI run is still in progress, its result was not observed. No green CI claim is made.

## Evaluation run

**NOT AVAILABLE.** The Evaluation Harness is m01 tasks 7.1–7.6 and has not been built. No Scenario group score, baseline, report card or acceptance claim exists. The non-strict gate reports unavailable; strict mode fails only for that unavailable stage.

## Measurements

| Metric | Value | Runs | Notes |
| --- | --- | --- | --- |
| Full offline suite | `1346 passed, 2 skipped` | direct pytest, verify and strict runs; cp1252 rerun | Local Python 3.14.7; a sample, not a benchmark |
| CP4 focused suite | `42 passed` | 3 | `0.83s`, `0.82s`, `0.69s`; local/mock sample, not a benchmark |
| Architecture contracts | `6 kept, 0 broken` | clean post-remediation gate and probe rerun | Local import-linter result; direct interface-to-domain probe was `5 kept, 1 broken` with Rule 1a BROKEN |
| Secret pattern scan | `0 hits` | 13 changed/untracked files × 8 patterns | Local repository scan |

## Property test failures

None. CP4 task 5.5/5.6 adds integration tests, not a property-based task. No property test was run and no seed or counterexample exists.

## Skipped or deferred checks

- Evaluation harness, scenarios and baselines: deferred to m01 tasks 7.1–7.6; evaluation is NOT AVAILABLE.
- Python 3.12/3.13 execution and CI: not run locally; only a source/test reading audit was performed.
- CP3 CI status: not checked or observed in this session.
- Hosted providers, live model routing, UI, Chat terminal and Trace terminal: not built or exercised until later tasks.
- No production source or test defect was found by the gate, so no source/test fix was made.
- The interface-to-domain negative probe did not break Rule 1 under the current import-linter contract; this is reported rather than silently treated as a pass.

## Known limitations

- CP4 proves one deterministic native tool-calling path with scripted fakes. It does not measure live hosted-model tool selection or provider quality.
- `screen_observation` is registered and correctly reported unavailable; no screen capture or screen understanding exists.
- Trace events do not contain prompt/reply bodies by design. Bounded tool arguments may contain ordinary query text, as documented in CP2 and Decision 0007's Owner review.
- There is no user-facing UI, Core API, live Trace terminal or launcher yet.
- Only Python 3.14.7 ran locally. Python 3.12/3.13 remain CI-only targets and were not verified here.
- The working tree includes task-tool changes to `tasks.md` and `tasks.meta.json`; this task did not edit either file. CP4 files remain uncommitted pending Owner review.

## Verdict

This evidence demonstrates local and mock verification of the CP4 time context, bounded context assembly, single reasoning loop, native tool-call handling, tool validation/bounds, unavailable screen behavior, cancellation/truncation outcomes, trace wiring and paraphrase test fixtures. It records the full gate, strict evaluation limitation, focused stability runs, encoding rerun, privacy controls and architecture probe outcomes.

It does **not** demonstrate live model routing, a UI, terminal interfaces, the evaluation harness, Python 3.12/3.13 execution, CI status, or Owner acceptance. This is not an acceptance claim. CP4 remains agent-verified/uncommitted and awaits the Owner's review.

## Owner review and verdict

- **Date:** 2026-12-06
- **Verdict:** Accept
- **Q1:** Yes. One reasoning path for every wording, including screen questions.
- **Q2:** Yes. Distinguish nonexistent, registered-but-unavailable and available capabilities.
- **Q3:** E. Show all useful structured information, emphasizing errors, fallbacks, tool calls, latency and token usage.

The CP4 commit was created after this verdict, per Decision 0003.


## CP4 recovery addendum: task 5.7

- **CI run:** `47523731758` failed on Python 3.12 only with `tests/unit/test_context_assembler.py::test_assembled_context_is_frozen_and_slotted`; the result was `1 failed, 1345 passed, 2 skipped`. Python 3.13 passed.
- **Cause:** This is another version-dependent non-field assignment assertion on a frozen, slotted dataclass. Python 3.12 can raise `TypeError: super(type, obj): obj must be an instance or subtype of type` for the unknown-attribute assignment path.
- **Fix:** Test-only. The real field mutation continues to require `dataclasses.FrozenInstanceError`; unknown-attribute assignment accepts `(AttributeError, TypeError)` and asserts that the attribute was not set. The test also asserts the slotted object has no `__dict__`. Production code was not changed.
- **Audit:** The complete `test_context_assembler.py` file had no other version-dependent exact exception assertions or frozen/slotted unknown-attribute assignments. The CP4 tests under `tests/integration/` had no matching pattern.
- **Local verification:** The fix was verified locally with Python 3.14.7 only. Python 3.12 was not run locally. The next CI run proves the cross-version result.

This addendum does not change the Owner's CP4 answers or verdict.
