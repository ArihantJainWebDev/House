# M02 CP6 — Provider quota tracking and offline routing

- **Date:** 2026-12-22
- **Commit:** `checkpoint(m02): add quota and offline routing`
- **Branch:** `main`
- **Machine:** Windows (`win32`), CPython 3.14.7
- **Requirements covered:** child 7.4 → Requirements 8.1, 8.2, 8.3, 8.4

All verification below was local and offline. The tests used fresh temporary SQLite stores, scripted local models, and fictional generated secrets only. No `.env` file, reference project, earlier-Mellow data, hosted provider, or live API was read or changed. This checkpoint does **not** mark M02 accepted.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m pytest tests/unit/quota/ tests/unit/test_provider_routing.py tests/integration/quota/ -v --tb=short` | local | `14 passed in 0.61s` |
| `python -m pytest tests/unit tests/integration tests/contract -q --tb=short` | local | `1707 passed, 3 skipped, 10 deselected, 1 warning in 43.96s` |
| `PYTHONPATH=src python -m mellow.verify` | local | Architecture: `Analyzed 97 files, 288 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1738 passed, 3 skipped, 10 deselected, 1 warning in 73.11s`. Evaluation: `OVERALL score 1.000 verdict PASS`. |
| `python -m pytest tests/unit/test_no_secrets_tracked.py tests/property/test_no_secret_leak.py tests/architecture/test_m02_scaffolding.py tests/architecture/test_m02_ports_architecture.py -q` | local | `29 passed in 2.69s` |

The targeted quota/routing suite ended with:

```text
============================== 14 passed in 0.61s ==============================
```

The full offline verification ended with:

```text
Contracts: 6 kept, 0 broken.
1738 passed, 3 skipped, 10 deselected, 1 warning in 73.11s
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

