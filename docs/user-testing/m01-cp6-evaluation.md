# m01 CP6 — Evaluation gate: review guide

- **Status:** Agent-verified, uncommitted; final m01 review deferred to CP8
- **Commit:** pending; no commit or push has been made
- **Time needed:** about 2 minutes
- **You need:** this guide and the CP6 evidence record; no command or key is required

## What was built

CP6 adds the epoch-style offline evaluation stage to the build gate. It runs fictional, deterministic scenarios through the real offline reasoning path, scores each group against its baseline, reports pass counts, scores, latency measurements and the overall verdict, and rejects a build when a scenario or group regresses.

The agent ran the complete gate and got a real `PASS` evaluation with 8 groups and 22 scenarios at an overall score of `1.000`. A separate isolated demonstration lowered one scenario and produced a non-zero gate failure naming `trace_integrity` and `trace-integrity:trace-complete-and-ordered`.

The evaluation is explicitly **mock/local**, using scripted provider fakes and fictional fixtures. It is not a live model-quality review. The final real Chat and Trace review is deferred to CP8 under Decision 0010.

## Review question

Please read the report card and regression output in [`docs/evidence/m01-cp6-evaluation.md`](../evidence/m01-cp6-evaluation.md). Answer only:

**Are the metrics and the regression signal understandable?**

## Your answer

| Question | Answer / notes |
| --- | --- |
| Are the metrics and regression signal understandable? | |

## Checkpoint verdict



_No Owner acceptance claim is made here. The final m01 review remains deferred to CP8._
