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
| [m02-cp0-foundation](m02-cp0-foundation.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; M02 foundation established |
| [m02-cp1-storage](m02-cp1-storage.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; encrypted append-only storage |
| [m02-cp2-memory-controls](m02-cp2-memory-controls.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; memory service, Owner controls, private mode, extraction |
| [m02-cp3-profile-topics](m02-cp3-profile-topics.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; profile projection and topic pause/resume |
| [m02-cp4-retrieval-scale](m02-cp4-retrieval-scale.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; retrieval, token budgeting, scale benchmark |
| [m02-cp5-sensitivity](m02-cp5-sensitivity.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; sensitivity gate and secret locality |
| [m02-cp6-offline-routing](m02-cp6-offline-routing.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; quota ledger and offline local routing |
| [m02-cp7-backup](m02-cp7-backup.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; encrypted backup and restore |
| [m02-cp8-controls-api](m02-cp8-controls-api.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; memory controls API and registered tools |
| [m02-cp9-evaluation](m02-cp9-evaluation.md) | 2026-12-24 | pushed `cfeed47` | Agent-verified; M02 evaluation scenarios, report card, acceptance evidence integration |
| [m02-cp10-properties](m02-cp10-properties.md) | 2026-12-24 | `cfeed47` `checkpoint(m02): verify memory correctness properties` | Agent-verified; all 12 correctness properties pass at ≥100 examples each; not Owner-accepted |
| [m02-acceptance](m02-acceptance.md) | 2026-12-24; accepted 2026-12-27 | `89fd66d` (accepted code `02e5370`) | **Owner-accepted 2026-12-27** ("Yep works nicely now" / "I think its accepted,"); agent-verified clean install gate, final offline suite (1823 passed, 3 skipped, 10 deselected), all 12 properties, evaluation harness, O1/O2/O3 benchmark evidence, acceptance demonstrations, and post-CP11 product-path corrections |

## CP5 repeated-message recovery note

The CP5 recovery fixed three local-process issues: Chat no longer reuses one `httpx.AsyncClient` across separate event loops, scripted demo wiring repeats its deterministic response for sequential requests, and Trace CLI tracks sequence numbers per trace ID. The 2026-12-08 rerun sent three fictional messages through the real local process path; each produced streamed text and completion, each rendered a distinct trace ID, no provider/internal error appeared, and cleanup passed. Scripted mode is mock/local, not a live provider. Actual Windows terminal rendering remains Owner judgment, and live providers remain unverified.
