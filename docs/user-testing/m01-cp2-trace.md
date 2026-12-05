# m01 CP2: Trace stream and persistence: review guide

- **Status:** User-verified (Owner verdict: Accept), committed
- **Commit:** `checkpoint(m01): add trace persistence, live bus and replay` on `milestone/m01-brain` (see `git log`)
- **Time needed:** about 5 minutes
- **You need:** nothing installed or configured. The only command is optional (see "One optional command").

Per Decision 0005, CP2 has nothing you can use or watch yet, so this is a short review guide and not a set of tests. The agent ran every check itself and the results are in `docs/evidence/m01-cp2-trace.md`. You are asked to read, to answer one real question (Q1) and to say whether you object to one design note (Q2).

## What was built

You want to watch how Mellow produces a reply. The trace is the record that makes that possible. CP2 builds the record and the machinery around it. Nothing writes to it yet except tests.

- **A fixed list of nine step types** (`src/mellow/domain/trace/events.py`): input received, context assembled, model call, tool invoked, tool result, reply delta, reply completed, reply incomplete, health changed. Each step has a fixed set of fields and every field is checked: numbers must be counts or durations, names must be short identifiers, states come from a closed list. A step that does not fit is refused and returns an error value.
- **A privacy rule for that list** (Decision 0007, your question Q1 below): a step records the *shape* of what happened, such as how many characters, which tool, which model, how long, which error code. It has no field meant for the words themselves.
- **A secret filter** (`redaction.py`): before any step is saved or shown, API-key shapes, authorization headers, raw provider bodies and any key you configured are replaced by a marker such as `[redacted:credential_pattern]`.
- **A trace file** (`src/mellow/adapters/sqlite_trace_store.py`): a SQLite database that only ever gets steps added. It opens an existing file, upgrades its layout step by step without losing rows (it copies the file to a `.bak` first), refuses a file written by a newer version, and reports a damaged row as an error without breaking other traces.
- **A live feed** (`bus.py`): the future Trace terminal will listen here. A slow or vanished listener never slows a reply. If a listener falls behind it loses its oldest steps and the feed counts how many it missed. The saved trace keeps everything.
- **The emitter** (`emitter.py`): for each step it numbers it (1, 2, 3, ...), runs the secret filter, saves it, then feeds it live. If saving fails, the step still goes live and the failure is reported with a fixed safe code. A small recorder turns each model attempt from the provider layer (CP1) into a "model call" step, so a fallback shows up as two steps.
- **Replay** (`replay.py`): reads a saved trace back in order, says "not found" for an unknown id, and reports gaps instead of hiding them.
- **A whole-request test** (`tests/integration/test_trace_flow.py`): plays a pretend request through the real file, feed and filter, and checks that the live view, the saved rows and the replay are the same steps, that planted fake secrets appear nowhere, and that a listener leaving mid-reply changes nothing else.

