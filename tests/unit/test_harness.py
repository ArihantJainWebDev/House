"""Checks for the test harness itself: profile, fixtures and the ``live`` marker."""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import UTC, timedelta
from pathlib import Path

from hypothesis import settings

from mellow.shared.clock import Clock

ROOT = Path(__file__).resolve().parents[2]


def test_hypothesis_profile_runs_at_least_100_examples_and_prints_blob() -> None:
    assert settings().max_examples >= 100
    assert settings().print_blob is True
    assert settings().derandomize is False


def test_ci_profile_is_registered() -> None:
    assert settings.get_profile("ci").max_examples >= 100


def test_store_path_is_fresh_sqlite_file_path(store_path: Path, tmp_path: Path) -> None:
    assert store_path.parent == tmp_path
    assert store_path.suffix == ".sqlite3"
    assert not store_path.exists()


def test_fixed_clock_is_utc_and_stable(fixed_clock: Clock) -> None:
    first = fixed_clock.now_utc()
    assert first.tzinfo is not None
    assert first.utcoffset() == timedelta(0)
    assert first.tzinfo == UTC
    assert fixed_clock.now_utc() == first


def test_live_marker_is_registered_and_deselected_by_default(tmp_path: Path) -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    section = re.search(r"\[tool\.pytest\.ini_options\].*?(?=^\[|\Z)", text, re.S | re.M)
    assert section is not None
    (tmp_path / "pyproject.toml").write_text(section.group(0), encoding="utf-8")
    (tmp_path / "test_sample.py").write_text(
        "import pytest\n"
        "def test_offline():\n    pass\n"
        "@pytest.mark.live\n"
        "def test_live():\n    raise AssertionError('live test must not run by default')\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--strict-markers", "-v"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed, 1 deselected" in result.stdout
    assert "test_sample.py::test_live" not in result.stdout

