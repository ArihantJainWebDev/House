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
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mellow.shared.errors import ConfigurationError
from mellow.shared.types import Err, Ok, Result

PROVIDERS: frozenset[str] = frozenset({"groq", "openrouter", "nvidia", "local"})
DEFAULT_BIND_HOST = "127.0.0.1"
DEFAULT_BIND_PORT = 8765
DEFAULT_STORE_PATH = Path.home() / "AppData" / "Local" / "Mellow" / "store.sqlite3"
DEFAULT_KEY_REFERENCE = "dpapi:mellow-memory"
DEFAULT_BACKUP_SCHEDULE = "daily"
DEFAULT_EXTRACTION_RETRY_LIMIT = 3
DEFAULT_EXTRACTION_LEASE_SECONDS = 300
DEFAULT_RETRIEVAL_BUDGET = 4096
DEFAULT_BENCHMARK_SIZES = (1_000, 100_000, 1_000_000)
DEFAULT_SENSITIVITY_CATEGORIES = ("credentials", "authentication", "private_identifiers")
DEFAULT_QUOTA_THRESHOLDS = {"groq": 0.8, "openrouter": 0.8, "nvidia": 0.8}
DEFAULT_M03_ANNOUNCEMENTS = True
DEFAULT_M03_SELF_CONTEXT_BUDGET = 512
DEFAULT_M03_WEAKNESS_DISCLOSURE = True
DEFAULT_M03_FEEDBACK_PAYLOAD_LIMIT = 500
DEFAULT_M03_DERIVATION_RULES = ("preference_value", "retrieval_rank_weight", "tool_selection_rule")
DEFAULT_M03_GATE_POLICY = "reject_on_any_group_below_baseline"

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
    "MELLOW_STORE_PATH",
    "MELLOW_MEMORY_KEY_REFERENCE",
    "MELLOW_BACKUP_SCHEDULE",
    "MELLOW_BACKUP_DESTINATIONS",
    "MELLOW_EXTRACTION_RETRY_LIMIT",
    "MELLOW_EXTRACTION_MAX_RETRIES",
    "MELLOW_EXTRACTION_LEASE_SECONDS",
    "MELLOW_EXTRACTION_LEASE_DURATION_SECONDS",
    "MELLOW_RETRIEVAL_BUDGET",
    "MELLOW_RETRIEVAL_TOKEN_BUDGET",
    "MELLOW_BENCHMARK_SIZES",
    "MELLOW_SENSITIVITY_CATEGORIES",
    "MELLOW_PROVIDER_QUOTA_THRESHOLDS",
    "MELLOW_LOCAL_MODEL_FALLBACK",
    "MELLOW_ANNOUNCEMENTS",
    "MELLOW_SELF_CONTEXT_BUDGET",
    "MELLOW_WEAKNESS_DISCLOSURE",
    "MELLOW_FEEDBACK_PAYLOAD_LIMIT",
    "MELLOW_DERIVATION_RULES",
    "MELLOW_LEARNED_CHANGE_GATE_POLICY",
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
    local_base_url: str | None = field(default=None, repr=False)
    chat_models: tuple[ModelRef, ...] = ()
    evaluation_models: tuple[ModelRef, ...] = ()
    store_path: Path = DEFAULT_STORE_PATH
    key_reference: str = field(default=DEFAULT_KEY_REFERENCE, repr=False)
    backup_schedule: str = DEFAULT_BACKUP_SCHEDULE
    backup_destinations: tuple[Path, ...] = ()
    extraction_retry_limit: int = DEFAULT_EXTRACTION_RETRY_LIMIT
    extraction_lease_duration_seconds: int = DEFAULT_EXTRACTION_LEASE_SECONDS
    retrieval_budget: int = DEFAULT_RETRIEVAL_BUDGET
    benchmark_sizes: tuple[int, ...] = DEFAULT_BENCHMARK_SIZES
    sensitivity_categories: tuple[str, ...] = DEFAULT_SENSITIVITY_CATEGORIES
    provider_quota_thresholds: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_QUOTA_THRESHOLDS))
    local_model_fallback: ModelRef | None = None
    self_awareness_announcements: bool = DEFAULT_M03_ANNOUNCEMENTS
    self_context_budget: int = DEFAULT_M03_SELF_CONTEXT_BUDGET
    weakness_disclosure: bool = DEFAULT_M03_WEAKNESS_DISCLOSURE
    feedback_payload_limit: int = DEFAULT_M03_FEEDBACK_PAYLOAD_LIMIT
    derivation_rules: tuple[str, ...] = DEFAULT_M03_DERIVATION_RULES
    learned_change_gate_policy: str = DEFAULT_M03_GATE_POLICY

    # Compatibility names make the settings vocabulary explicit at call sites
    # without duplicating state in the dataclass.
    @property
    def memory_store_path(self) -> Path:
        return self.store_path

    @property
    def extraction_max_retries(self) -> int:
        return self.extraction_retry_limit

    @property
    def extraction_lease_seconds(self) -> int:
        return self.extraction_lease_duration_seconds

    @property
    def retrieval_token_budget(self) -> int:
        return self.retrieval_budget

    @property
    def quota_thresholds(self) -> dict[str, float]:
        return dict(self.provider_quota_thresholds)

    def diagnostics(self) -> dict[str, object]:
        """Return startup diagnostics with secret-bearing values redacted."""
        return {
            "owner_timezone": self.owner_timezone.key,
            "bind_host": self.bind_host,
            "bind_port": self.bind_port,
            "store_path": str(self.store_path),
            "key_reference": "<redacted>",
            "backup_schedule": self.backup_schedule,
            "backup_destinations": tuple(str(path) for path in self.backup_destinations),
            "extraction_retry_limit": self.extraction_retry_limit,
            "extraction_lease_duration_seconds": self.extraction_lease_duration_seconds,
            "retrieval_budget": self.retrieval_budget,
            "benchmark_sizes": self.benchmark_sizes,
            "sensitivity_categories": self.sensitivity_categories,
            "provider_quota_thresholds": dict(self.provider_quota_thresholds),
            "local_model_fallback": self.local_model_fallback,
            "providers": tuple(ref.provider for ref in self.chat_models),
            "api_keys": "<redacted>",
        }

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
        m02_changed = (
            self.store_path != DEFAULT_STORE_PATH
            or self.key_reference != DEFAULT_KEY_REFERENCE
            or self.backup_schedule != DEFAULT_BACKUP_SCHEDULE
            or self.backup_destinations
            or self.extraction_retry_limit != DEFAULT_EXTRACTION_RETRY_LIMIT
            or self.extraction_lease_duration_seconds != DEFAULT_EXTRACTION_LEASE_SECONDS
            or self.retrieval_budget != DEFAULT_RETRIEVAL_BUDGET
            or self.benchmark_sizes != DEFAULT_BENCHMARK_SIZES
            or self.sensitivity_categories != DEFAULT_SENSITIVITY_CATEGORIES
            or self.provider_quota_thresholds != DEFAULT_QUOTA_THRESHOLDS
            or self.local_model_fallback is not None
        )
        if m02_changed:
            values.update(
                {
                    "MELLOW_STORE_PATH": str(self.store_path),
                    "MELLOW_MEMORY_KEY_REFERENCE": self.key_reference,
                    "MELLOW_BACKUP_SCHEDULE": self.backup_schedule,
                    "MELLOW_BACKUP_DESTINATIONS": ",".join(str(path) for path in self.backup_destinations),
                    "MELLOW_EXTRACTION_RETRY_LIMIT": str(self.extraction_retry_limit),
                    "MELLOW_EXTRACTION_LEASE_SECONDS": str(self.extraction_lease_duration_seconds),
                    "MELLOW_RETRIEVAL_BUDGET": str(self.retrieval_budget),
                    "MELLOW_BENCHMARK_SIZES": ",".join(str(size) for size in self.benchmark_sizes),
                    "MELLOW_SENSITIVITY_CATEGORIES": ",".join(self.sensitivity_categories),
                    "MELLOW_PROVIDER_QUOTA_THRESHOLDS": ",".join(
                        f"{provider}={threshold:g}"
                        for provider, threshold in sorted(self.provider_quota_thresholds.items())
                    ),
                }
            )
            if self.local_model_fallback is not None:
                values["MELLOW_LOCAL_MODEL_FALLBACK"] = (
                    f"{self.local_model_fallback.provider}:{self.local_model_fallback.model}"
                )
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


