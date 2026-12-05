"""Offline verification gate: architecture, tests, then evaluation, in order.

Run as ``python -m mellow.verify`` or ``mellow-verify``. Stages run in order and
the run stops at the first failed stage; later stages are reported as NOT RUN.
A stage that cannot run yet reports NOT AVAILABLE, which is never a pass.
``--strict`` turns every NOT AVAILABLE stage into a failure.

This module imports only the standard library so it can verify the layers
without depending on them.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum


class Status(Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    NOT_AVAILABLE = "NOT AVAILABLE"
    NOT_RUN = "NOT RUN"


@dataclass(frozen=True)
class Outcome:
    """What a stage runner reports back: a status, captured output and a note."""

    status: Status
    output: str = ""
    detail: str = ""


Runner = Callable[[Sequence[str]], Outcome]


@dataclass(frozen=True)
class Stage:
    name: str
    command: tuple[str, ...]
    runner: Runner


@dataclass(frozen=True)
class StageResult:
    name: str
    status: Status
    detail: str = ""


EVAL_UNAVAILABLE_REASON = "evaluation harness not built yet (m01 task 7.6)"


def run_command(command: Sequence[str]) -> Outcome:
    """Run a command, capturing stdout and stderr. Exit code 0 is PASS."""
    try:
        completed = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        return Outcome(Status.FAIL, detail=f"could not start command: {error}")
    output = completed.stdout + completed.stderr
    if completed.returncode == 0:
        return Outcome(Status.PASS, output)
    return Outcome(Status.FAIL, output, f"exit code {completed.returncode}")


def evaluation_unavailable(command: Sequence[str]) -> Outcome:
    """Placeholder runner until the evaluation harness exists (task 7.6)."""
    return Outcome(Status.NOT_AVAILABLE, detail=EVAL_UNAVAILABLE_REASON)


def default_stages() -> list[Stage]:
    python = sys.executable
    return [
        Stage(
            "architecture",
            (python, "-c", "from importlinter.cli import lint_imports_command; lint_imports_command()"),
            run_command,
        ),
        Stage("tests", (python, "-m", "pytest", "-q"), run_command),
        Stage("evaluation", (), evaluation_unavailable),
    ]


def run_stages(stages: Sequence[Stage], strict: bool = False) -> int:
    """Run stages in order, print a summary, and return the process exit code."""
    results: list[StageResult] = []
    failed = False
    for stage in stages:
        if failed:
            results.append(StageResult(stage.name, Status.NOT_RUN, "an earlier stage failed"))
            continue
        print(f"== {stage.name} ==", flush=True)
        outcome = stage.runner(stage.command)
        if outcome.output:
            print(outcome.output.rstrip(), flush=True)
        status = outcome.status
        detail = outcome.detail
        if status is Status.NOT_AVAILABLE and strict:
            status = Status.FAIL
            detail = f"{detail} (--strict: unavailable stage counts as failure)".strip()
        if detail:
            print(f"{stage.name}: {status.value}: {detail}", flush=True)
        if status is Status.FAIL:
            failed = True
        results.append(StageResult(stage.name, status, detail))

    print("\n== summary ==")
    for result in results:
        suffix = f" ({result.detail})" if result.detail else ""
        print(f"{result.name}: {result.status.value}{suffix}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mellow-verify",
        description="Run architecture checks, the offline tests and the offline evaluation, in order.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="treat a NOT AVAILABLE stage as a failure",
    )
    args = parser.parse_args(argv)
    return run_stages(default_stages(), strict=args.strict)


if __name__ == "__main__":
    sys.exit(main())

