# m01 CP1 — Providers: user test guide

- **Status:** User-verified (Owner verdict: Accept), committed
- **Commit:** `checkpoint(m01): add provider layer and fallback` on `milestone/m01-brain` (see `git log`). Includes the fix for the CP0 CI defect.
- **Time needed:** about 25 minutes (T7 is optional and adds about 10)
- **You need:** Windows PowerShell open in `C:\Users\agraw\Music\House\house` and the project's `.venv`. T1 to T6 need no network, no key and no model. T7 is optional: it uses your own `.env` keys and makes one real call to a hosted provider.

## What was built

The model-calling layer, without any way to chat yet. CP1 has no user interface, so this guide is commands and small code snippets.

- **A `ChatModel` port** (`src/mellow/ports/chat_model.py`): one contract for "send messages, get a stream of events back". Events are text pieces, tool calls, token usage, `Completed`, or one `ErrorEvent`. A failed call is returned as a value, never raised.
- **A shared error table** (`src/mellow/domain/providers/errors.py`): every provider failure is reduced to one of eleven codes. Each code has a fixed safe message and a fixed yes/no for "may we try the next provider". No raw provider text, header or key can enter an error.
- **Chain selection** (`selection.py`) and the **`ProviderLayer`** (`layer.py`): given an ordered list of models, it tries the first, falls over to the next only for retryable errors and only if nothing has been sent to the caller yet, stops at once on a fatal error, and writes one record per attempt.
- **A scripted fake model** (`src/mellow/adapters/provider_fake.py`): replays prepared events, for offline tests and for the snippets below.
- **A real HTTP adapter** (`src/mellow/adapters/http_model.py` and `sse.py`): speaks the OpenAI-style streaming protocol to Groq, OpenRouter, NVIDIA or a local server, using `httpx`. It has only ever been tested against fakes and a local stub, never a real provider.
- **A contract suite** (`tests/contract/test_chat_model.py`): the same checks run against the scripted fake and the HTTP adapter (through `httpx.MockTransport`), so both must behave the same way.
- **A fix for a CP0 defect.** The GitHub Actions run for CP0 failed on both Python versions. The cause that was reproduced here: a test looked for the `lint-imports` program next to `python.exe`, which is only true inside a virtualenv. It now runs import-linter through the interpreter itself. See "Things that should NOT work yet" for what is still unverified.

What does **not** exist yet: a chat command, a trace, tools, memory, quota tracking, offline mode. Nothing connects `ProviderLayer` to your settings yet.

Result kinds: T1 to T6 are `mock` (scripted fakes and `httpx.MockTransport`) or `local` (real runs on this machine). Only T7, if you run it, is `live`, and the agent has not run it.

## Setup

Run from the project folder. Every command uses the project's `.venv`, not the plain `python` on your PATH, which belongs to the old Mellow project.

```powershell
cd C:\Users\agraw\Music\House\house
.\.venv\Scripts\python.exe --version
```

Expect `Python 3.14.7`. Nothing else to install.

## Tests

### T1 — The full gate passes

**Do:**
```powershell
.\.venv\Scripts\mellow-verify.exe
$LASTEXITCODE
```
**Expect:** the output ends with this summary block, then `0` from `$LASTEXITCODE`. Above the summary, the tests section ends with `866 passed, 2 skipped` (the time after it will differ) and the architecture section ends with `Contracts: 5 kept, 0 broken.`
```
== summary ==
architecture: PASS
tests: PASS
evaluation: NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6))
```
**Why it matters:** this is the one command that must stay green. CP0 had 106 tests; the count now includes the provider port, error table, chain selection, layer, fake, HTTP adapter, stream parser, contract suite and the CI fix.
**Answer I need:** PASTE the summary block, the `passed` line and the number printed by `$LASTEXITCODE`.

