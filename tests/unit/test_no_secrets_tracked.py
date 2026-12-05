"""Scan files git tracks (plus untracked, non-ignored files) for key patterns.

Failure messages name the file, the pattern and the line number. They never
include the matched text.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MAX_BYTES = 1_000_000

PATTERNS: dict[str, re.Pattern[str]] = {
    "Groq API key": re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    "OpenRouter API key": re.compile(r"sk-or-v1-[A-Za-z0-9]{20,}"),
    "OpenAI-style API key": re.compile(r"sk-[A-Za-z0-9]{32,}"),
    "NVIDIA API key": re.compile(r"nvapi-[A-Za-z0-9_\-]{20,}"),
    "AWS access key id": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    "Hugging Face token": re.compile(r"hf_[A-Za-z0-9]{20,}"),
    "Private key block": re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----"),
}

# These files define the patterns as source text; they hold no secrets.
ALLOWLIST = {"scripts/guard.py", "tests/unit/test_no_secrets_tracked.py"}


def scan_text(text: str) -> list[tuple[str, int]]:
    """Return (pattern name, 1-based line number) for each match. Never the match."""
    hits: list[tuple[str, int]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for name, pattern in PATTERNS.items():
            if pattern.search(line):
                hits.append((name, number))
    return hits


def describe(path: str, hits: list[tuple[str, int]]) -> list[str]:
    return [f"{path}:{number}: {name}" for name, number in hits]


def candidate_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return sorted({p for p in out.split("\0") if p})


def scan_file(path: Path) -> list[tuple[str, int]]:
    if path.name == ".env" or not path.is_file():
        return []
    if path.stat().st_size > MAX_BYTES:
        return []
    data = path.read_bytes()
    if b"\0" in data:
        return []
    return scan_text(data.decode("utf-8", errors="replace"))


def test_no_secret_shaped_strings_in_repository_files() -> None:
    files = candidate_files()
    assert files, "git reported no files to scan"
    findings: list[str] = []
    for rel in files:
        if rel in ALLOWLIST:
            continue
        findings.extend(describe(rel, scan_file(ROOT / rel)))
    assert not findings, "Secret-shaped strings found:\n" + "\n".join(findings)


def test_env_file_is_never_scanned() -> None:
    assert ".env" not in [Path(p).name for p in candidate_files()]
    assert scan_file(ROOT / ".env") == []


SAMPLES = {
    "Groq API key": lambda: "gsk_" + "a1B2" * 6,
    "OpenRouter API key": lambda: "sk-or-v1-" + "a1B2" * 6,
    "OpenAI-style API key": lambda: "sk-" + "a1B2" * 9,
    "NVIDIA API key": lambda: "nvapi-" + "a1_B-" * 5,
    "AWS access key id": lambda: "AKIA" + "ABCD1234" * 2,
    "GitHub token": lambda: "ghp_" + "a1B2" * 6,
    "Hugging Face token": lambda: "hf_" + "a1B2" * 6,
    "Private key block": lambda: "-----BEGIN " + "RSA PRIVATE KEY-----",
}


def test_every_pattern_has_a_sample() -> None:
    assert set(SAMPLES) == set(PATTERNS)


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_each_pattern_is_detected_with_line_number(name: str) -> None:
    sample = SAMPLES[name]()
    text = f"harmless\nvalue = {sample}\n"
    assert (name, 2) in scan_text(text)


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_failure_message_does_not_leak_matched_text(name: str) -> None:
    sample = SAMPLES[name]()
    message = "\n".join(describe("some/file.txt", scan_text(f"x = {sample}")))
    assert "some/file.txt:1: " + name in message
    assert sample not in message
    assert sample[6:] not in message


def test_clean_text_has_no_hits() -> None:
    assert scan_text("sk-short\ngsk_tiny\nplain text") == []