The one warning was the existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`. The three skips and ten live-test deselections were unchanged by this checkpoint; no live tests ran.

`PYTHONPATH=src` was needed only for the local virtualenv run of the architecture subprocess test: the test launches the base Python interpreter, while this virtualenv installs Mellow through a PEP 660 editable finder that the base interpreter does not process. The `mellow.verify` architecture stage itself passed with all six contracts kept. The final CP11 clean non-editable install check remains separate.

## Implemented quota and routing behavior

### Content-free quota accounting (Requirement 8.1)

- `QuotaAccountant` in `src/mellow/quota/accounting.py` tracks per-provider, per-UTC-day usage totals: `request_count`, `input_tokens`, `output_tokens`.
- `ProviderQuotaLimits` carries known limits (`request_limit`, `input_token_limit`, `output_token_limit`) from configuration; unknown limits are `None`.
- `SqliteMemoryStore.load_quota(provider, at)` / `record_quota(ledger)` persist `QuotaLedger` values via upsert on `(provider, period_start)`. The `SqliteQuotaLedgerStore` port adapter wraps these for callers that inject the port.
- `QuotaAccountant.record_usage` is called from `ProviderLayer._record_usage` after each accepted attempt (any attempt that produced a first event or terminal outcome). Counters are cumulative; concurrent attempts are serialized.
- `QuotaAccountant.near_limit(provider)` returns `True` when any counter reaches the configured threshold fraction of its known limit. Reads fail open (`False`): a missed threshold only results in the provider's own `rate_limited` error, which the existing failover handles. The Sensitivity Gate remains authoritative (Requirement 5) regardless of quota state.
- Quota records contain only provider name, counters, limits, and timestamps — never request content, Tool results, or Sensitive Data (design Property 10).

### Route planning (Requirements 8.2, 8.3, 8.4)

- Pure function `plan_route` in `src/mellow/domain/providers/routing.py` computes an ordered plan from a configured chain, two predicates (`available`, `near_limit`), and an optional `local_fallback`:
  1. Available, not-near-limit entries first (preserving order).
  2. Available, near-limit entries after (preserving order).
  3. Unavailable entries are skipped.
  4. If nothing remains and a local fallback is available, the plan is exactly that Local Model with `reduced_capability=True`.
  5. If nothing is available, returns typed `NO_PROVIDER` error (`provider_unavailable`).
- `reduced_capability` flag is `True` when the configured chain contained Hosted Model entries but the plan serves only Local Models. A deliberately local-only chain is **not** reduced-capability.
- `ProviderLayer` performs planning synchronously in `_resolve_plan` before returning the async generator, so `last_route_reduced` is immediately visible to the Reasoning Loop.
- `ProviderLayer._record_usage` feeds `UsageRecorder` (implemented by `QuotaAccountant`) after each accepted attempt.

### Sensitivity Gate precedence (Requirement 5.2)

- The Sensitivity Gate runs **before** any provider call, on the current message, the fully assembled request (including recent turns, profile, retrieved memory), and Tool results.
- Sensitive content is either redacted (typed placeholders like `[redacted:credentials]`) or fails closed with `Failed("sensitivity_local_required")` when redaction cannot be trusted.
- Quota/routing decisions never override Sensitivity Gate decisions: Sensitive Data stays local even when Hosted Models are under quota.

### Provider Layer error table extension

- Added `ProviderErrorCode.NO_PROVIDER = "provider_unavailable"` with fixed safe message `"No model provider is available."` (fatal, non-retryable).
- Contract test drivers (`FakeDriver`, `HttpDriver`) declare they cannot produce this code (it is a routing decision, not an HTTP exchange).
- `select` logic in `ProviderLayer.stream` yields this error when no provider is available.

### Reduced-capability messaging (Requirement 8.4)

- `ContextAssembler` accepts `reduced_capability: bool` and includes `"service_status": "reduced_capability"` in the system prompt when `True`. The code comes from a closed set `SERVICE_STATUS_CODES = frozenset({"reduced_capability"})` — no free-form status text.
- `ReasoningLoop` reads `ProviderLayer.last_route_reduced` after `stream()` returns (before the async loop), captures it in `reduced_capability`, and passes it to `assembler.assemble` for every re-assembly (including after tool rounds).
- Terminal events `Completed`, `Incomplete`, `Failed`, `Cancelled` carry `reduced_capability: bool` so the interface can surface it.
- When only Local Models are available, the model receives the `reduced_capability` status in the system context and can inform the Owner that capabilities are reduced.

## Test coverage summary

### Unit tests (`tests/unit/quota/test_accounting.py`)

- UTC-day period boundaries, midnight edge case, naive datetime rejection.
- Cumulative requests/tokens across multiple `record_usage` calls.
- Independent ledgers per provider.
- Near-limit thresholds per counter (requests, input tokens, output tokens).
- Default threshold (0.8) when provider has limits but no configured threshold.
- `near_limit` fails open on read/write failures (failsafe, counters still usable).
- Validation rejects negative/bool counters and invalid thresholds.
- `QuotaLedger` validation rejects negative counters, bool counters, negative limits.

### Unit tests (`tests/unit/test_provider_routing.py`)

- Plan with no predicates returns chain unchanged.
- Empty chain without fallback → `CONFIGURATION` error.
- Empty chain with available fallback → fallback used, reduced-capability.
- Available first entry selected; unavailable entries skipped.
- Near-limit entries deprioritised to back of plan (preference, not block).
- All unavailable without fallback → `NO_PROVIDER` error.
- All unavailable with available fallback → fallback used, reduced-capability.
- All near-limit with available fallback → chain attempted before fallback.
- Local-only chain → not reduced-capability.
- Hosted configured but only local served → reduced-capability.
- Duplicates preserved; predicates called twice per provider (once for ready, once for limited).
- `RoutePlan` is frozen.

### Integration tests (`tests/integration/quota/test_quota_and_routing.py`)

- Quota ledger persistence: cumulative counters, independent providers, content-free DB rows.
- Near-limit fallback: groq near-limit → openrouter selected; groq skipped (no attempt record).
- Near-limit is preference: only groq available but near-limit → groq still attempted.
- Offline local fallback: all hosted unavailable → local selected, reduced-capability=True.
- Local fallback unavailable → `provider_unavailable` error, reduced-capability=False.
- Local-only chain → not reduced-capability.
- Terminal events carry `reduced_capability` flag: `Completed`, `Incomplete`, `Failed`.
- Sensitivity precedence under quota: configured secret redacted and sent to hosted model; normal request continues.
- No-provider typed failure: safe `provider_unavailable` error with fixed message.
- Quota ledger DB rows contain no request content (raw SQLite check).

### Existing contract and regression coverage

- `tests/contract/test_chat_model.py`: HTTP/Fake drivers skip `NO_PROVIDER` (not producible via HTTP).
- `tests/unit/test_provider_errors.py`: `NO_PROVIDER` in FATAL set.
- `tests/unit/test_provider_selection.py`: `NO_PROVIDER` excluded from `decide_next` tests (routing-only).
- All M01 provider layer tests pass unchanged (first success, failover, fail-fast, truncation, cancellation, empty chain, factory None, exception propagation, same request to fallback, no secrets in records, frozen records).

## Corrections made for the checkpoint gate

- `tests/contract/test_chat_model.py`: `HttpDriver.supports` returns `False` for `NO_PROVIDER`, `CONFIGURATION`, `UNKNOWN`.
- `tests/unit/test_provider_errors.py` / `test_provider_selection.py`: `NO_PROVIDER` added to FATAL/routing-only sets.
- `ProviderLayer.stream` computes routing plan synchronously so `last_route_reduced` is visible before the first `async for` iteration.
- Inner `_error_gen` closure captures `provider_error` by value to avoid late-binding scope issues.

## Deferred or not covered in CP6

- Backup creation, verification, restore, and extra-destination storage are implemented in CP7.
- No live hosted provider, network API, `.env` file, reference project, or real personal data was used.
- This checkpoint does not verify later API/CLI, evaluation, property, or final acceptance checkpoints.
- The existing Starlette/httpx deprecation warning remains.

## Verdict

CP6 verification passed locally. The Provider Layer tracks per-provider, per-day request and token usage in content-free `QuotaLedger` records; applies quota thresholds as a routing preference; skips unavailable providers; falls back to a configured Local Model when no Hosted Model is reachable; emits a safe typed `provider_unavailable` failure when nothing is available; preserves Sensitivity Gate authority (sensitive data stays local regardless of quota); and surfaces `reduced_capability` status through the system prompt and terminal events when only Local Models serve the request. M02 remains **not accepted** and requires the later checkpoints and Owner review gate.