# User test guides

One guide per checkpoint: `mNN-cpN-<slug>.md`. The Owner runs it by hand, so each checkpoint is checked three ways:

| Layer | Who | How |
| --- | --- | --- |
| Logical | Tests | Unit, property, contract, integration, architecture, evaluation |
| Agent | Kiro | `mellow-verify`, diff and secret scan, evidence record |
| User | The Owner | This guide, run on the Owner's machine and keys |

A checkpoint is **user-verified** only after the Owner's answers are recorded in its guide and the verdict is not Reject. It is **committed** only after that verdict: the commit and push happen after the Owner's test, never before (Decision 0003). The agent never fills in the Owner's answers.

## The command

> **"Run up to checkpoint N"** — Kiro executes every unfinished task through checkpoint N in dependency order, runs the checkpoint gate, writes the journal entry, evidence record and this guide, and stops with the work uncommitted. It does not commit or push, and it does not start checkpoint N+1. The commit and push follow the Owner's verdict.

## Checkpoint status

| Status | Meaning |
| --- | --- |
| In progress | Tasks are still being built |
| Agent-verified | Gate passed, evidence and guide written. Uncommitted. Awaiting the Owner |
| User-verified | Owner ran the guide and the verdict is Accept or Accept with notes. Still uncommitted |
| Committed | Committed and pushed after the Owner's verdict |
| User-rejected | Owner found a defect. Fix, re-run the gate, update the guide, retest |

## Guide format

```markdown
# mNN CPn — <checkpoint name>: user test guide

- **Status:** Agent-verified, awaiting Owner
- **Commit:** pending: committed after you test (then `<sha>` on `<branch>`)
- **Time needed:** about N minutes
- **You need:** what must be installed, running or configured

## What was built

Plain language: what exists now that did not before, and what does not exist yet.

## Setup

Exact commands, copyable, from a clean state. Where a step uses your real keys, it says so.

## Tests

### T1 — <what is being tested>

**Do:** exact command or action.
**Expect:** exactly what you should see.
**Why it matters:** the requirement or risk this checks.
**Answer I need:** one of the answer types below.

## Things that should NOT work yet

Behaviour that is deliberately absent. Seeing it absent is a pass.

## Your answers

| Test | Result | What you saw / pasted output |
| --- | --- | --- |
| T1 | | |

## Checkpoint verdict

Accept / Accept with notes / Reject — and any notes. Written by the Owner.
```

## Answer types

Every test names the answer it needs, so replies stay short and checkable.

| Type | You send back |
| --- | --- |
| **PASS / FAIL** | The word, plus for FAIL what you saw versus what was expected |
| **PASTE** | The command's output, copied verbatim. Remove any key first |
| **YES / NO** | One word for a direct question, for example "did two terminals open?" |
| **DESCRIBE** | A sentence or two on what you saw or how it felt, for things a test cannot judge |
| **SCREENSHOT** | An image, for anything visual. Crop out keys and personal content |
| **TIME** | A number you measured, for example how long a reply took to start |

A single line is enough. A bare "all pass" is accepted only when the guide has no PASTE, DESCRIBE or SCREENSHOT tests.

## Rules

- Never paste a real API key. If output might contain one, redact it before sending.
- Guides use fictional data. Do not test with real passwords, private documents or personal messages.
- Each guide ends with **Things that should NOT work yet**, so a missing feature is not mistaken for a bug, and an unfinished feature is never mistaken for a working one.
- A failed user test is a defect. It gets a regression test that fails without the fix, as with any bug.
- Record Owner answers verbatim. If an answer changes scope, route it through the scope-change path in working rules.

## Index

| Guide | Status | Verdict |
| --- | --- | --- |
| [m01-cp0-foundation](m01-cp0-foundation.md) | User-verified, committed (GitHub CI failed on its first run; see the addendum in the guide) | Accept |
| [m01-cp1-providers](m01-cp1-providers.md) | User-verified, committed | Accept (T7 not run) |
| [m01-cp2-trace](m01-cp2-trace.md) | User-verified, committed | Accept |
| [m01-cp3-capabilities](m01-cp3-capabilities.md) | User-verified, committed | Accept |
| [m01-cp4-reasoning](m01-cp4-reasoning.md) | User-verified, committed | Accept |
| [m01-cp5-terminals](m01-cp5-terminals.md) | User-verified, committed | Accept with limits |
| [m01-cp6-evaluation](m01-cp6-evaluation.md) | Agent-verified, uncommitted | Pending Owner review |
| [m01-cp7-properties](m01-cp7-properties.md) | Agent-verified, committed automatically under Decision 0010 | Final m01 review deferred to CP8 |

## CP5 repeated-message recovery note

The CP5 guide's one-command scripted demo now supports sequential fictional messages. The recovery keeps Chat requests on one client event loop, repeats the local scripted response, and renders Trace sequence numbers separately for each trace ID. The guide asks the Owner to observe streamed text, completion, a distinct trace ID for each message, and clean shutdown. Scripted mode is mock/local; actual Windows terminal rendering remains Owner judgment, and live providers are unverified.
