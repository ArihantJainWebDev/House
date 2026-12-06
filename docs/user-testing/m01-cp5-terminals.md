# m01 CP5 — Chat and Trace terminals

## Owner test

Run this command from the `house` directory in PowerShell:

```powershell
.\.venv\Scripts\mellow.exe --demo
```

A Chat window and a Trace window should open automatically. The demo uses a local scripted provider, requires no key, and makes no network calls.

1. In the Chat window, confirm that a usable `> ` prompt is visible.
2. Type a fictional message, such as `A moonlit attic needs a quiet reading lamp.`
3. Observe a streamed response labelled `[scripted demo]`.
4. Observe the Trace window show structured `input.received`, `context.assembled`, `model.call`, `reply.delta`, and `reply.completed` events.
5. Confirm the Trace window shows a trace ID shared by the request events.
6. Press Ctrl+C or close the windows.
7. Confirm the launcher and child processes terminate and the temporary demo artifacts are removed.

## Owner result

| Observation | Result | Notes |
| --- | --- | --- |
| Chat and Trace windows opened | | |
| Chat prompt accepted fictional input | | |
| Scripted response streamed and labelled | | |
| Trace events and shared trace ID visible | | |
| Ctrl+C/close returned cleanly | | |
| Temporary artifacts were removed | | |

## Verdict

Accept / Accept with notes / Reject

**Owner notes:**


The scripted provider and Core Service are mock/local demo behavior, not an LLM result. Agent verification covers the process path; visible Windows rendering and the usefulness of the two-terminal layout remain the Owner's manual judgment.

## Repeated-message observation

After the first message, type two more fictional messages, for example:

```text
A silver hallway has a locked door.
A quiet cellar needs a lamp.
```

Each request should stream the labelled `[scripted demo]` response, end with `[completed: stop]`, and show a new trace ID in the Trace window. No request should show a failure message.

Owner answers and the verdict remain blank until the Owner performs the test.
