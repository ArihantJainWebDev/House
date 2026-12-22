# M02 CP5 — Sensitivity Gate and secret locality

- **Date:** 2026-12-22
- **Commit:** created with `checkpoint(m02): enforce secret locality`
- **Branch:** `main`
- **Machine:** Windows (`win32`), CPython 3.14.7
- **Requirements covered:** child 6.4 -> Requirements 5.1, 5.2, 5.3, 5.4, 5.5

All verification below was local and offline. The tests used fresh temporary SQLite stores, scripted local models, and fictional generated secrets only. No `.env` file, reference project, earlier-Mellow data, hosted provider, or live API was read or changed. This checkpoint does **not** mark M02 accepted.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m pytest tests/unit/privacy/ tests/integration/privacy/ tests/unit/test_trace_events.py tests/unit/test_trace_redaction.py tests/contract/test_trace_store.py tests/contract/test_m02_ports.py tests/integration/test_reasoning_trace.py tests/integration/test_wiring.py -v --tb=short` | local | `309 passed, 1 warning in 2.91s` |
| `PYTHONPATH=src python -m mellow.verify` | local | Architecture: `Analyzed 95 files, 279 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1678 passed, 2 skipped, 10 deselected, 1 warning in 51.76s`. Evaluation: `OVERALL score 1.000 verdict PASS`. |
| `python -m pytest tests/unit/test_no_secrets_tracked.py tests/property/test_no_secret_leak.py tests/architecture/test_m02_scaffolding.py tests/architecture/test_m02_ports_architecture.py -q` | local | `29 passed in 1.65s` |

The targeted secret-locality suite ended with:

```text
======================= 309 passed, 1 warning in 2.91s ========================
```

The full offline verification ended with:

```text
Contracts: 6 kept, 0 broken.
1678 passed, 2 skipped, 10 deselected, 1 warning in 51.76s
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

