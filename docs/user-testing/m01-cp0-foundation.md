# m01 CP0 — Foundation: user test guide

- **Status:** User-verified (Owner verdict: Accept), committed
- **Commit:** `checkpoint(m01): establish project foundation` on `milestone/m01-brain` (see `git log`)
- **Time needed:** about 20 minutes
- **You need:** Windows PowerShell open in `C:\Users\agraw\Music\House\house`, the project's `.venv` (already created there), and a text editor for T8. No network, no API call and no model is used by any test.

## What was built

The project skeleton and its safety net. Nothing here talks to a model yet.

- A Python package `mellow` with its layer folders (`shared`, `ports`, `domain`, `application`, `adapters`, `features`, `interfaces`, `bootstrap`) and a rule checker (import-linter, 5 rules) that fails if a lower layer imports an upper one.
- Small shared building blocks: a clock, typed errors that never carry a secret, id generation, and a `Result` type for expected failures.
- A settings loader that reads `.env` plus the environment, wraps API keys so they print as `Secret(***)`, requires `MELLOW_TIMEZONE`, and refuses a non-loopback bind address.
- One command, `mellow-verify`, that runs the architecture check, the tests and (later) the evaluation, and prints a summary.
- A secret scan over tracked files, the pre-write guard `scripts/guard.py`, and a GitHub Actions workflow file `.github/workflows/verify.yml`.
- Two editor hooks, `tests-on-save` and `verify-before-stop`, now enabled and pointed at the project's own Python.

What does **not** exist yet: any model call, memory, trace, tool, chat or evaluation scoring. The `mellow` and `mellow-trace` commands do not exist. See "Things that should NOT work yet".

All results in this guide are `local`: real runs on this machine, with no hosted provider involved.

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

**Expect:** the output ends with this summary block, then `0` from `$LASTEXITCODE`. Above the summary, the tests section ends with `106 passed` (the time after it will differ) and the architecture section ends with `Contracts: 5 kept, 0 broken.`

```
== summary ==
architecture: PASS
tests: PASS
evaluation: NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6))
```

**Why it matters:** this is the single command that must stay green from now on. Evaluation reporting NOT AVAILABLE, instead of a silent pass, is deliberate.
**Answer I need:** PASTE the summary block and the number printed by `$LASTEXITCODE`.

### T2 — Strict mode refuses an unavailable stage

**Do:**

```powershell
.\.venv\Scripts\mellow-verify.exe --strict
$LASTEXITCODE
```

**Expect:** the same architecture and tests sections, then this summary and `1` from `$LASTEXITCODE`:

```
== summary ==
architecture: PASS
tests: PASS
evaluation: FAIL (evaluation harness not built yet (m01 task 7.6) (--strict: unavailable stage counts as failure))
```

**Why it matters:** once the evaluation harness exists, CI runs with `--strict`, so a missing stage can never pass unnoticed.
**Answer I need:** PASTE the summary block and the exit code.

### T3 — The layer rule really blocks a bad import

**Do:** create a file in the `domain` layer that imports from the `interfaces` layer, which the rules forbid, and run the checker. Then delete the file and run it again.

```powershell
Set-Content -Path src\mellow\domain\_probe.py -Value 'import mellow.interfaces'
.\.venv\Scripts\lint-imports.exe
$LASTEXITCODE
Remove-Item src\mellow\domain\_probe.py
Test-Path src\mellow\domain\_probe.py
.\.venv\Scripts\lint-imports.exe
$LASTEXITCODE
```

**Expect:**

- First run: `Rule 1: interfaces > application > domain > ports > shared BROKEN`, `Contracts: 4 kept, 1 broken.`, a line `mellow.domain._probe -> mellow.interfaces (l.1)`, and `1` from `$LASTEXITCODE`.
- `Test-Path` prints `False`.
- Second run: `Contracts: 5 kept, 0 broken.` and `0`.

If the `_probe.py` file is still there at the end, delete it before you continue.

**Why it matters:** an architecture rule that has never been seen failing proves nothing. This shows it fails when it should and recovers when the violation is removed.
**Answer I need:** PASS / FAIL, plus PASTE of the `BROKEN` line and the `mellow.domain._probe -> mellow.interfaces` line.

### T4 — Your `.env` is protected from git

**Do:**

```powershell
git check-ignore -v .env
git status --short
```

**Expect:** the first command prints a line ending in `.env` that names the rule (it printed `.gitignore:2:.env	.env` here). The second command lists untracked and modified files, because CP0 is not committed yet, but **no line mentions `.env`**. (`.env.example` is already tracked and unchanged, so it does not appear either.)

**Why it matters:** your real keys sit in `.env`. A commit must never be able to pick them up.
**Answer I need:** PASTE the output of both commands. **Do not paste the content of `.env`.**

### T5 — The secret guard blocks a fake key

**Do:** this builds a fake key-shaped value at run time and sends it to the guard as a write request. No real key is used and none appears in this file.