def _parse_safe_path(name: str, raw: str, default: Path) -> Result[Path, ConfigurationError]:
    """Parse an absolute local path without exposing it in an error."""
    value = raw.strip()
    candidate = Path(value).expanduser() if value else default
    if "\x00" in str(candidate) or not candidate.is_absolute():
        return _fail(f"{name} must be an absolute local path")
    if any(part == ".." for part in candidate.parts) or candidate == Path(candidate.anchor):
        return _fail(f"{name} is not a safe local path")
    return Ok(candidate)


def _parse_path_list(name: str, raw: str) -> Result[tuple[Path, ...], ConfigurationError]:
    if not raw.strip():
        return Ok(())
    paths: list[Path] = []
    for item in raw.split(","):
        if not item.strip():
            return _fail(f"{name} contains an empty destination")
        parsed = _parse_safe_path(name, item, Path.cwd())
        if isinstance(parsed, Err):
            return parsed
        paths.append(parsed.value)
    if len(set(paths)) != len(paths):
        return _fail(f"{name} must not contain duplicate destinations")
    return Ok(tuple(paths))


def _parse_nonnegative_int(name: str, raw: str, default: int, *, maximum: int) -> Result[int, ConfigurationError]:
    value = raw or str(default)
    if not value.isascii() or not value.isdigit():
        return _fail(f"{name} must be a non-negative integer")
    parsed = int(value)
    if parsed > maximum:
        return _fail(f"{name} is outside the supported range")
    return Ok(parsed)


