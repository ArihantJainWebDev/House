# 0007: The trace records the shape of a request, not the conversation text

- **Date:** 2026-12-05
- **Status:** accepted
- **Scope:** m01-brain
- **Requirements touched:** parent 6, 9; child m01 6.1, 6.2, 6.6, 8.7, 10.4 (task 3.1, CP2); m01 out-of-scope list (no stored conversation history)

## Context

m01 must not persist conversation text; durable history is m02. The Trace Store, by contrast, persists every event for replay (m01 6.5). If trace events carried the Owner's words or the model's reply, the trace would become a second, unplanned conversation store, outside the privacy rules and outside the m02 design. Steering also requires that traces never contain plaintext Sensitive Data or secrets, and a free-text field is the main way those would get in.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| A. Record shape only: lengths, counts, names, codes, durations | Nothing to leak by construction; no retention policy needed; schema is small and fully checkable | The trace cannot show what the Owner typed or what Mellow said |
| B. Record text, redacted by the guard | Trace shows the words | Redaction is pattern-based and can miss; stores conversation text before m02 decides how |
| C. Record text locally with a retention limit | Words available for a bounded time | Needs a retention and deletion mechanism that does not exist yet; still a second store |
| D. Record nothing | Simplest | Loses the decision path, which is the purpose of the trace |

## Decision

Option A. No trace event kind has a free-text field. Every string field is identifier-like with a length cap, code-like with a length cap, or a member of a closed set. The Owner reads the actual words in the chat terminal; the trace terminal shows the decision path.

The one object-valued field is `tool.invoked.arguments`, because m01 8.7 requires validated arguments to be recorded. It is bounded in size and depth, and the redaction guard (task 3.2) runs over it before persistence or publication.

A test iterates every kind's schema and fails if a field is declared as unconstrained text.

## Why

The guarantee comes from the schema, not from scanning. A field that cannot hold text cannot leak it, and the check is a unit test rather than a promise. Option A also keeps m01 inside its stated boundary of storing no conversation history.

## Consequences

**Makes easy:** replaying and inspecting a trace is safe to share; no retention policy is needed for traces; the schema is small.
**Makes hard:** the trace cannot show what the Owner typed. A later "why did you say that" answer (m03) can use the stored shape (what was offered, which tools ran, which model answered, how much) together with the turn store from m02, but not the words from the trace alone.
**Rules out:** adding a free-text field to any event kind without a new Decision Record.
**If revisited:** the Owner may overrule this and choose B or C. That needs a new record, a schema version bump (`TRACE_SCHEMA_VERSION`), and the retention or redaction design to exist first.
## Owner review

On 2026-12-06 the Owner accepted the shape-only direction with one explicit extension: the trace must expose as much structured diagnostic information as possible, including model input/prompt tokens, output/completion tokens and total tokens. It should also record provider and model, fallback status, latency, first-event latency, context counts, tools, validated arguments, result status, error codes, health changes, persistence status and replay gaps.

This does not authorize raw ordinary conversation text in the main trace. The known exception is validated tool arguments, which may contain ordinary query text when a future tool requires it. Secrets are still redacted before persistence and publication. The Owner accepted that limitation for now.