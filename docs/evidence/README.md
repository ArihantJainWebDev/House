# Verification evidence

One file per checkpoint and one per milestone acceptance: `mNN-cpN-<slug>.md` and `mNN-acceptance.md`.

An evidence record is the proof behind a claim. It contains real commands and real output. If a figure is not here, it may not appear in the README, a status report or a resume claim.

## Rules

- Record the exact command, not a paraphrase.
- Paste real results. Never fill in an expected value.
- Label every result **mock**, **local** or **live**.
- State the machine and build for any measurement.
- A single run is a sample, not a benchmark. Say which it is.
- Record failures and skipped checks, not only passes.

## Format

```markdown
# mNN CPn — <checkpoint name>

- **Date:** YYYY-MM-DD
- **Commit:** <sha> on <branch>
- **Machine:** Windows laptop, 12 GB RAM, RTX 3050 6 GB (state if different)
- **Requirements covered:** child A.B, A.C → parent X.Y

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `...` | mock | `N passed` |

## Evaluation run

Report-card output, pasted verbatim, or "not run" with the reason.

## Measurements

| Metric | Value | Runs | Notes |
| --- | --- | --- | --- |

## Property test failures

Seed, shrunk counterexample, and where the regression test now lives. "None" if none.

## Skipped or deferred checks

What was not verified, and why.

## Known limitations

Carried into the checkpoint report to the Owner.

## Verdict

What this checkpoint demonstrates. What it does **not** demonstrate. Not an acceptance claim.
```

## Records

| Checkpoint | Date | Commit | Verdict |
| --- | --- | --- | --- |
| [m01-cp0-foundation](m01-cp0-foundation.md) | 2026-12-05 | `checkpoint(m01): establish project foundation` | Agent-verified; Owner accepted the user test guide 2026-12-05 (T9 skipped). **GitHub CI failed on its first run** (run 47497360718, Python 3.12 and 3.13); see the addendum in the record |
| [m01-cp1-providers](m01-cp1-providers.md) | 2026-12-05 | `checkpoint(m01): add provider layer and fallback` | Agent-verified; Owner accepted 2026-12-05 (T7, the real-provider check, not run). Includes the fix for the CP0 CI defect, verified locally only. **CI on Python 3.12 failed 2 tests** (run 47504777738; 3.13 passed); the test-only fix is in the working tree, pending a push and a green CI run (Addendum 2) |
| [m01-cp2-trace](m01-cp2-trace.md) | 2026-12-06 | `checkpoint(m01): add trace persistence, live bus and replay` | Owner accepted; structured diagnostics and input/output/total token counts required |
| [m01-cp3-capabilities](m01-cp3-capabilities.md) | 2026-12-06 | `checkpoint(m01): add capability manifest and health checks` | Owner accepted; concise normal replies, full structured diagnostics internally |
| [m01-cp4-reasoning](m01-cp4-reasoning.md) | 2026-12-06 | `checkpoint(m01): implement single reasoning loop with tool calling` | Owner accepted; one reasoning path, unavailable distinction, structured Trace emphasis E |
| [m01-cp5-terminals](m01-cp5-terminals.md) | 2026-12-06 | `checkpoint(m01): add chat and trace terminals` | Owner accepted process/wiring; real chat-quality review deferred to CP8 |
| [m01-cp6-evaluation](m01-cp6-evaluation.md) | 2026-12-08 | pending | Agent-verified; offline evaluation PASS; no Owner acceptance claim; final m01 review deferred to CP8 |
| [m01-cp7-properties](m01-cp7-properties.md) | 2026-12-06 | pending | Agent-verified; 13 properties passed at 100 examples each; no Owner acceptance claim; final m01 review deferred to CP8 |

## CP5 repeated-message recovery note

The CP5 recovery fixed three local-process issues: Chat no longer reuses one `httpx.AsyncClient` across separate event loops, scripted demo wiring repeats its deterministic response for sequential requests, and Trace CLI tracks sequence numbers per trace ID. The 2026-12-08 rerun sent three fictional messages through the real local process path; each produced streamed text and completion, each rendered a distinct trace ID, no provider/internal error appeared, and cleanup passed. Scripted mode is mock/local, not a live provider. Actual Windows terminal rendering remains Owner judgment, and live providers remain unverified.