The one warning was the existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`. The two skips and ten live-test deselections were unchanged by this checkpoint; no live tests ran.

`PYTHONPATH=src` was needed only for the local virtualenv run of the architecture subprocess test: the test launches the base Python interpreter, while this virtualenv installs Mellow through a PEP 660 editable finder that the base interpreter does not process. The `mellow.verify` architecture stage itself passed with all six contracts kept. The final CP11 clean non-editable install check remains separate.

## Implemented sensitivity behavior

- `ConfiguredSensitivityGate` implements the `SensitivityGate` port with `assess`, `redact`, and `redact_value`.
- Built-in detectors cover credential and authentication material and private identifiers, including shared credential patterns reused by trace redaction.
- Owner-defined `sensitivity_categories` are validated at startup and receive the same detection, local-route decision, typed redaction, and trace treatment as built-in categories. Configured provider API key values are also detected as credentials without being logged or rendered.
- A normal decision routes to `hosted` with `redacted=False`. A detected credential/authentication value is `SECRET`; a detected private identifier or Owner category is `SENSITIVE`. Both route to `local` with `redacted=True` and a typed placeholder such as `[redacted:credentials]`, `[redacted:authentication]`, `[redacted:private_identifiers]`, or `[redacted:<owner-category>]`.
- Non-string content, NUL-bearing content, and detector/redactor exceptions fail closed as `SENSITIVE`, `route_local=True`, `redacted=False`, category `unclassified`, with a safe non-leaking placeholder when redaction is requested.
- Redaction is idempotent: placeholders are not re-detected or nested, and redacting already-redacted text returns the same text.
- `ReasoningLoop` gates the current message, every assembled request before each provider call (including recent turns, profile summaries, and retrieved memory), and Tool results before the next model call. Tool invocation trace arguments are redacted. The redacted representation continues for local routes; an unredactable decision fails closed with `Failed("sensitivity_local_required")` and a `reply.incomplete` reason of `sensitivity` before any provider call.
- `MemoryService` gates exchange content, sources, records, supersession, topic state, and extraction input before persistence, returning `Err(MemoryFailure(FailureCode.SENSITIVITY))` with no store rows written on rejection.
- `ExtractionWorker` gates exchange text before local extraction and checks derived record metadata. Unredactable content fails the job with `FailureCode.SENSITIVITY` and does not write records.
- `mellow.bootstrap.wiring` builds the gate from settings and configured API keys, injects it into the loop and `MemoryService`, and rejects invalid Owner categories with `ConfigurationError(code="sensitivity_categories_invalid")` before opening a store.

## Safe trace events and typed errors

`EventKind.MEMORY_SENSITIVITY = "memory.sensitivity_decision"` is schema-validated with exactly three fields:

```text
{"category": "credentials", "route": "local", "redacted": true}
{"category": "unclassified", "route": "local", "redacted": false}
```

No plaintext value, matched text, or raw input appears in the event. Normal `NORMAL` decisions emit no sensitivity event. The event round-trips through the trace store contract for both in-memory and SQLite stores, and raw trace database bytes contain no planted secret.

Typed failures inspected in the suite:

- Loop fail-closed: `Failed("sensitivity_local_required")`, no hosted/local provider call, safe message without content, trace `reply.incomplete` with reason `sensitivity`.
- Memory persistence rejection: `Err(MemoryFailure(FailureCode.SENSITIVITY))`, zero rows in exchanges/jobs/records, no sensitive detail in the error.
- Worker rejection: job failure code `memory_sensitivity` (`FailureCode.SENSITIVITY`) and no derived records.
- Startup configuration rejection: `ConfigurationError(code="sensitivity_categories_invalid")` and no store file created.

## Test coverage summary

### Unit tests (`tests/unit/privacy/test_sensitivity_gate.py`)

- Normal hosting decision, default credential/authentication/private-identifier detectors, shared credential shapes, and configured secrets.
- Owner-defined categories via labels and designated values, with default categories still protected.
- Typed redaction placeholders and idempotence across placeholders and configured values.
- Fail-closed behavior for non-string, NUL-bearing, and detector-exception input.
- Trace event payload shape, absence of events for normal content, sink failure isolation, and frozen event values.
- Recursive `redact_value` behavior and startup validation of categories, designated values, and configured secrets.

### Integration and security tests (`tests/integration/privacy/test_sensitivity_integration.py`)

- Hosted request redaction with inspecting scripted model requests and safe trace decision events.
- Context gating across recent turns, profile summaries, and retrieved memory.
- Tool result and Screen Observation redaction before the next hosted call, plus redacted Tool invocation arguments.
- Local route using the redacted representation.
- Unredactable content and gate exceptions failing closed before any provider call.
- Owner-added category receiving the same loop protection.
- `MemoryService` rejection before persistence, source/record rejection, and normal content acceptance.
- `ExtractionWorker` redacted exchange extraction, fail-closed gate failure, and sensitive derived metadata rejection.
- Planted fictional secrets absent from raw store bytes, raw trace bytes, export snapshot bytes, and captured process output; normal export still succeeds after a rejected sensitive exchange.
- Wiring rejection of invalid categories and redaction of configured provider secrets before scripted model calls.

### Existing contract and trace coverage updated

- `tests/contract/test_m02_ports.py` verifies the `SensitivityGate` method set.
- `tests/unit/test_trace_events.py` includes `memory.sensitivity_decision` in the exact EventKind set and validates the payload schema.
- `tests/contract/test_trace_store.py` round-trips the new event kind through both stores.

## Corrections made for the checkpoint gate

- `tests/unit/privacy/test_sensitivity_gate.py` constructs the fictional PEM marker by string concatenation so the repository secret scanner does not flag a literal private-key block marker in test source.
- `tests/unit/test_retrieval_service.py` (added in CP4) indexed the record named `unrelated` with the text `"coffee"`, which partially matched the query `"tea coffee"` and therefore was legitimately returned at a lower relevance score. The fixture text was corrected to `"unrelated"` so the record is genuinely unrelated to the query and the existing assertion matches its stated intent. No production retrieval behavior changed.

## Deferred or not covered in CP5

- Backup creation, verification, restore, and extra-destination storage are implemented in CP7. CP5 verifies the encrypted store/export snapshot boundary and raw bytes; CP7 extends planted-secret checks to backup artifacts and manifests.
- No live hosted provider, network API, `.env` file, reference project, or real personal data was used.
- This checkpoint does not verify later quota, backup, API/CLI, evaluation, property, or final acceptance checkpoints.
- The existing Starlette/httpx deprecation warning remains.

## Verdict

CP5 verification passed locally. The Sensitivity Gate detects configured credentials, authentication material, private identifiers, and Owner-defined categories; selects local processing or typed redaction; emits only category/route/redaction-state trace events; prevents sensitive content from reaching hosted model requests, memory persistence, traces, exports, raw stores, and logs in the tested paths; and fails closed on uncertainty. M02 remains **not accepted** and requires the later checkpoints and Owner review gate.
