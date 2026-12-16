# m01 Acceptance Report

- **Date:** 2026-12-17
- **Milestone:** m01-brain
- **Status:** Ready for Owner review (not yet accepted)
- **Requirements covered:** All m01 requirements (1–10)

## Executive Summary

m01-brain delivers a tested Python Core Service that:
- Holds one streaming conversation through a single Reasoning Loop
- Calls free models through a replaceable Provider Layer
- Emits a live trace to a second terminal
- Knows its own capabilities from a generated manifest
- Reports component health
- Is gated on every build by an epoch-style Evaluation Harness

**Brain Model Selection:** Groq `openai/gpt-oss-120b` (Owner-directed selection, per Decision Record 0011)

## Automated Verification Results

### Offline Test Suite

| Stage | Result | Details |
| --- | --- | --- |
| Architecture | PASS | 6 layer contracts kept, 0 broken |
| Tests | PASS | 1460 passed, 2 skipped, 10 deselected, 1 warning in 43.48s |
| Evaluation | PASS | Overall score 1.000, verdict PASS |

### Final Offline Verification

A final local gate was run after the engineering fixes with the project virtual environment (`Python 3.14.7`): architecture `6 kept, 0 broken`, tests `1460 passed, 2 skipped, 10 deselected, 1 warning in 43.48s`, and evaluation `OVERALL score 1.000 verdict PASS`. Python 3.12.10 and 3.13.17 are installed on the machine but do not have pytest or the project dependencies, so no cross-version test run was attempted and no packages were installed.

The focused regression suite also passed: `106 passed, 1 warning in 7.81s` covering settings propagation, session context, Chat and Trace rendering, launcher, wiring and real-process smoke.

## Manual Acceptance Test (Two-Terminal)

The Owner should perform this manual test to verify the two-terminal experience:

### Prerequisites

1. Set environment variables in `.env`:
   ```
   MELLOW_CHAT_MODELS=groq:openai/gpt-oss-120b
   GROQ_API_KEY=<your Groq API key>
   MELLOW_TIMEZONE=America/New_York
   ```

2. Install the package (editable or non-editable)

### Test Steps

**Terminal 1: Launch Mellow**
```bash
mellow
```

Expected behavior:
- Core Service starts
- Chat terminal opens
- Trace terminal opens (second window)
- Both terminals show ready state

**Terminal 1: Chat Interaction**
Type a message and press Enter:
```
Hello, what can you do?
```

Expected behavior:
- Reply streams in Chat terminal and normal completion returns to the prompt without a `[completed: stop]` marker
- Trace terminal shows live events (input.received, context.assembled, model.call, reply.streaming, reply.completed). The persisted trace retains the underlying reply.delta events.
- No API keys or raw provider bodies appear in either terminal

**Terminal 1: Cancel (optional)**
During a reply, press Ctrl+C to cancel.

Expected behavior:
- Stream stops
- Terminal shows "incomplete" or "cancelled"
- Terminal returns to input-ready state

**Terminal 1: Exit**
Type `exit` or press Ctrl+D to exit.

### Test Results Checklist

| Test | Pass | Notes |
| --- | --- | --- |
| Two terminals appear | ☐ | |
| Reply streams in Chat terminal | ☐ | |
| Trace events stream in Trace terminal | ☐ | |
| No secrets visible | ☐ | |
| Cancel returns to input-ready | ☐ | |
| Exit shuts down cleanly | ☐ |

## Known Limitations (Out of Scope for m01)

The following features are **not implemented** in m01:

- **Memory:** No persistent conversation history or personal memory extraction
- **Vision:** Screen stub reports unavailable; no screenshot capture
- **Dashboard:** No web UI
- **Avatar:** No ghost overlay
- **Voice:** No speech recognition or synthesis
- **External actions:** No browser or OS automation
- **Encryption:** No data encryption at rest
- **Semantic retrieval:** No embeddings or vector search

These are planned for future milestones (m02+).

## Verified m01 Capabilities

| Capability | Status | Evidence |
| --- | --- | --- |
| Streaming chat | Verified | Unit tests, integration tests, property tests |
| Provider fallback | Verified | Property test P1, contract tests |
| Two-terminal trace | Verified | Integration tests |
| Capability manifest | Verified | Property tests P6, P7 |
| Tool registry | Verified | Integration tests |
| Reasoning loop | Verified | Integration tests, property tests |
| Health checks | Verified | Property tests P9, P10 |
| Time awareness | Verified | Property test P11 |
| Evaluation harness | Verified | Property test P13 |
| Secret safety | Verified | Property test P2 |
| Trace integrity | Verified | Property tests P4, P5 |

## Decision Records

| # | Decision | Status |
| --- | --- | --- |
| 0011 | Brain model selection — Groq `openai/gpt-oss-120b` | Accepted |

## Acceptance Sign-off

**Owner acceptance required.** The milestone is ready for review but not accepted until the Owner records acceptance in this document.

- [ ] Owner has run the two-terminal manual test
- [ ] Owner has verified capabilities meet m01 scope
- [ ] Owner has reviewed known limitations
- [ ] Owner signs acceptance below

**Owner signature:** _______________________
**Date:** _______________________

## Notes for Owner

1. Groq free tier has a 200K tokens/day limit
2. No fallback provider is configured; if Groq is unavailable, the chat will show a typed error
3. The trace is persisted to SQLite for replay; use `mellow-trace --trace <id>` to replay
4. The evaluation harness runs on every build; baselines are in `evals/scenarios/baselines.json`
