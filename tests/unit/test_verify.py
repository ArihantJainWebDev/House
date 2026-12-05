"""Tests for the verification gate, using scripted fake runners only."""
from __future__ import annotations

import sys
from collections.abc import Sequence

import pytest

from mellow import verify
from mellow.verify import Outcome, Stage, Status, run_stages


def _fixed(status: Status, detail: str = ""):
    calls: list[Sequence[str]] = []

    def runner(command: Sequence[str]) -> Outcome:
        calls.append(command)
        return Outcome(status, f"output of {command[0]}", detail)

    return runner, calls


def _stages(arch: Status, tests: Status, evaluation: Status):
    runners = {
        "architecture": _fixed(arch),
        "tests": _fixed(tests),
        "evaluation": _fixed(evaluation, verify.EVAL_UNAVAILABLE_REASON),
    }
    stages = [Stage(name, (name,), runner) for name, (runner, _) in runners.items()]
    return stages, {name: calls for name, (_, calls) in runners.items()}


def _summary_lines(out: str) -> list[str]:
    return out.split("== summary ==")[1].strip().splitlines()


def test_all_pass_and_evaluation_unavailable_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    stages, _ = _stages(Status.PASS, Status.PASS, Status.NOT_AVAILABLE)
    assert run_stages(stages) == 0
    lines = _summary_lines(capsys.readouterr().out)
    assert lines[0] == "architecture: PASS"
    assert lines[1] == "tests: PASS"
    assert lines[2].startswith("evaluation: NOT AVAILABLE")
    assert "evaluation harness not built yet (m01 task 7.6)" in lines[2]
    assert "PASS" not in lines[2]


def test_strict_turns_not_available_into_failure(capsys: pytest.CaptureFixture[str]) -> None:
    stages, _ = _stages(Status.PASS, Status.PASS, Status.NOT_AVAILABLE)
    assert run_stages(stages, strict=True) != 0
    assert _summary_lines(capsys.readouterr().out)[2].startswith("evaluation: FAIL")


def test_architecture_failure_stops_everything(capsys: pytest.CaptureFixture[str]) -> None:
    stages, calls = _stages(Status.FAIL, Status.PASS, Status.NOT_AVAILABLE)
    assert run_stages(stages) != 0
    lines = _summary_lines(capsys.readouterr().out)
    assert lines[0].startswith("architecture: FAIL")
    assert lines[1].startswith("tests: NOT RUN")
    assert lines[2].startswith("evaluation: NOT RUN")
    assert calls["tests"] == [] and calls["evaluation"] == []


def test_tests_failure_stops_before_evaluation(capsys: pytest.CaptureFixture[str]) -> None:
    stages, calls = _stages(Status.PASS, Status.FAIL, Status.PASS)
    assert run_stages(stages) != 0
    lines = _summary_lines(capsys.readouterr().out)
    assert lines[0] == "architecture: PASS"
    assert lines[1].startswith("tests: FAIL")
    assert lines[2].startswith("evaluation: NOT RUN")
    assert calls["evaluation"] == []


def test_summary_lists_each_stage_once_with_a_status(capsys: pytest.CaptureFixture[str]) -> None:
    stages, _ = _stages(Status.PASS, Status.PASS, Status.NOT_AVAILABLE)
    run_stages(stages)
    lines = _summary_lines(capsys.readouterr().out)
    assert [line.split(":")[0] for line in lines] == ["architecture", "tests", "evaluation"]
    valid = {s.value for s in Status}
    assert all(line.split(": ", 1)[1].split(" (")[0] in valid for line in lines)


def test_failing_stage_output_is_printed(capsys: pytest.CaptureFixture[str]) -> None:
    stages, _ = _stages(Status.FAIL, Status.PASS, Status.PASS)
    run_stages(stages)
    assert "output of architecture" in capsys.readouterr().out


def test_default_stages_order_and_interpreter() -> None:
    stages = verify.default_stages()
    assert [s.name for s in stages] == ["architecture", "tests", "evaluation"]
    arch, tests, evaluation = stages
    assert arch.command[0] == sys.executable
    assert "importlinter" in " ".join(arch.command)
    assert tests.command[0] == sys.executable
    assert tests.command[1:3] == ("-m", "pytest")
    assert evaluation.runner(evaluation.command).status is Status.NOT_AVAILABLE


def test_main_passes_strict_flag(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    stages, _ = _stages(Status.PASS, Status.PASS, Status.NOT_AVAILABLE)
    monkeypatch.setattr(verify, "default_stages", lambda: stages)
    assert verify.main([]) == 0
    assert verify.main(["--strict"]) != 0
