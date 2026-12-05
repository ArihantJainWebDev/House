# m01 CP0 — Foundation
- **Date:** 2026-12-05
- **Commit:** none yet: pending Owner test (HEAD is still `b1840be` on `milestone/m01-brain`; all CP0 work is uncommitted, Decision 0003)
- **Machine:** Windows laptop, 12 GB RAM, RTX 3050 6 GB. Python 3.14.7 in the project-local `.venv`. Hardware figures are the project's standing description and were not re-measured.
- **Requirements covered:** child 1.1, 1.2, 1.6, 2.1, 2.2, 2.3, 2.4, 2.5, 3.2, 4.2, 4.5, 10.2, 10.4 (the requirement ids named by tasks 1.1–1.8) → parent requirements per `m01-brain/requirements.md` (not re-traced in this record)

All results below are `local`: real runs on this machine. No hosted provider, no model and no network call was involved.

## Commands and results
| Command | Kind | Result |
| --- | --- | --- |
| `.\.venv\Scripts\mellow-verify.exe` | local | exit 0. architecture: PASS (`Contracts: 5 kept, 0 broken.`, 16 files, 3 dependencies analysed). tests: PASS (`106 passed in 4.38s`). evaluation: NOT AVAILABLE (evaluation harness not built yet (m01 task 7.6)) |
| `.\.venv\Scripts\mellow-verify.exe --strict` | local | exit 1. architecture: PASS, tests: PASS (`106 passed in 4.40s`), evaluation: FAIL (evaluation harness not built yet (m01 task 7.6) (--strict: unavailable stage counts as failure)) |
| `.\.venv\Scripts\python.exe -m pytest -q` | local | exit 0, `106 passed in 4.42s` |
| `.\.venv\Scripts\python.exe -m pytest tests/unit -q` | local | `100 passed in 2.00s` |
| `.\.venv\Scripts\python.exe -m pytest tests/property -q` | local | `2 passed in 0.89s` |
| `.\.venv\Scripts\python.exe -m pytest tests/architecture -q` | local | `4 passed in 1.81s` |
| `.\.venv\Scripts\lint-imports.exe` | local | exit 0, `Contracts: 5 kept, 0 broken.` |
| `src\mellow\domain\_violation_probe.py` containing `import mellow.interfaces`, then `.\.venv\Scripts\lint-imports.exe` | local | exit 1. `Rule 1: interfaces > application > domain > ports > shared BROKEN`, `Contracts: 4 kept, 1 broken.`, `mellow.domain._violation_probe -> mellow.interfaces (l.1)` |
| Delete the probe, `Test-Path src\mellow\domain\_violation_probe.py`, re-run `lint-imports.exe` | local | `False`; exit 0, `Contracts: 5 kept, 0 broken.`. `git status --short --untracked-files=all` shows no line containing `probe` |
| `.\.venv\Scripts\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | exit 0, `20 passed in 0.26s` |
| `git check-ignore -v .env` | local | exit 0, `.gitignore:2:.env	.env` |
| `git status --short --untracked-files=all` | local | 0 lines mention `.env` |
| `scripts/guard.py`, fake key built at run time (`'gsk_' + 'a'*30`) in content | local | exit 2, `Blocked by scripts/guard.py: content written to src/mellow/x.py matches a Groq API key pattern (gsk_aaa...). Secrets belong only in the untracked .env.` |
| `scripts/guard.py`, write to path `.env` | local | exit 2, `.env holds local secrets and is gitignored. Document variables in .env.example with empty values instead.` |
| `scripts/guard.py`, `.gitignore` content with a `.kiro` line | local | exit 2, `.gitignore must not ignore .kiro. The specs, steering and hooks are part of the project record.` |
| `scripts/guard.py`, write to `Mellow/src/a.py` | local | exit 2, `Mellow/src/a.py is inside a read-only reference project.` |
| `scripts/guard.py`, write to `src/mellow/shared/x.py` | local | exit 0 |
| `scripts/guard.py`, write to `.env.example` | local | exit 0 |
| `scripts/guard.py`, empty stdin | local | exit 0 |
| JSON validation of the three files in `.kiro/hooks/` | local | all parse; `version` is `v1`; all three `enabled= True` |
| `.venv\Scripts\python.exe -m pytest tests/unit tests/property -x -q` (the `tests-on-save` command, run from the repo root) | local | exit 0, `102 passed in 3.57s` |
| `.venv\Scripts\python.exe -m mellow.verify` (the `verify-before-stop` command, run from the repo root) | local | exit 0, summary: architecture PASS, tests PASS, evaluation NOT AVAILABLE |
| Settings snippets from the user test guide (T6, T7) | local | T6 printed `groq_api_key=Secret(***)`, `Secret(***)`, `fake value visible in output: False`. T7 printed `Err` and `MELLOW_TIMEZONE is required: set an IANA timezone name such as Asia/Kolkata` |
| Settings snippet of guide T8 against a **fake** `.env` in a temp directory (deleted afterwards) | local | fake file with no timezone: `loaded: False` and the timezone message. With timezone and the old `LMSTUDIO_BASE_URL` name: `loaded: True`, `local_base_url_present: False`. With `LOCAL_BASE_URL`: `loaded: True`, `local_base_url_present: True`, `timezone: Asia/Kolkata`, `bind: 127.0.0.1 8765` |

The hook commands were run by hand. The hooks themselves (the editor triggering them) were not exercised; see the deferred list.

## Evaluation run
Not run. The Evaluation Harness is m01 tasks 7.1–7.6. Until then the evaluation stage of `mellow-verify` reports NOT AVAILABLE, and fails under `--strict`. No scenario was scored and no report card exists.

## Measurements
| Metric | Value | Runs | Notes |
| --- | --- | --- | --- |
| Full offline suite wall time (as printed by pytest) | 4.38 s, 4.40 s, 4.42 s | 3 | `local`, Python 3.14.7, one machine. A sample, not a benchmark. Not a performance claim |

No other measurement was taken.

## Property test failures
None seen. The 2 property tests passed in every run of this session (`tests/property`: `2 passed in 0.89s`). The Hypothesis profile is 100 examples with the seed blob printed on failure. No seed or counterexample was produced. The CP0 property tests cover error safety and settings repr safety only; the design's property list (m01 tasks 8.1–8.13) is later work.

## Skipped or deferred checks
| Not verified | Why / where it lands |
| --- | --- |
| `.github/workflows/verify.yml` on GitHub | Never run on GitHub. Nothing is pushed, by Decision 0003 |
| Python 3.12 and 3.13 | Not run locally. Only 3.14.7 was exercised. The workflow matrix lists 3.12 and 3.13 |
| A non-editable install from a clean checkout | Not run. That is what the workflow does, and it has not run |
| Editor-triggered hook behaviour (`tests-on-save`, `verify-before-stop`) | Only the commands were run by hand. Guide T9 asks the Owner, optionally |
| The Owner's real `.env` against the settings loader | Deliberately not read or run by the agent. Guide T8 is run by the Owner |
| Evaluation harness, baselines, scenarios | m01 tasks 7.1–7.6 |
| Any model call, memory, trace or tool | Later checkpoints |
| `mellow` and `mellow-trace` console commands | Their modules do not exist yet (CP4–CP5) |

## Known limitations
- No model call, memory, trace, tool, chat or evaluation scoring exists.
- The `verify` module lives at `src/mellow/verify.py`, not `tools/verify.py` as the task text says. `tools/` holds only a `.gitkeep`.
- Test configuration is in `pyproject.toml` (`[tool.pytest.ini_options]`), not a `pytest.ini` file as task 1.5 says. No `pytest.ini` exists.
- The three `.kiro/hooks` files are not all on the same interpreter. `tests-on-save` and `verify-before-stop` now call `.venv\Scripts\python.exe` by relative path. `guard-secrets-and-kiro` still calls plain `python scripts/guard.py`, which on this machine resolves to the old Mellow project's interpreter. That is harmless today because `guard.py` uses only the standard library.
- Hook commands use a relative path, so they work only when the editor runs them from the repo root.
- CP0 is uncommitted. The working tree is the only copy until the Owner accepts and the commit is made.
- The guard is a pre-write control with eight key patterns. An unrecognised credential format would pass it; the tracked-file secret scan and the fail-closed gate are the backstops.

## Verdict
**Demonstrates (`local`):** the offline gate `mellow-verify` runs end to end and returns 0 normally and 1 under `--strict` while the evaluation stage is missing; 106 tests pass; the five layer rules hold and the rule that forbids `domain` importing `interfaces` fails the check when deliberately violated and recovers when the violation is removed; the tracked-file secret scan passes; the pre-write guard blocks the four forbidden write kinds and allows the three legitimate ones; `.env` is ignored by git and absent from `git status`; the settings loader requires a timezone, hides secrets in `repr`, and loads a fake `.env`; the two hook commands run from the repo root with the project's interpreter.
**Does not demonstrate:** any Mellow capability. No provider was called, no trace emitted, no memory stored, no evaluation scored. It does not show that CI works on GitHub, that Python 3.12 or 3.13 work, that editor hooks fire, or that the Owner's real `.env` loads. It is not an acceptance claim: the Owner's test (`docs/user-testing/m01-cp0-foundation.md`) has not been run, and nothing is committed.