### T2 — Both implementations pass the same contract suite

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests/contract -q
$out = .\.venv\Scripts\python.exe -m pytest tests/contract -v -rs
"fake passed: " + @($out | Select-String '\[fake.*PASSED').Count
"http passed: " + @($out | Select-String '\[http.*PASSED').Count
$out | Select-String '^SKIPPED'
```
**Expect:** the first command prints `79 passed, 2 skipped` (time differs). Then:
```
fake passed: 39
http passed: 37
SKIPPED [1] tests\contract\test_chat_model.py:541: http cannot produce configuration
SKIPPED [1] tests\contract\test_chat_model.py:541: http cannot produce unknown
```
The other 3 passes are HTTP-only timeout checks (39 + 37 + 3 = 79). The 2 skips are the `configuration` and `unknown` cases for the HTTP side. The test's author judged them not reachable through HTTP. That holds for `configuration` (the layer raises it), but not fully for `unknown`: I saw the HTTP adapter return `unknown` for a `302` reply. So the `unknown` skip is a small gap in the test, listed in the evidence record.
**Why it matters:** the fake used in every later test is only trustworthy if it behaves like the real adapter. One shared suite run against both is how that is checked. This is `mock` (the HTTP adapter runs against `httpx.MockTransport`, not a real server).
**Answer I need:** PASTE the output of all of it.

### T3 — Fallback: a retryable failure moves to the next model

**Do:** the first model fails with `rate_limited` (retryable), the second replies. No network, no key. Run this whole block:
```powershell
@'
import asyncio
from mellow.adapters.provider_fake import ScriptedChatModel, error_script, text_reply
from mellow.adapters.system_clock import SystemClock
from mellow.domain.providers.errors import ProviderErrorCode
from mellow.domain.providers.layer import ProviderLayer
from mellow.ports.chat_model import Message, ModelRef, ModelRequest, ModelTask, UsageReport

first = ScriptedChatModel([error_script(ProviderErrorCode.RATE_LIMITED, "groq", "model-a")], provider="groq", model="model-a")
second = ScriptedChatModel([text_reply("Hello", " there", usage=UsageReport(5, 2, 7))], provider="local", model="model-b")
models = {("groq", "model-a"): first, ("local", "model-b"): second}

class Recorder:
    def __init__(self):
        self.records = []
    def record(self, record):
        self.records.append(record)

recorder = Recorder()
chain = [ModelRef("groq", "model-a"), ModelRef("local", "model-b")]
layer = ProviderLayer({ModelTask.CHAT: chain}, lambda ref: models[(ref.provider, ref.model)], SystemClock(), recorder)
request = ModelRequest(task=ModelTask.CHAT, messages=(Message("user", "say hello"),))

async def main():
    return [event async for event in layer.stream(request)]

events = asyncio.run(main())
print("events:")
for event in events:
    print("  ", event)
print("records:")
for r in recorder.records:
    print("  ", r.provider, r.model, "fallback=" + str(r.fallback), r.outcome.value, "error=" + str(r.error_code), "tokens=" + str((r.prompt_tokens, r.completion_tokens, r.total_tokens)))
'@ | .\.venv\Scripts\python.exe -
```
**Expect:** exactly this (the caller sees the second model's reply and never sees the first model's error; two records, the second marked `fallback=True`):
```
events:
   TextDelta(text='Hello')
   TextDelta(text=' there')
   UsageReport(prompt_tokens=5, completion_tokens=2, total_tokens=7)
   Completed(finish_reason='stop')
records:
   groq model-a fallback=False error error=rate_limited tokens=(None, None, None)
   local model-b fallback=True completed error=None tokens=(5, 2, 7)
```
**Why it matters:** requirement that a rate-limited free tier does not end the conversation, and that the trace can tell a first-choice answer from a fallback answer. This is `mock`.
**Answer I need:** PASTE the output.

### T4 — A fatal failure stops at once and does not try the next model

**Do:** the first model fails with `auth` (fatal). The second model must receive nothing.
```powershell
@'
import asyncio
from mellow.adapters.provider_fake import ScriptedChatModel, error_script, text_reply
from mellow.adapters.system_clock import SystemClock
from mellow.domain.providers.errors import ProviderErrorCode
from mellow.domain.providers.layer import ProviderLayer
from mellow.ports.chat_model import Message, ModelRef, ModelRequest, ModelTask