def _parse_positive_int(name: str, raw: str, default: int, *, maximum: int) -> Result[int, ConfigurationError]:
    value = raw or str(default)
    if not value.isascii() or not value.isdigit():
        return _fail(f"{name} must be a positive integer")
    parsed = int(value)
    if not 1 <= parsed <= maximum:
        return _fail(f"{name} must be between 1 and {maximum}")
    return Ok(parsed)


def _parse_positive_int_list(name: str, raw: str, default: tuple[int, ...], *, maximum: int) -> Result[tuple[int, ...], ConfigurationError]:
    if not raw.strip():
        return Ok(default)
    values: list[int] = []
    for item in raw.split(","):
        parsed = _parse_positive_int(name, item.strip(), 0, maximum=maximum)
        if isinstance(parsed, Err):
            return parsed
        values.append(parsed.value)
    if len(set(values)) != len(values):
        return _fail(f"{name} must not contain duplicate sizes")
    return Ok(tuple(values))


def _parse_categories(name: str, raw: str) -> Result[tuple[str, ...], ConfigurationError]:
    if not raw.strip():
        return Ok(DEFAULT_SENSITIVITY_CATEGORIES)
    categories = tuple(item.strip().lower() for item in raw.split(","))
    if any(not item or any(char.isspace() for char in item) for item in categories):
        return _fail(f"{name} must contain non-empty category names")
    if len(set(categories)) != len(categories):
        return _fail(f"{name} must not contain duplicate categories")
    return Ok(categories)


def _parse_quota_thresholds(name: str, raw: str) -> Result[dict[str, float], ConfigurationError]:
    if not raw.strip():
        return Ok(dict(DEFAULT_QUOTA_THRESHOLDS))
    thresholds: dict[str, float] = {}
    for position, item in enumerate(raw.split(","), start=1):
        provider, separator, value = item.strip().partition("=")
        if not separator:
            provider, separator, value = item.strip().partition(":")
        provider = provider.strip().lower()
        value = value.strip()
        if not separator or provider not in PROVIDERS - {"local"}:
            return _fail(f"{name} entry {position} is invalid")
        try:
            threshold = float(value[:-1]) / 100 if value.endswith("%") else float(value)
        except ValueError:
            return _fail(f"{name} entry {position} is invalid")
        if not 0 < threshold <= 1:
            return _fail(f"{name} entry {position} must be between 0 and 1")
        if provider in thresholds:
            return _fail(f"{name} must not contain duplicate providers")
        thresholds[provider] = threshold
    return Ok(thresholds)


