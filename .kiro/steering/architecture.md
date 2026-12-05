---
inclusion: always
---

# Architecture rules

Source: `.kiro/specs/mellow-platform/design.md` (platform design, decisions D1–D13, open decisions O1–O6).

## Shape

One local **Core Service** in Python. Every Interface (Chat CLI, Trace CLI, Dashboard, Island, Desktop Companion, Voice, Phone) is a client of it over loopback HTTP and WebSocket with a per-launch token. The Core Service is the only process that touches storage, models or the operating system.

## Layers and the dependency rule

```
interfaces → application → domain → ports
adapters ..implements..> ports
bootstrap → adapters, application
shared ← everyone (imports nothing from the project)
```

Enforced by import-linter on every build:

1. `interfaces → application → domain → ports`. Nothing imports upward.
2. `domain` never imports `adapters`. Adapters implement ports.
3. Only `bootstrap` names concrete adapters.
4. A feature module never imports another feature module's internals. Features talk through domain events or the Tool interface.
5. `shared` imports nothing from the project.

A violation fails the build. Do not add an exception to satisfy a deadline.

## Package layout

```
src/mellow/
├─ shared/        types, errors, ids, clock
├─ ports/         protocols only
├─ domain/        memory, retrieval, self_model, permissions, learning, sensitivity, trace, health, tooling
├─ application/   reasoning_loop, context_assembler, orchestration
├─ adapters/      sqlite, vector, http_models, embeddings, windows, browser
├─ features/      one folder per feature module, each with register()
├─ interfaces/    api, cli_chat, cli_trace, launcher
└─ bootstrap/     settings, wiring, features registry
```

## Hard rules

- **One reasoning path.** Every Owner request from every Interface goes through one Reasoning Loop with all available Tools offered. Never route by keyword lists, phrase matching or an intent classifier that picks a model. This is the defect that stranded screen questions in both reference projects.
- **Capabilities come from code.** The Capability Manifest is generated from the Tool and feature registry. Never maintain a hand-written capability list, and never describe Mellow's abilities in a prompt that can drift from the registry.
- **Ports before adapters.** New model providers, vector indexes, stores and tools integrate through their existing port without modifying the Reasoning Loop.
- **Features are self-contained.** A feature module contributes tools, migrations, jobs, routes, scenarios, permissions and a health check through one `register(registry)`. Removing a feature means removing its folder and its registry line; its tables are never dropped by code removal.
- **No module-level mutable state.** Context is passed explicitly. Configuration performs no I/O at import time.
- **Determinism where it matters.** No `random` or wall-clock reads inside domain logic; time comes from the `Clock` port and randomness from an explicit seed.
- **Expected failures are return values.** Do not catch an exception and convert it into a normal result. Only the outermost request boundary may catch an unexpected exception, and it must report it with an internal-error marker so tests can see it.
- **Loopback only.** The Core Service refuses a non-loopback bind address. No Interface reaches storage or a provider directly.

## Open decisions

O1 encryption at rest, O2 vector index, O3 embedding model, O4 primary chat model, O5 dashboard framework, O6 free fine-tuning compute. Each is resolved by measurement inside its named child spec and recorded in a Decision Record. Until then, treat the choice as undecided; do not hard-code a winner.

## Dependencies

Minimal set, versions pinned at install time, lockfile committed. A new third-party dependency requires a Decision Record naming why the standard library or an existing dependency is insufficient.