first = ScriptedChatModel([error_script(ProviderErrorCode.AUTH, "groq", "model-a")], provider="groq", model="model-a")
second = ScriptedChatModel([text_reply("this must never be reached")], provider="local", model="model-b")
models = {("groq", "model-a"): first, ("local", "model-b"): second}

class Recorder:
    def __init__(self):
        self.records = []
    def record(self, record):
        self.records.append(record)

recorder = Recorder()
chain = [ModelRef("groq", "model-a"), ModelRef("local", "model-b")]
layer = ProviderLayer({ModelTask.CHAT: chain}, lambda ref: models[(ref.provider, ref.model)], SystemClock(), recorder)
request = ModelRequest(task=ModelTask.CHAT, messages=(Message("user", "say hello"),))

async def main():
    return [event async for event in layer.stream(request)]

events = asyncio.run(main())
print("events:")
for event in events:
    print("  ", event)
print("records:")
for r in recorder.records:
    print("  ", r.provider, r.model, "fallback=" + str(r.fallback), r.outcome.value, "error=" + str(r.error_code), "retryable=" + str(r.retryable))
print("requests received by the second model:", len(second.requests))
'@ | .\.venv\Scripts\python.exe -
```
**Expect:** exactly this, with `0` on the last line:
```
events:
   ErrorEvent(code='auth', safe_message='The model provider rejected the credentials.', retryable=False)
records:
   groq model-a fallback=False error error=auth retryable=False
requests received by the second model: 0
```
**Why it matters:** a wrong key must be reported, not hidden behind a working fallback. Otherwise a broken setup looks fine until the fallback also breaks. This is `mock`.
**Answer I need:** PASTE the output.

### T5 — Running out of models gives one safe error, and a secret never leaks

**Do:** both models fail with retryable errors. The first raises a connection error whose message contains a fake secret. The second returns HTTP 429 with the fake secret in a header and in the body. The fake secret is built at run time. No network is used (`httpx.MockTransport`).
```powershell
@'
import asyncio
import httpx
from mellow.adapters.http_model import HttpChatModel
from mellow.adapters.system_clock import SystemClock
from mellow.domain.providers.layer import ProviderLayer
from mellow.ports.chat_model import Message, ModelRef, ModelRequest, ModelTask

fake = "fake-" + "k" * 24  # built at run time, not a real key

def unreachable(request):
    raise httpx.ConnectError("could not reach the host, key=" + fake)

def limited(request):
    return httpx.Response(429, headers={"x-debug-key": fake}, text="rate limit hit for key " + fake)