```powershell
$fake = 'gsk_' + ('a' * 30)
@{ tool_input = @{ path = 'src/mellow/x.py'; text = "KEY=$fake" } } | ConvertTo-Json -Compress | .\.venv\Scripts\python.exe scripts\guard.py
$LASTEXITCODE
```

**Expect:** a message that starts `Blocked by scripts/guard.py: content written to src/mellow/x.py matches a Groq API key pattern` and then `2`.

**Why it matters:** this is the control that stops a key from being written into a tracked file.
**Answer I need:** PASTE the message and the exit code.

### T6 — Settings never print a key

**Do:** uses a fake value built at run time.

```powershell
@'
from mellow.bootstrap.settings import load_settings
fake = "fake-" + "k" * 24
r = load_settings(None, {"MELLOW_TIMEZONE": "Asia/Kolkata", "GROQ_API_KEY": fake})
print(r.value)
print(repr(r.value.groq_api_key))
print("fake value visible in output:", fake in str(r.value))
'@ | .\.venv\Scripts\python.exe -
```

**Expect:** three lines. The first is one long `Settings(...)` line containing `groq_api_key=Secret(***)`. The second is `Secret(***)`. The third is `fake value visible in output: False`.

**Why it matters:** an accidental `print(settings)` or log line must not leak a key.
**Answer I need:** PASTE the three lines.

### T7 — The timezone is required, with no default

**Do:**

```powershell
@'
from mellow.bootstrap.settings import load_settings
r = load_settings(None, {})
print(type(r).__name__)
print(r.error.safe_message)
'@ | .\.venv\Scripts\python.exe -
```

**Expect:**

```
Err
MELLOW_TIMEZONE is required: set an IANA timezone name such as Asia/Kolkata
```

**Why it matters:** no geographic default is hard-coded. Time zone handling must come from your own setting.
**Answer I need:** PASTE the two lines.

### T8 — Your real `.env` is understood by the loader

This is the only test that touches your real `.env`. **I did not run it against your real file and have not read that file.** I ran the same snippet against a fake `.env` in a temporary folder (since deleted) and the Expect text below comes from that run.

**Step 1: edit your `.env` by hand in a text editor.**

- Add a line `MELLOW_TIMEZONE=<your IANA zone>`, for example the zone name your `.env.example` suggests, `Asia/Kolkata`, if that is yours. The new project has no default timezone, so until this line exists the loader refuses to start.
- If your `.env` still has `LMSTUDIO_BASE_URL=...` from the old Mellow project, rename that name to `LOCAL_BASE_URL`. The new project reads `LOCAL_BASE_URL` only and ignores the old name. Without the rename, loading still works, but the local server URL reads as absent.

**Step 2: run this.** It prints only yes/no presence flags, the timezone name and the bind address. It never prints a key or a URL.

```powershell
@'
from pathlib import Path
from mellow.bootstrap.settings import load_settings
from mellow.shared.types import Ok

r = load_settings(Path(".env"), {})
if isinstance(r, Ok):
    s = r.value
    print("loaded: True")
    print("groq_key_present:", s.groq_api_key is not None)
    print("openrouter_key_present:", s.openrouter_api_key is not None)
    print("nvidia_key_present:", s.nvidia_api_key is not None)
    print("local_base_url_present:", s.local_base_url is not None)
    print("timezone:", s.owner_timezone.key)
    print("bind:", s.bind_host, s.bind_port)
else:
    print("loaded: False")
    print("problem:", r.error.safe_message)
'@ | .\.venv\Scripts\python.exe -
```

**Expect:** with a fake `.env` that had a Groq key, an NVIDIA key, an empty OpenRouter key, `LOCAL_BASE_URL` set and `MELLOW_TIMEZONE=Asia/Kolkata`, the run printed:

```
loaded: True
groq_key_present: True
openrouter_key_present: False
nvidia_key_present: True
local_base_url_present: True
timezone: Asia/Kolkata
bind: 127.0.0.1 8765
```

Your own flags depend on which keys you have filled in. A `False` for a key you did fill in means the name in your `.env` does not match, so tell me which name. If you run it before Step 1, you should instead see `loaded: False` and `problem: MELLOW_TIMEZONE is required: set an IANA timezone name such as Asia/Kolkata`. If `problem:` names another variable, for example `MELLOW_BIND_PORT`, one of your values is invalid; the message names the variable and never shows its value.

**Why it matters:** this is the first time the new settings loader meets your real configuration. It checks that the variable names match without exposing any key.
**Answer I need:** PASTE the printed lines. They hold no key or URL value.

### T9 — The hooks run (optional)

**Do:** open the project in the editor, change nothing meaningful, and save any file under `src\mellow` (for example add a blank line to `src\mellow\shared\ids.py` and save, then remove it). Separately, notice whether a verification run starts when an agent session finishes.

