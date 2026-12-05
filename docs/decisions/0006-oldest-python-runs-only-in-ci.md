# 0006: The oldest supported Python runs only in CI; tests assert invariants, not version-specific exception types

- **Date:** 2026-12-05
- **Status:** accepted
- **Scope:** platform
- **Requirements touched:** parent 3.2, 3.3, 24 (verification rules); child m01 task 2.8 (CP1)

## Context

`pyproject.toml` declares `requires-python = ">=3.12"`. This machine has Python 3.14.7 only, so every local run is on 3.14.7. CI runs 3.12 and 3.13. In run 47504777738, 3.12 failed two tests that pass on 3.13 and 3.14. Both asserted the exception type raised when assigning a non-field name on a frozen, slotted dataclass, and that type differs between 3.12 (`TypeError`) and 3.13+ (`AttributeError`). The cause on 3.12 is inferred, not run.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| A. Keep local runs on 3.14.7 only; treat CI on 3.12 as the check for the oldest version; write tests against invariants | No setup, no global change | A 3.12 defect is found only after a push |
| B. Make Python 3.12 available locally (for example a second interpreter) and run verify on it before each checkpoint | Finds such defects before the Owner's test | Installs software and changes the machine; not done, and not done without the Owner's choice |
| C. Raise the minimum to 3.13 | Removes the gap | Drops a declared target to hide a test problem |

## Decision

Option A now. Option B stays available as an Owner choice; it has not been done. Option C is rejected.

- Tests must assert the behaviour that holds on every supported version (for example "the attribute was not set"), not an exception type that differs by version.
- A checkpoint report states which Python versions were run locally. Any claim about 3.12 is labelled unproven until a CI run on 3.12 is green.

## Why

The failure was found by CI on the oldest version, as designed. The tests were wrong, not the product: the instance rejected the attribute on every version. Evidence: `docs/evidence/m01-cp1-providers.md`, Addendum 2.

## Consequences

**Makes easy:** no new tooling or machine changes.
**Makes hard:** version-specific defects surface only after a push; each such fix waits for a CI run.
**Rules out:** claiming 3.12 support from a 3.14 run.
**If revisited:** if more 3.12-only failures appear, the Owner may choose Option B.
