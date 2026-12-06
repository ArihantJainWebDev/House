# 0010: Defer final Chat quality review until real provider qualification

- **Date:** 2026-12-06
- **Status:** accepted
- **Scope:** m01-brain
- **Requirements touched:** child 3.3, 3.4, 3.5; parent 26

## Context

CP5 delivered the real local Core Service, Chat CLI and Trace CLI process path using an explicit scripted provider. The Owner verified that Chat and Trace opened, multiple messages worked, the expected events appeared, cancellation was usable and the two-terminal arrangement was fine.

Chat quality and Trace usefulness could not honestly be judged yet because the response was scripted mock/local rather than produced by a real model. Asking the Owner to judge those qualities now would create another artificial test rather than a real user experience.

## Decision

Complete CP6, CP7 and CP8 with agent verification and GitHub checks. Defer the final Owner review of real Chat quality, real Trace usefulness and real model behavior until the end of m01, after CP8 selects and qualifies a real free provider/model.

The Owner's CP5 acceptance covers the process and interface wiring, with this explicit limit. No CP6?CP8 user-test commands are required from the Owner unless the Owner requests an inspection.

## Consequences

The agent owns the remaining automated, property, evaluation and live-provider checks. The Owner's final m01 test will be a real conversation through the two-terminal interface, not a scripted fixture. A regression in the local process path still blocks a checkpoint; postponing the quality review does not relax automated gates.

The scripted provider remains available as a deterministic offline test mode and is never presented as real model quality.