**Expect:** saving a `.py` file under `src\mellow` triggers `tests-on-save`, which runs `.venv\Scripts\python.exe -m pytest tests/unit tests/property -x -q` (I saw this command print `102 passed` when run by hand). Ending an agent session triggers `verify-before-stop`, which runs `.venv\Scripts\python.exe -m mellow.verify`.

**Why it matters:** these hooks are meant to catch a regression the moment it happens. Hook behaviour depends on your editor, and I could only run the two commands by hand, not trigger the hooks themselves. This test is optional.
**Answer I need:** YES / NO for "did a test run start after saving?", or DESCRIBE what you saw. Skip it if your editor shows nothing.

## Things that should NOT work yet

Seeing these absent is a pass.

- The `mellow` and `mellow-trace` commands fail, because their modules do not exist yet. A `ModuleNotFoundError` or `ImportError` is the expected result.
- No model is called. No hosted provider and no local model is contacted, and no API key is used.
- There is no memory, no trace and no tool.
- There is no evaluation scoring. The evaluation stage reads NOT AVAILABLE (T1) and fails in strict mode (T2).
- The GitHub Actions workflow `.github/workflows/verify.yml` has not run on GitHub. It exists and was never executed there.
- Python 3.12 and 3.13 have not been exercised locally. All runs used Python 3.14.7. The workflow lists 3.12 and 3.13, and those have not run.
- Nothing is committed. CP0 sits in the working tree until you accept it. Do not run `git clean`, `git checkout .`, `git reset --hard` or `git stash`, and do not delete the untracked files.

## Your answers

| Test | Result | What you saw / pasted output |
| --- | --- | --- |
| T1 | PASS | "Perfect output as you mentioned to be expected - pass". No output pasted; the Owner stated it matched. |
| T2 | PASS | "also perfect as expected written in the doc - pass". No output pasted. |
| T3 | PASS | "same as expected - pass". No output pasted. |
| T4 | PASS | "pass". No output pasted. |
| T5 | PASS | "pass". No output pasted. |
| T6 | PASS | `Settings(owner_timezone=zoneinfo.ZoneInfo(key='Asia/Kolkata'), bind_host='127.0.0.1', bind_port=8765, groq_api_key=Secret(***), openrouter_api_key=None, nvidia_api_key=None, local_base_url=None, chat_models=(), evaluation_models=())` / `Secret(***)` / `fake value visible in output: False` |
| T7 | PASS | `Err` / `MELLOW_TIMEZONE is required: set an IANA timezone name such as Asia/Kolkata`. Owner note: "but bro i have setted the time zone already and other env things already in the main .env file". Agent clarification: T6 and T7 use a fake in-memory environment, not `.env`, so `Err` is the expected result; T8 is the test that reads the real `.env`. |
| T8 | PASS | `loaded: True` / `groq_key_present: True` / `openrouter_key_present: True` / `nvidia_key_present: True` / `local_base_url_present: True` / `timezone: Asia/Kolkata` / `bind: 127.0.0.1 8765`. The Owner also sent a screenshot of the `.env` editor; it showed the beginning of three keys, so the Owner was advised that it counts as shared. |
| T9 (optional) | SKIPPED | Owner: "about the T9 test so i never understood". Optional; not run. Hook behaviour on save remains unconfirmed. |

## Checkpoint verdict

**Accept** (Owner, 2026-12-05).

Owner's words: "Everything is acceptes ... I am comepltetly satuisfued with the thing you have created and security risk measures, i tested manually and it shown no way of leaking an api key or commiting them to github, Though this isn't a interface of any real build here that i can test and say if i felt good and is satisfied with the response and working of ai, it was all cli or basic tests related to security and measures before we dive into real app - So I am well satisfied and would like to proceed to CP1 now"

Noted limits of this acceptance, from the Owner and the record: CP0 has no user-facing AI behaviour to judge, so this accepts the foundation and the security controls only. T9 was skipped, so the editor hooks are unconfirmed when triggered by a save. The GitHub Actions workflow and Python 3.12 / 3.13 have not run yet and are checked by the first push.


## Addendum (2026-12-05, written by the agent after your verdict)

Your answers and verdict above are unchanged. This note records what happened afterwards.

CP0 was committed and pushed as `0b7c922`. The GitHub Actions workflow `verify` (run `47497360718`) **failed on both Python 3.12 and 3.13**: the install worked, and the `Verify` step exited 1 after about 5 seconds. The log could not be read, so the cause is not seen directly. It was reproduced here that one CP0 test (`tests/architecture/test_layers.py`) looked for the `lint-imports` program beside `python.exe`, which is true only inside a virtualenv. That is probably what failed on GitHub, but it is inferred, not confirmed.

What this does not change: your T1 to T8 results were real local results and still stand. What it does change: the workflow line under "Things that should NOT work yet" ("has not run on GitHub") is no longer true. It has run, and it failed.

A fix is in the uncommitted CP1 working tree and is **not verified on GitHub**. The next push, which only happens after you approve it, is the real check. See `m01-cp1-providers.md` and `docs/evidence/m01-cp0-foundation.md` (addendum).