def build(provider, model, handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return HttpChatModel(provider, model, "http://example.invalid/v1", api_key=fake, client=client)

models = {("groq", "model-a"): build("groq", "model-a", unreachable), ("local", "model-b"): build("local", "model-b", limited)}

class Recorder:
    def __init__(self):
        self.records = []
    def record(self, record):
        self.records.append(record)

recorder = Recorder()
chain = [ModelRef("groq", "model-a"), ModelRef("local", "model-b")]
layer = ProviderLayer({ModelTask.CHAT: chain}, lambda ref: models[(ref.provider, ref.model)], SystemClock(), recorder)
request = ModelRequest(task=ModelTask.CHAT, messages=(Message("user", "say hello"),))

async def main():
    return [event async for event in layer.stream(request)]

events = asyncio.run(main())
print("events:")
for event in events:
    print("  ", event)
print("records:")
for r in recorder.records:
    print("  ", r.provider, r.model, "fallback=" + str(r.fallback), r.outcome.value, "error=" + str(r.error_code))
everything = repr(events) + repr(recorder.records) + repr(list(models.values()))
print("number of events:", len(events))
print("fake secret visible anywhere:", fake in everything)
'@ | .\.venv\Scripts\python.exe -
```
**Expect:** exactly this. One final error event with a fixed message (the code is the last failure's), two records, and the secret nowhere:
```
events:
   ErrorEvent(code='rate_limited', safe_message='The model provider is rate limiting requests.', retryable=True)
records:
   groq model-a fallback=False error error=connection
   local model-b fallback=True error error=rate_limited
number of events: 1
fake secret visible anywhere: False
```
**Why it matters:** requirement 4.5, no key, header or raw provider body in any error, record or message. The adapter classifies by the HTTP status number and the exception class name only. This is `mock`.
**Answer I need:** PASTE the output.

### T6 — The layer rule really blocks `domain` importing `adapters`

**Do:** create a file in the `domain` layer that imports an adapter, which the rules forbid, and run the checker. Then delete the file and run it again.
```powershell
Set-Content -Path src\mellow\domain\providers\_probe.py -Value 'import mellow.adapters.http_model'
.\.venv\Scripts\lint-imports.exe
$LASTEXITCODE
Remove-Item src\mellow\domain\providers\_probe.py
Test-Path src\mellow\domain\providers\_probe.py
.\.venv\Scripts\lint-imports.exe
$LASTEXITCODE
```
**Expect:**
- First run: `Rule 2: domain does not import adapters BROKEN`, and also `Rule 3: only bootstrap imports adapters BROKEN` (both rules forbid this import), `Contracts: 3 kept, 2 broken.`, the line `mellow.domain.providers._probe -> mellow.adapters.http_model (l.1)` (it appears under both broken rules), and `1` from `$LASTEXITCODE`.
- `Test-Path` prints `False`.
- Second run: `Contracts: 5 kept, 0 broken.` and `0`.
If the `_probe.py` file is still there at the end, delete it before you continue.
**Why it matters:** the HTTP adapter now exists, so the rule "domain never names an adapter" has something real to guard. This shows it fails when it should and recovers when the violation is removed.
**Answer I need:** PASS / FAIL, plus PASTE of the `BROKEN` lines and the `_probe -> mellow.adapters.http_model` line.

### T7 — One real call to a real provider (optional, live, your own key)

This is the first time the HTTP adapter meets a real provider. **The agent has not run this against any real provider and has not read your `.env`.** The agent ran the same snippet against a small stand-in server on `127.0.0.1` (a real local socket, no internet) and the Expect text comes from that `local` stub run. A real provider run is yours.

What it checks, honestly: the adapter assumes that a provider sends `data: [DONE]` at the end, sends a non-null `finish_reason` before it, and (because the adapter asks for it) sends token usage in a final chunk. Those are exactly the assumptions that a real provider can contradict. The three hosted base URLs in the code (Groq, OpenRouter, NVIDIA) were written from memory and have not been verified. **A failure here is valuable information, not a nuisance.** If it fails, paste the printed code. The snippet prints no key, no header and no URL.

**Do:**
1. Open your provider's dashboard and copy the exact id of a model you may use (a free one is fine).
2. Edit the two lines at the top of the snippet: `PROVIDER` (`groq`, `openrouter`, `nvidia` or `local`) and `MODEL` (replace the placeholder; do not guess an id).
3. Run it from the project folder, so that it finds your `.env`. It needs `MELLOW_TIMEZONE` and the key for that provider (or `LOCAL_BASE_URL` for `local`) in `.env`.
```powershell
@'
import asyncio
import sys
from pathlib import Path

from mellow.adapters.http_model import HttpChatModel, default_base_url
from mellow.bootstrap.settings import load_settings_from_process
from mellow.ports.chat_model import CallOptions, Completed, ErrorEvent, Message, ModelRequest, ModelTask, TextDelta, UsageReport
from mellow.shared.types import Ok

PROVIDER = "groq"  # one of: groq, openrouter, nvidia, local
MODEL = "<model id from your provider dashboard>"  # EDIT THIS: the exact model id your provider lists
PROMPT = "Reply with the single word: ready"

if MODEL.startswith("<"):
    print("Edit MODEL at the top of the snippet first.")
    sys.exit(2)
loaded = load_settings_from_process(Path(".env"))
if not isinstance(loaded, Ok):
    print("settings problem:", loaded.error.safe_message)
    sys.exit(2)
settings = loaded.value
keys = {"groq": settings.groq_api_key, "openrouter": settings.openrouter_api_key, "nvidia": settings.nvidia_api_key}
secret = keys.get(PROVIDER)
base_url = settings.local_base_url if PROVIDER == "local" else default_base_url(PROVIDER)
if base_url is None or (PROVIDER != "local" and secret is None):
    print("not configured: the key or base URL for", PROVIDER, "is missing in .env")
    sys.exit(2)

async def main() -> int:
    model = HttpChatModel(PROVIDER, MODEL, base_url, api_key=secret.reveal() if secret else None)
    request = ModelRequest(
        task=ModelTask.CHAT,
        messages=(Message("user", PROMPT),),
        options=CallOptions(max_tokens=20, timeout_seconds=30.0),
    )
    types, text, usage, finish, error_code = [], [], None, None, None
    try:
        async for event in model.stream(request):
            types.append(type(event).__name__)
            if isinstance(event, TextDelta):
                text.append(event.text)
            elif isinstance(event, UsageReport):
                usage = (event.prompt_tokens, event.completion_tokens, event.total_tokens)
            elif isinstance(event, Completed):
                finish = event.finish_reason
            elif isinstance(event, ErrorEvent):
                error_code = event.code
    finally:
        await model.aclose()
    print("event types:", types)
    print("streamed text:", repr("".join(text)))
    if error_code is not None:
        print("ERROR code:", error_code)
        return 1
    if finish is None:
        print("stream ended with no Completed and no error (truncated)")
        return 1
    print("finish_reason:", finish)
    print("usage (prompt, completion, total):", usage)
    return 0

sys.exit(asyncio.run(main()))
'@ | .\.venv\Scripts\python.exe -
$LASTEXITCODE
```
**Expect:** against the local stub (provider `local`, model `stub-model`) the snippet printed the following and exited `0`. Your real provider's text and token numbers will differ; the shape should match.
```
event types: ['TextDelta', 'TextDelta', 'UsageReport', 'Completed']
streamed text: 'ready'
finish_reason: stop
usage (prompt, completion, total): (11, 2, 13)
```
Other results I saw, so you can recognise them: with the placeholder `MODEL` left unedited it printed `Edit MODEL at the top of the snippet first.` and exited `2`. When the stub answered HTTP 429, it printed `event types: ['ErrorEvent']`, `streamed text: ''`, `ERROR code: rate_limited` and exited `1`. The usage line may show `None` values for a provider that does not report usage, and an event list without `UsageReport` is not an error by itself.
**Why it matters:** every earlier test uses a script or a stub that was written from the same assumptions as the adapter. Only a real provider can show whether those assumptions are right. A real result here is a `live` sample from one call, not a benchmark.
**Answer I need:** PASTE the printed lines and `$LASTEXITCODE`, or SKIP if you do not want to use a key. Say which provider you used. If it printed `ERROR code: ...` or a `settings problem`, paste that code or line; it holds no key. **Do not paste your `.env`, your key, or anything else from the dashboard.**

## Things that should NOT work yet

Seeing these absent is a pass.

- There is **no chat command**. Running `.\.venv\Scripts\mellow.exe` fails with `ModuleNotFoundError: No module named 'mellow.interfaces.launcher'`. That is the expected result.
- No trace exists. The `ProviderLayer` writes its per-attempt `ModelCallRecord` only to a recorder object that is passed in (T3 uses a small class for that). CP2 connects it to the trace.
- No tool use, no memory, no evaluation scoring.
- No quota tracking and no offline mode.
- The `ProviderLayer` is not yet wired to your settings. `MELLOW_CHAT_MODELS` is read and validated by the settings loader, but nothing consumes it yet.
- The hosted base URLs (Groq, OpenRouter, NVIDIA) and the wire-format assumptions (`[DONE]`, a final usage chunk, `finish_reason`) are **unverified against live providers** until a live call confirms them (T7, and later the live benchmark tasks).
- Python 3.12 and 3.13 have not been exercised locally. Everything ran on 3.14.7.
- **GitHub CI for CP0 failed** on its first run (run `47497360718`, commit `0b7c922`, both Python versions, step `Verify`). The agent could not read the log. The fix in this working tree was reproduced against a system-Python layout on this machine, but it is **unverified on GitHub** until the next push has a green run. Do not treat CI as fixed.
- Nothing is committed. CP1 sits in the working tree until you accept it. Do not run `git clean`, `git checkout .`, `git reset --hard` or `git stash`, and do not delete the untracked files.

## Your answers

| Test | Result | What you saw / pasted output |
| --- | --- | --- |
| T1 | Ran by Owner; output matches Expect (agent comparison) | `866 passed, 2 skipped in 7.12s`; summary `architecture: PASS` / `tests: PASS` / `evaluation: NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6))`; exit code `0`. Architecture section showed `Analyzed 24 files, 18 dependencies.` and `Contracts: 5 kept, 0 broken.` |
| T2 | Ran by Owner; output matches Expect (agent comparison) | `79 passed, 2 skipped in 0.88s`; `fake passed: 39`; `http passed: 37`; `SKIPPED ... http cannot produce configuration`; `SKIPPED ... http cannot produce unknown` |
| T3 | Ran by Owner; output matches Expect (agent comparison) | Events `TextDelta(Hello)`, `TextDelta( there)`, `UsageReport(5, 2, 7)`, `Completed(stop)`. Records: `groq model-a fallback=False error error=rate_limited tokens=(None, None, None)` then `local model-b fallback=True completed error=None tokens=(5, 2, 7)` |
| T4 | Ran by Owner; output matches Expect (agent comparison) | One `ErrorEvent(code=auth, retryable=False)`; one record `groq model-a fallback=False error error=auth retryable=False`; `requests received by the second model: 0` |
| T5 | Ran by Owner; output matches Expect (agent comparison) | One final `ErrorEvent(code=rate_limited, retryable=True)`; records `groq model-a ... error=connection` then `local model-b fallback=True ... error=rate_limited`; `number of events: 1`; `fake secret visible anywhere: False` |
| T6 | Ran by Owner; output matches Expect (agent comparison) | `Rule 2 ... BROKEN`, `Rule 3 ... BROKEN`, `Contracts: 3 kept, 2 broken.`, `mellow.domain.providers._probe -> mellow.adapters.http_model (l.1)`, exit `1`; then `Test-Path` `False`; re-run `Contracts: 5 kept, 0 broken.`, exit `0` |
| T7 (optional) | NOT RUN | Not run. The real-provider check (first contact of the adapter with a live Groq/OpenRouter/NVIDIA endpoint, the three hosted base URLs and the `[DONE]`/usage assumptions) therefore remains **unverified** and carries forward to m01 task group 9. |

## Checkpoint verdict

**Accept** (Owner, 2026-12-05): "Accept and move to next thing".

Owner feedback on this guide, verbatim: "I Don't think these test make sense beacuse these could have been doen by you as well, lollll, but i guess its oki - though when i said that i will test them myself, by that i meant to say to test it an user point of view not this terminal thing".

Agent notes on this verdict:

- The feedback is accepted as correct. CP1 has no user-facing behaviour, and T1-T6 repeated checks the agent had already run. Decision 0005 changes how later checkpoints are tested: hands-on tests only where there is something to observe.
- T7 (the one check only the Owner can do, against a real provider) was not run, so this acceptance covers the offline provider layer only. Live provider behaviour is unverified.
- The commit carries the fix for the CP0 CI failure. That fix is verified locally only; the next GitHub run is the check.
