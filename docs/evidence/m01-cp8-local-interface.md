# m01 task 9.2 — Local Bionic interface probe

- **Date:** 2026-12-08
- **Commit:** none; task 9.2 is uncommitted on `milestone/m01-brain`
- **Machine:** Windows laptop; project `.venv` active
- **Requirements covered:** 4.3, 9.1
- **Result kind:** **local**. No hosted provider was called.

## Scope and safety

The real `.env` was loaded only through `load_settings_from_process(Path('.env'))`. Its values were not printed, read into this record, or persisted. The probe sent no personal data and used only the fictional prompt `Reply with READY only.`. It did not print request bodies, response bodies, headers, or exception text.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| Safe settings load plus loopback `GET {LOCAL_BASE_URL}/models` and `HttpChatModel` probe | local | `local_configured=true host=127.0.0.1 port=1234 path=/v1`; `local_api_key_supported_by_settings=false local_api_key_present=false`; `models_transport_error=ConnectError`; `chat_probe=skipped reason=no_local_chat_model_configured` |
| Loopback listener/process check | local | `bionic_process=false`; no listener on port `1234`; other loopback listeners were present, but none was identified as Bionic |
| `.venv\Scripts\mellow-verify.exe` | local | exit 0; architecture PASS (`Analyzed 60 files, 164 dependencies`; `6 kept, 0 broken`), tests PASS (`1452 passed, 2 skipped, 10 deselected, 1 warning in 45.41s`), evaluation PASS (`OVERALL score 1.000 verdict PASS`) |

The first command used the configured base URL as a safe host/port/path summary. It requested the conventional OpenAI-compatible models endpoint at `/v1/models`. Because the loopback connection was refused, no HTTP status, response schema keys, model IDs, SSE events, finish reason, usage chunk, `[DONE]` sentinel, tool advertisement, timeout, or cancellation behavior could be observed from Bionic.

## Adapter interface comparison

The existing adapter in `src/mellow/adapters/http_model.py` constructs:

- `POST {LOCAL_BASE_URL}/chat/completions`, therefore `/v1/chat/completions` for the configured base.
- JSON streaming requests with `stream: true` and `stream_options.include_usage: true`.
- Optional native tool specifications when the caller supplies them.
- Server-sent events translated by `StreamTranslator`; normal completion requires a non-null `finish_reason` followed by `[DONE]`.
- Safe status-only errors, with no response-body read.

The adapter's expected wire shape is consistent with the documented OpenAI-compatible contract, but the real Bionic interface remains **unverified** because no Bionic process was running and port `1234` refused the connection. This task therefore does not claim Bionic compatibility.

## Configuration decision

`LOCAL_BASE_URL` is configured as `http://127.0.0.1:1234/v1`, which is the generic `.env.example` value. The probe found no evidence that this value is wrong; it found that no server was listening there. No `.env` value was changed. No `.env.example` change was justified. The current settings wrapper has no separate local API-key field, so the safe probe recorded local-key support/presence as false rather than inspecting any unmodeled environment variable.

To complete the live qualification later, start Bionic with its OpenAI-compatible API enabled, configure its actual base URL in the Owner's untracked `.env` if it differs, configure a local model in `MELLOW_CHAT_MODELS` as `local:<model-id>`, and rerun this probe. Do not copy those local values into tracked files.

## Offline verification

- **Result:** PASS. `.venv\Scripts\mellow-verify.exe` exited 0 after the probe: architecture PASS, `1452 passed, 2 skipped, 10 deselected`, and evaluation PASS with overall score `1.000`.
- The live probe did not alter default behavior or add dependencies.

## Known limitations

- Bionic's real port, model IDs, `/models` response schema, authentication requirement, SSE shape, `[DONE]`, finish reason, tool support, usage-chunk behavior, timeout behavior, and cancellation behavior were not observed in this session.
- No focused tests were added because no deterministic normalization or adapter bug was discovered.
- This is a local qualification attempt, not a hosted benchmark and not a model-selection decision.

## Verdict

The configured local endpoint is structurally aligned with the adapter's expected `/v1/chat/completions` path, but Bionic's real interface is not confirmed. Configuration was left unchanged because the server was absent rather than demonstrably configured at a different port.
