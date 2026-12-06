# Decision 0009 — CP5 Trace CLI WebSocket client

- **Date:** 2026-12-06
- **Status:** local implementation decision, pending Owner review

## Choice

Use the pinned `websockets` package for the thin Trace CLI client. The client connects only to the loopback Core Service, sends the per-launch bearer token in the WebSocket handshake headers, and exposes only decoded wire mappings to the renderer.

## Alternatives

- Implement a WebSocket protocol client with the standard library: rejected because the handshake, masking, framing, close handling, and cancellation path would add a second protocol implementation inside the interface task.
- Use a vendor SDK or let the Trace CLI access the in-process bus: rejected because it would violate the thin-client boundary and bypass the authenticated API.
- Leave the Trace client as a seam: rejected because CP5 acceptance requires a real connected Core Service path.

## Reason

`websockets` is a focused, existing ecosystem implementation for the protocol already exposed by Starlette. Pinning it keeps the launcher and Trace CLI behavior reproducible on Python 3.12 and 3.13. No provider or external service is contacted by this dependency itself.
