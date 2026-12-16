"""Process settings: ``.env`` file plus environment, validated once at startup.

Precedence: values from the ``.env`` file first, overridden by the environment
mapping. Expected failures are returned as ``Err(ConfigurationError)``; error
messages name the variable and never include a value that could be a secret.

Nothing here does I/O at import time. ``os.environ`` is read only inside
``load_settings_from_process``.
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mellow.shared.errors import ConfigurationError
from mellow.shared.types import Err, Ok, Result

PROVIDERS: frozenset[str] = frozenset({"groq", "openrouter", "nvidia", "local"})
DEFAULT_BIND_HOST = "127.0.0.1"
DEFAULT_BIND_PORT = 8765

_MASK = "Secret(***)"
_KNOWN_KEYS = (
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "NVIDIA_API_KEY",
    "LOCAL_BASE_URL",
    "MELLOW_CHAT_MODELS",
    "MELLOW_EVALUATION_MODELS",
    "MELLOW_TIMEZONE",
    "MELLOW_BIND_HOST",
    "MELLOW_BIND_PORT",
)


class Secret:
    """Holds a secret string. Rendering never shows any part of it."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        """Return the secret. Call only at the point of use."""
        return self._value

    def __repr__(self) -> str:
        return _MASK

    def __str__(self) -> str:
        return _MASK

    def __format__(self, format_spec: str) -> str:
        return _MASK

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and self._value == other._value

    def __hash__(self) -> int:
        return hash(self._value)

    def __reduce__(self) -> tuple[object, ...]:
        raise TypeError("Secret cannot be pickled")


@dataclass(frozen=True)
class ModelRef:
    """One ``provider:model`` entry of a provider chain."""

    provider: str
    model: str


@dataclass(frozen=True)
class Settings:
    """Validated process settings."""

    owner_timezone: ZoneInfo
    bind_host: str = DEFAULT_BIND_HOST
    bind_port: int = DEFAULT_BIND_PORT
    groq_api_key: Secret | None = None
    openrouter_api_key: Secret | None = None
    nvidia_api_key: Secret | None = None
    local_base_url: str | None = None
    chat_models: tuple[ModelRef, ...] = ()
    evaluation_models: tuple[ModelRef, ...] = ()

    def process_environment(self) -> dict[str, str]:
        """Return validated settings for a Core subprocess environment.

        The launcher loads the optional ``.env`` file in the parent process.
        Uvicorn starts the Core in a child process with no env-file path, so
        values that came only from that file must cross the process boundary.
        """
        values = {
            "MELLOW_TIMEZONE": self.owner_timezone.key,
            "MELLOW_BIND_HOST": self.bind_host,
            "MELLOW_BIND_PORT": str(self.bind_port),
            "MELLOW_CHAT_MODELS": ",".join(f"{ref.provider}:{ref.model}" for ref in self.chat_models),
            "MELLOW_EVALUATION_MODELS": ",".join(f"{ref.provider}:{ref.model}" for ref in self.evaluation_models),
        }
        if self.local_base_url is not None:
            values["LOCAL_BASE_URL"] = self.local_base_url
        for name, secret in (
            ("GROQ_API_KEY", self.groq_api_key),
            ("OPENROUTER_API_KEY", self.openrouter_api_key),
            ("NVIDIA_API_KEY", self.nvidia_api_key),
        ):
            if secret is not None:
                values[name] = secret.reveal()
        return values



def _fail(message: str) -> Err[ConfigurationError]:
    return Err(ConfigurationError(message))


def parse_env_text(text: str) -> Result[dict[str, str], ConfigurationError]:
    """Parse ``KEY=VALUE`` lines. ``#`` comments and blank lines are skipped.

    One pair of surrounding single or double quotes is removed. No expansion.
    """
    values: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key:
            return _fail(f".env line {number} is not KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return Ok(values)


def _read_env_file(env_file: Path | None) -> Result[dict[str, str], ConfigurationError]:
    if env_file is None or not env_file.is_file():
        return Ok({})
    try:
        text = env_file.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return _fail("the .env file could not be read as UTF-8 text")
    return parse_env_text(text)


def _parse_chain(name: str, raw: str) -> Result[tuple[ModelRef, ...], ConfigurationError]:
    if not raw.strip():
        return Ok(())
    chain: list[ModelRef] = []
    for position, entry in enumerate(raw.split(","), start=1):
        provider, sep, model = entry.strip().partition(":")
        provider = provider.strip().lower()
        model = model.strip()
        where = f"{name} entry {position}"
        if not sep:
            return _fail(f"{where} must be provider:model")
        if not provider:
            return _fail(f"{where} has an empty provider")
        if not model:
            return _fail(f"{where} has an empty model")
        if provider not in PROVIDERS:
            return _fail(f"{where} has an unknown provider; use one of {', '.join(sorted(PROVIDERS))}")
        chain.append(ModelRef(provider, model))
    return Ok(tuple(chain))


def _parse_timezone(raw: str) -> Result[ZoneInfo, ConfigurationError]:
    if not raw:
        return _fail("MELLOW_TIMEZONE is required: set an IANA timezone name such as Asia/Kolkata")
    try:
        return Ok(ZoneInfo(raw))
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return _fail("MELLOW_TIMEZONE is not a valid IANA timezone name")


def _parse_host(raw: str) -> Result[str, ConfigurationError]:
    host = raw or DEFAULT_BIND_HOST
    candidate = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    if candidate.lower() == "localhost":
        return Ok(candidate.lower())
    try:
        loopback = ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        return _fail("MELLOW_BIND_HOST must be a loopback address (loopback only): 127.0.0.1, ::1 or localhost")
    return Ok(candidate)


def _parse_port(raw: str) -> Result[int, ConfigurationError]:
    if not raw:
        return Ok(DEFAULT_BIND_PORT)
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 65535:
        return _fail("MELLOW_BIND_PORT must be an integer from 1 to 65535")
    return Ok(int(raw))


def _parse_base_url(raw: str) -> Result[str | None, ConfigurationError]:
    if not raw:
        return Ok(None)
    try:
        parts = urlsplit(raw)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
        _ = parts.port
    except ValueError:
        valid = False
    if not valid:
        return _fail("LOCAL_BASE_URL must be an http or https URL with a host")
    return Ok(raw)


def _secret(raw: str) -> Secret | None:
    return Secret(raw) if raw else None


def load_settings(
    env_file: Path | None, environ: Mapping[str, str]
) -> Result[Settings, ConfigurationError]:
    """Build ``Settings`` from an optional ``.env`` file and an environment mapping.

    A key present in ``environ`` overrides the file, even when its value is empty.
    A missing ``env_file`` is not an error.
    """
    file_values = _read_env_file(env_file)
    if isinstance(file_values, Err):
        return file_values
    merged = {key: file_values.value[key] for key in _KNOWN_KEYS if key in file_values.value}
    merged.update({key: environ[key] for key in _KNOWN_KEYS if key in environ})

    def get(key: str) -> str:
        return merged.get(key, "").strip()

    timezone = _parse_timezone(get("MELLOW_TIMEZONE"))
    if isinstance(timezone, Err):
        return timezone
    host = _parse_host(get("MELLOW_BIND_HOST"))
    if isinstance(host, Err):
        return host
    port = _parse_port(get("MELLOW_BIND_PORT"))
    if isinstance(port, Err):
        return port
    base_url = _parse_base_url(get("LOCAL_BASE_URL"))
    if isinstance(base_url, Err):
        return base_url
    chat = _parse_chain("MELLOW_CHAT_MODELS", get("MELLOW_CHAT_MODELS"))
    if isinstance(chat, Err):
        return chat
    evaluation = _parse_chain("MELLOW_EVALUATION_MODELS", get("MELLOW_EVALUATION_MODELS"))
    if isinstance(evaluation, Err):
        return evaluation

    return Ok(
        Settings(
            owner_timezone=timezone.value,
            bind_host=host.value,
            bind_port=port.value,
            groq_api_key=_secret(get("GROQ_API_KEY")),
            openrouter_api_key=_secret(get("OPENROUTER_API_KEY")),
            nvidia_api_key=_secret(get("NVIDIA_API_KEY")),
            local_base_url=base_url.value,
            chat_models=chat.value,
            evaluation_models=evaluation.value,
        )
    )


def load_settings_from_process(env_file: Path | None) -> Result[Settings, ConfigurationError]:
    """Load settings using the real process environment (the only ``os.environ`` access)."""
    return load_settings(env_file, os.environ)