Two decisions were recorded: [0007](../decisions/0007-trace-records-shape-not-conversation-text.md) (shape, not words) and [0008](../decisions/0008-trace-store-port-location.md) (where the trace store's interface lives in the code).

## What the agent verified

All of it is `mock` or `local`. Nothing is `live`. Python 3.14.7 only.

- Full gate, `mellow-verify`: architecture PASS (`Contracts: 5 kept, 0 broken.`), tests PASS (`1234 passed, 2 skipped`), evaluation NOT AVAILABLE (the harness is built later, task 7.6). Exit 0. With `--strict` the missing evaluation counts as a failure and the exit code is 1, as designed.
- By folder: unit 1093, property 4, contract 117 plus 2 skipped, integration 14, architecture 6.
- The new trace tests were run three times in a row (69 passed each time). The whole suite also passes with the console encoding set to `cp1252`.
- The layering rules bite: a deliberate wrong-direction import in the trace code broke the checker (exit 1), and was removed again (5 kept, 0 broken). The same for an upward import from `ports`.
- Secret checks: the repository secret-scan test passes, the new and changed files hold no key-shaped text, `.env` is ignored and not listed by git, and the pre-write guard still blocks a fake key and a `.env` write.
- A privacy check against the real code: a fake sentence planted in every field of every step type was refused in all 94 attempts (details and exceptions under "Known limitations").
- Python 3.12 and 3.13 (where GitHub CI runs): the agent read the new code and tests for version-specific behaviour and found none. That is a reading, not a test.
- **CI has not run on this code.** The last green CI run (3.12 and 3.13) was for the earlier commit `18b414a`. The code in this checkpoint has never run on GitHub or on Python 3.12 or 3.13.

## Things that should NOT work yet

Seeing these absent is a pass.

- **No chat, no Trace terminal.** Nothing for you to type into or look at.
- **No reasoning loop.** Nothing produces a reply, so nothing emits trace steps except the tests. The trace is built and verified in isolation.
- **The program does not open a trace file yet.** The file location and the wiring to settings come with the Core Service (CP5). Only tests create trace files, in temporary folders.
- **No evaluation harness, no tools, no memory.** Later checkpoints.
- **No deletion.** The trace store has no delete or edit operation by design. Deleting on your request arrives with m02 and needs its own design.
- **Nothing is committed.** CP2 sits in the working tree until you give a verdict. Do not run `git clean`, `git checkout .`, `git reset --hard` or `git stash`, and do not delete the untracked files.

## Known limitations

- **Tool arguments can carry words.** The only field that holds free-form data is `tool.invoked.arguments`, because requirement 8.7 asks for the validated arguments to be recorded. If a tool takes a search query, that query is stored in the trace. The secret filter removes key shapes and configured secrets, not ordinary words, so a sentence in a tool argument is saved as written. The agent confirmed this with a fake sentence. This is a known limit, not fixed in CP2.
- **Short words can pass in name fields.** Name and code fields refuse text with spaces or punctuation but accept a short run of letters, digits and hyphens. The agent put a hyphenated version of its fake sentence into every field and 14 of 40 accepted it. Decision 0007 says the schema leaks nothing "by construction"; that is true for sentences with spaces, and not for hyphenated words or tool arguments. The decision text was not changed by this checkpoint.
- **The secret filter is pattern based.** It misses a secret that is encoded, split, or shorter than 8 characters inside other letters and digits (documented in `redaction.py`).
- **Saves may lose the last few steps on power loss.** The database uses a fast-but-safe setting (`synchronous = NORMAL`). An application crash loses nothing that was committed; a sudden power loss can drop the last few.
- **Store calls are synchronous.** They are short, and they run on the same thread that handles the request.
- **A laggy live listener loses its oldest steps.** By design. The count is kept and the saved trace is complete.
- **Python 3.12 and 3.13 are unproven.** Local runs used 3.14.7 only. The risk review turned up one test that does not exercise the path it is named for (a live listener whose event loop has already closed). The path itself works when exercised by hand on 3.14.7. GitHub CI on 3.12 and 3.13 is the real check, after a push.

## One optional command

You do not need to run anything. If you want to see the gate for yourself, from `C:\Users\agraw\Music\House\house`:

```powershell
.\.venv\Scripts\mellow-verify.exe
$LASTEXITCODE
```

**Expect:** the tests section ends with `1234 passed, 2 skipped` (the time differs), the architecture section ends with `Contracts: 5 kept, 0 broken.`, and the output ends with this summary block, then `0`:
```
== summary ==
architecture: PASS
tests: PASS
evaluation: NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6))
```
**Answer I need:** PASTE the summary block and the number printed by `$LASTEXITCODE`, or SKIP.

## Questions only you can answer

### Q1: What should the trace contain? (Decision 0007)

Today the trace records the shape of a conversation: lengths, counts, tool names, durations, error codes. It does not record the words. You read the words in the chat window, and the Trace terminal will show the path a reply took. Do you accept this, or do you prefer one of these?

- **(a) The trace also shows redacted text locally.** You would see in the Trace terminal what was asked and answered, with key shapes removed. The cost: redaction is by pattern and removes secrets, not ordinary words, so the trace becomes a second store of your conversations that m02's design has not planned and that has no retention or delete rule. To change later: a new Decision Record, a schema version bump, a text field in each step type, and a change to the test that forbids text fields. Going back is harder, because the store has no delete operation, so text already saved stays until a purge feature exists.
- **(b) No record of content at all.** Not even lengths and counts: the trace would show only which steps ran, which tool, which model, how long and which error codes. This is the most private choice, but it drops the character counts and token numbers that help explain a cut-off or oversized reply, and the trace list would no longer say "chat, 42 chars". To change later: remove those fields with a schema version bump and update the tests. Steps saved before the change keep their old fields (the store cannot delete), and adding the fields back later is a small additive change.

Keep in mind when you choose: the agent's check found that words can still enter through tool arguments and through hyphenated names (see Known limitations). Today the shape-only rule keeps out sentences with spaces, and nothing keeps out a search query typed into a tool argument.

**Answer I need:** one of: accept as it is / (a) / (b), plus any reason.

### Q2: Where does the trace store's interface live? (Decision 0008)

The interface that says what a trace store must do sits in `domain/trace/store.py` and not in the `ports` folder, because it is written in terms of a domain type and the layering rules do not let `ports` import `domain`. All five layering rules still pass. This is a note only. **Accept unless you object.**

**Answer I need:** ACCEPT, or OBJECT with a sentence.

### Q3: Anything else you want in the Trace terminal?

When you imagine watching a reply being produced in the Trace terminal, is there something you would want to see that the nine step types above do not give you?

**Answer I need:** DESCRIBE in a sentence or two, or "nothing".

## Your answers

| Question | Answer | Notes |
| --- | --- | --- |
| Q1 (trace content: accept / a / b) | Accept as it is, with structured diagnostics and token counts | Keep shape-only trace. Include input/prompt tokens, output/completion tokens and total tokens, plus as much structured diagnostic information as possible. Do not put ordinary conversation text in the main trace. |
| Q2 (decision 0008: accept / object) | ACCEPT | The trace-store interface location is accepted. |
| Q3 (anything else to see in the trace) | Accepted with the maximum useful structured detail | Capture provider/model, fallback, latency, first-event latency, input/output/total tokens, context counts, tools offered and invoked, validated arguments, result status, errors, health changes, persistence status and replay gaps, without turning the main trace into raw conversation storage. |
| Optional command (summary block and exit code) | SKIPPED | The Owner did not need to repeat the optional gate command. Agent verification already recorded the result. |

## Checkpoint verdict

**Accept** (Owner, 2026-12-06): "Oki lets go with A for Q1 and also make sure i see the token count as well for input and output, this way we cant rack the token usage as well / Accpet / I Want as much info as we can get, obviously don't show all the info in mainstream, but we must have all the info we ever gonna need so we can track everything form its core"

Agent interpretation recorded for implementation: the trace remains shape-only for ordinary conversation text, but structured diagnostics are maximised. `model.call` records prompt/input tokens, completion/output tokens and total tokens when the provider reports them, alongside provider, model, fallback, latency, first-event latency, outcome, error code and finish reason. Tool arguments remain bounded validated data and may contain ordinary query text; the privacy limitation stays visible rather than being hidden.