def _parse_backup_schedule(raw: str) -> Result[str, ConfigurationError]:
    value = raw or DEFAULT_BACKUP_SCHEDULE
    if value == "off":
        value = "disabled"
    if value not in {"disabled", "hourly", "daily", "weekly"}:
        return _fail("MELLOW_BACKUP_SCHEDULE must be disabled, hourly, daily, or weekly")
    return Ok(value)


def _parse_bool(name: str, raw: str, default: bool) -> Result[bool, ConfigurationError]:
    if not raw:
        return Ok(default)
    lowered = raw.strip().casefold()
    if lowered in {"1", "true", "yes", "on"}:
        return Ok(True)
    if lowered in {"0", "false", "no", "off"}:
        return Ok(False)
    return _fail(f"{name} must be a boolean value (true/false)")


def _parse_identifier_list(
    name: str, raw: str, default: tuple[str, ...], *, max_length: int = 64
) -> Result[tuple[str, ...], ConfigurationError]:
    if not raw:
        return Ok(default)
    values = [part.strip() for part in raw.split(",")]
    seen: set[str] = set()
    for value in values:
        if not value or len(value) > max_length or value.casefold() in seen:
            return _fail(f"{name} must be a comma-separated list of unique safe identifiers")
        seen.add(value.casefold())
    return Ok(tuple(values))


def _parse_gate_policy(raw: str) -> Result[str, ConfigurationError]:
    if not raw:
        return Ok(DEFAULT_M03_GATE_POLICY)
    if raw not in {"reject_on_any_group_below_baseline", "warn_only"}:
        return _fail("MELLOW_LEARNED_CHANGE_GATE_POLICY must be a known gate policy")
    return Ok(raw)


