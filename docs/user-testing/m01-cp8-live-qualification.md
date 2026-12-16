# m01 CP8 — Live Qualification User Test Guide

- **Checkpoint:** CP8 (Live provider qualification and milestone verification)
- **Date:** 2026-12-17
- **Requirements covered:** 3.1, 3.2, 3.3, 3.4, 6.3, 6.4, 7.3, 9.4

## Purpose

This guide walks the Owner through the manual acceptance test for m01-brain. It verifies the two-terminal experience and live provider integration.

## Prerequisites

1. **Groq API key** — Get one free at https://console.groq.com
2. **Python 3.12+** installed
3. **Project installed** in a virtual environment

## Setup

1. Create or update `.env` in the project root:
   ```
   MELLOW_CHAT_MODELS=groq:openai/gpt-oss-120b
   GROQ_API_KEY=<your Groq API key>
   MELLOW_TIMEZONE=America/New_York
   ```

2. Activate your virtual environment:
   ```bash
   .venv\Scripts\activate  # Windows
   ```

## Test 1: Offline Verification (No Credentials)

Run the build gate without any network access:

```bash
mellow-verify
```

**Expected output:**
```
== architecture ==
...
Contracts: 6 kept, 0 broken.
== tests ==
1460 passed, 2 skipped, 10 deselected, 1 warning in 43.48s
== evaluation ==
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

**Record:**
- [ ] Architecture checks pass
- [ ] All tests pass
- [ ] Evaluation passes

## Test 2: Two-Terminal Launch

Start Mellow in default mode:

```bash
mellow
```

**Expected behavior:**
- Core Service starts (you may see a brief startup message)
- A Chat terminal opens (this is where you type)
- A Trace terminal opens (this shows live processing events)

**Record:**
- [ ] Two terminals appear
- [ ] Chat terminal shows input prompt
- [ ] Trace terminal shows "connected" or similar ready state

## Test 3: Streaming Reply

In the Chat terminal, type:

```
Hello, what can you do?
```

**Expected behavior:**
- The reply renders readable Markdown and normal completion returns to the prompt without a `[completed: stop]` marker
- The Trace terminal shows events like:
  - `input.received`
  - `context.assembled`
  - `model.call` (provider: groq, model: openai/gpt-oss-120b)
  - `reply.streaming` (one aggregate live-rendered phase summary; persisted traces retain `reply.delta` events)
  - `reply.completed`
- No API key appears in either terminal
- No raw provider response body appears

**Record:**
- [ ] Reply renders readable Markdown and returns to the prompt quietly
- [ ] Trace shows live events
- [ ] No secrets visible
- [ ] Model is groq:openai/gpt-oss-120b

## Test 4: Capability Question

Ask about Mellow's capabilities:

```
What tools do you have available?
```

**Expected behavior:**
- Mellow responds with his current capabilities
- The capability_status tool should be mentioned as available
- The screen_observation tool should be mentioned as unavailable

**Record:**
- [ ] Mellow accurately reports his capabilities
- [ ] screen_observation shows as unavailable

## Test 5: Cancel and Resume

Start a long query:

```
Tell me a detailed story about a robot learning to paint.
```

After a few sentences, press `Ctrl+C` in the Chat terminal.

**Expected behavior:**
- Stream stops immediately
- Response marked as incomplete or cancelled
- Terminal returns to input-ready state
- You can type another message

Type a new message:

```
What time is it?
```

**Expected behavior:**
- New request processes normally
- Mellow reports the current time based on `MELLOW_TIMEZONE`

**Record:**
- [ ] Cancel stops the stream
- [ ] Terminal returns to input-ready
- [ ] Subsequent messages work

## Test 6: Clean Exit

In the Chat terminal, type:

```
exit
```

Or press `Ctrl+D`.

**Expected behavior:**
- Both terminals close
- Core Service shuts down cleanly
- No orphaned processes

**Record:**
- [ ] Exit command works
- [ ] Clean shutdown

## Test 7: Trace Replay (Optional)

Find a trace ID from the previous session (shown in Trace terminal as `trace_id`).

Run:

```bash
mellow-trace --trace <trace-id>
```

**Expected behavior:**
- Events replay in order
- Same sequence as live trace

**Record:**
- [ ] Trace replay works

## Acceptance Sign-off

After completing all tests:

1. Review the "Known Limitations" section in `docs/evidence/m01-acceptance.md`
2. Confirm all expected behaviors were observed
3. Note any issues or unexpected behavior below

**Issues observed:**
```
<describe any issues here>
```

**Owner signature:** _______________________

**Date:** _______________________

## Notes

- The Groq free tier has a 200K tokens/day limit
- No fallback provider is configured
- The trace store is SQLite in the project directory
- The evaluation harness runs offline scenarios only
