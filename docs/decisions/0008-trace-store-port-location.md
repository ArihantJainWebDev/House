# 0008: The Trace Store port lives in `domain/trace`, not in `ports`

- **Date:** 2026-12-05
- **Status:** accepted
- **Scope:** m01-brain
- **Requirements touched:** child m01 1.4, 6.5, 10.4 (task 3.3, CP2)

## Context

The Trace Store interface is written in terms of `TraceEvent`, a domain type. The emitter (task 3.4) and replay (task 3.5) depend on the interface, and a SQLite adapter implements it. Rule 1 orders the layers `interfaces > application > domain > ports > shared`, so a module in `ports` may not import `domain`. Rule 3 lets only `bootstrap` import adapters. Rule 2 forbids `domain` importing adapters. Adapters importing `domain` is not forbidden.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| A. `ports/trace_store.py` with a structural event `Protocol` | Matches the folder convention (`ports/chat_model.py`) | A second, parallel description of an event that must be kept equal to `TraceEvent`; the store re-validates through domain functions anyway, so the port would not really be domain-free |
| B. `domain/trace/store.py` holds the `TraceStore` Protocol, `TraceSummary` and the error type | One definition of the event; no new rule or exception; `domain` already imports `ports` (`events.py` uses `ports.chat_model`), so the direction is unchanged | The port is not under `ports/`; the layout in `architecture.md` says "ports: protocols only" |
| C. Move `TraceEvent` down into `ports` or `shared` | Port can sit in `ports/` | Moves validated domain logic out of `domain`; large churn in a finished task (3.1) |

## Decision

Option B. `mellow.domain.trace.store` defines `TraceStore`, `TraceSummary`, `TraceStoreError`, `TraceNotFound` and the stable error codes. `mellow.adapters.sqlite_trace_store` implements it. Only bootstrap will construct the adapter. All five import-linter contracts stay kept.

## Why

The interface and the type it carries belong together, and B needs no duplicate event type and no change to the layering contracts. The layered shape still holds: the domain owns the interface, the adapter implements it, and nothing in the domain imports the adapter.

## Consequences

**Makes easy:** the emitter and replay import one module for the event and the store; contract tests check any implementation against the same codes.
**Makes hard:** a reader looking for "all ports" must also look in `domain/*/store.py`. If more stores move this way, reconsider option C for the shared event types.
**Rules out:** importing `TraceStore` from `mellow.ports`.
**If revisited:** moving the Protocol into `ports` needs `TraceEvent` (or a structural stand-in) to be visible from `ports`; then update imports in `domain/trace`, the adapter, and the tests.
