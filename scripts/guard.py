"""Pre-write guard for the Mellow repository.

Reads a Kiro PreToolUse hook payload on stdin and blocks writes that would
leak a secret or disable the project's own controls.

Exit codes follow the PreToolUse contract:
  0  allow
  2  block, with the reason on stderr

Blocked:
  - writing any .env file other than .env.example
  - writing content matching a known API-key or private-key pattern
  - editing .gitignore in a way that would ignore .kiro
  - writing into the read-only reference projects
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import PurePosixPath

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Groq API key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}")),
    ("OpenRouter API key", re.compile(r"\bsk-or-v1-[A-Za-z0-9]{20,}")),
    ("OpenAI-style API key", re.compile(r"\bsk-[A-Za-z0-9]{32,}")),
    ("NVIDIA API key", re.compile(r"\bnvapi-[A-Za-z0-9_\-]{20,}")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    ("Private key block", re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{20,}")),
]

REFERENCE_DIRS = ("Mellow/", "Mellow-Gyrlick/", "hauntproof/")


def deny(reason: str) -> None:
    print(f"Blocked by scripts/guard.py: {reason}", file=sys.stderr)
    raise SystemExit(2)


def normalise(path: str) -> str:
    return str(PurePosixPath(path.replace("\\", "/")))


def check_path(path: str) -> None:
    norm = normalise(path)
    name = PurePosixPath(norm).name

    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        deny(
            f"{norm} holds local secrets and is gitignored. "
            "Document variables in .env.example with empty values instead."
        )

    for reference in REFERENCE_DIRS:
        if reference in norm or norm.startswith(reference.rstrip("/")):
            deny(f"{norm} is inside a read-only reference project.")


def check_content(path: str, content: str) -> None:
    norm = normalise(path)

    for label, pattern in SECRET_PATTERNS:
        match = pattern.search(content)
        if match:
            deny(
                f"content written to {norm} matches a {label} pattern "
                f"({match.group(0)[:7]}...). Secrets belong only in the untracked .env."
            )

    if PurePosixPath(norm).name == ".gitignore":
        for line in content.splitlines():
            entry = line.strip().lstrip("/").rstrip("/")
            if entry.startswith("#") or not entry:
                continue
            if entry in {".kiro", ".kiro/*", ".kiro/**"}:
                deny(
                    ".gitignore must not ignore .kiro. The specs, steering and hooks "
                    "are part of the project record."
                )


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        # A payload we cannot parse is not a reason to block the Owner's work.
        return 0

    tool_input = payload.get("tool_input") or payload.get("toolInput") or {}
    if not isinstance(tool_input, dict):
        return 0

    path = (
        tool_input.get("path")
        or tool_input.get("file_path")
        or tool_input.get("targetFile")
        or ""
    )
    if path:
        check_path(str(path))

    for field in ("text", "content", "newStr", "new_str"):
        value = tool_input.get(field)
        if isinstance(value, str) and value:
            check_content(str(path or "<unknown>"), value)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