def _parse_local_fallback(raw: str) -> Result[ModelRef | None, ConfigurationError]:
    if not raw:
        return Ok(None)
    parsed = _parse_chain("MELLOW_LOCAL_MODEL_FALLBACK", raw)
    if isinstance(parsed, Err):
        return parsed
    if len(parsed.value) != 1 or parsed.value[0].provider != "local":
        return _fail("MELLOW_LOCAL_MODEL_FALLBACK must be one local:model entry")
    return Ok(parsed.value[0])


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

    store_path = _parse_safe_path("MELLOW_STORE_PATH", get("MELLOW_STORE_PATH"), DEFAULT_STORE_PATH)
    if isinstance(store_path, Err):
        return store_path
    key_reference = get("MELLOW_MEMORY_KEY_REFERENCE") or DEFAULT_KEY_REFERENCE
    if not key_reference or any(char.isspace() for char in key_reference) or "\x00" in key_reference:
        return _fail("MELLOW_MEMORY_KEY_REFERENCE must be a non-empty reference without whitespace")
    schedule = _parse_backup_schedule(get("MELLOW_BACKUP_SCHEDULE"))
    if isinstance(schedule, Err):
        return schedule
    destinations = _parse_path_list("MELLOW_BACKUP_DESTINATIONS", get("MELLOW_BACKUP_DESTINATIONS"))
    if isinstance(destinations, Err):
        return destinations
    retry_limit = _parse_nonnegative_int(
        "MELLOW_EXTRACTION_RETRY_LIMIT",
        get("MELLOW_EXTRACTION_RETRY_LIMIT") or get("MELLOW_EXTRACTION_MAX_RETRIES"),
        DEFAULT_EXTRACTION_RETRY_LIMIT,
        maximum=100,
    )
    if isinstance(retry_limit, Err):
        return retry_limit
    lease_seconds = _parse_positive_int(
        "MELLOW_EXTRACTION_LEASE_SECONDS",
        get("MELLOW_EXTRACTION_LEASE_SECONDS") or get("MELLOW_EXTRACTION_LEASE_DURATION_SECONDS"),
        DEFAULT_EXTRACTION_LEASE_SECONDS,
        maximum=86_400,
    )
    if isinstance(lease_seconds, Err):
        return lease_seconds
    retrieval_budget = _parse_positive_int(
        "MELLOW_RETRIEVAL_BUDGET",
        get("MELLOW_RETRIEVAL_BUDGET") or get("MELLOW_RETRIEVAL_TOKEN_BUDGET"),
        DEFAULT_RETRIEVAL_BUDGET,
        maximum=1_000_000,
    )
    if isinstance(retrieval_budget, Err):
        return retrieval_budget
    benchmark_sizes = _parse_positive_int_list(
        "MELLOW_BENCHMARK_SIZES", get("MELLOW_BENCHMARK_SIZES"), DEFAULT_BENCHMARK_SIZES, maximum=10_000_000
    )
    if isinstance(benchmark_sizes, Err):
        return benchmark_sizes
    sensitivity_categories = _parse_categories(
        "MELLOW_SENSITIVITY_CATEGORIES", get("MELLOW_SENSITIVITY_CATEGORIES")
    )
    if isinstance(sensitivity_categories, Err):
        return sensitivity_categories
    quota_thresholds = _parse_quota_thresholds(
        "MELLOW_PROVIDER_QUOTA_THRESHOLDS", get("MELLOW_PROVIDER_QUOTA_THRESHOLDS")
    )
    if isinstance(quota_thresholds, Err):
        return quota_thresholds
    local_fallback = _parse_local_fallback(get("MELLOW_LOCAL_MODEL_FALLBACK"))
    if isinstance(local_fallback, Err):
        return local_fallback
    m03_announcements = _parse_bool("MELLOW_ANNOUNCEMENTS", get("MELLOW_ANNOUNCEMENTS"), DEFAULT_M03_ANNOUNCEMENTS)
    if isinstance(m03_announcements, Err):
        return m03_announcements
    self_context_budget = _parse_positive_int(
        "MELLOW_SELF_CONTEXT_BUDGET",
        get("MELLOW_SELF_CONTEXT_BUDGET"),
        DEFAULT_M03_SELF_CONTEXT_BUDGET,
        maximum=100_000,
    )
    if isinstance(self_context_budget, Err):
        return self_context_budget
    weakness_disclosure = _parse_bool(
        "MELLOW_WEAKNESS_DISCLOSURE", get("MELLOW_WEAKNESS_DISCLOSURE"), DEFAULT_M03_WEAKNESS_DISCLOSURE
    )
    if isinstance(weakness_disclosure, Err):
        return weakness_disclosure
    feedback_payload_limit = _parse_positive_int(
        "MELLOW_FEEDBACK_PAYLOAD_LIMIT",
        get("MELLOW_FEEDBACK_PAYLOAD_LIMIT"),
        DEFAULT_M03_FEEDBACK_PAYLOAD_LIMIT,
        maximum=10_000,
    )
    if isinstance(feedback_payload_limit, Err):
        return feedback_payload_limit
    derivation_rules = _parse_identifier_list(
        "MELLOW_DERIVATION_RULES", get("MELLOW_DERIVATION_RULES"), DEFAULT_M03_DERIVATION_RULES
    )
    if isinstance(derivation_rules, Err):
        return derivation_rules
    gate_policy = _parse_gate_policy(get("MELLOW_LEARNED_CHANGE_GATE_POLICY"))
    if isinstance(gate_policy, Err):
        return gate_policy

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
            store_path=store_path.value,
            key_reference=key_reference,
            backup_schedule=schedule.value,
            backup_destinations=destinations.value,
            extraction_retry_limit=retry_limit.value,
            extraction_lease_duration_seconds=lease_seconds.value,
            retrieval_budget=retrieval_budget.value,
            benchmark_sizes=benchmark_sizes.value,
            sensitivity_categories=sensitivity_categories.value,
            provider_quota_thresholds=quota_thresholds.value,
            local_model_fallback=local_fallback.value,
            self_awareness_announcements=m03_announcements.value,
            self_context_budget=self_context_budget.value,
            weakness_disclosure=weakness_disclosure.value,
            feedback_payload_limit=feedback_payload_limit.value,
            derivation_rules=derivation_rules.value,
            learned_change_gate_policy=gate_policy.value,
        )
    )


def load_settings_from_process(env_file: Path | None) -> Result[Settings, ConfigurationError]:
    """Load settings using the real process environment (the only ``os.environ`` access)."""
    return load_settings(env_file, os.environ)
