"""Unit tests for mellow.bootstrap.settings (task 1.4; requirements 2.1, 4.2, 4.5, 10.2)."""

from __future__ import annotations

import ast
import builtins
import importlib
from collections.abc import Mapping
from pathlib import Path

import pytest

from mellow.bootstrap import settings as settings_module
from mellow.bootstrap.settings import ModelRef, Secret, Settings, load_settings
from mellow.shared.errors import ConfigurationError
from mellow.shared.types import Err, Ok

TZ = {"MELLOW_TIMEZONE": "Asia/Kolkata"}
FAKE_GROQ = "fake-groq-" + "x" * 24
FAKE_OR = "fake-openrouter-" + "y" * 24
FAKE_NV = "fake-nvidia-" + "z" * 24


def ok(env: Mapping[str, str], env_file: Path | None = None) -> Settings:
    result = load_settings(env_file, env)
    assert isinstance(result, Ok), result
    return result.value


def err(env: Mapping[str, str], env_file: Path | None = None) -> ConfigurationError:
    result = load_settings(env_file, env)
    assert isinstance(result, Err), result
    assert isinstance(result.error, ConfigurationError)
    return result.error


def write_env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "test.env"
    path.write_text(text, encoding="utf-8")
    return path


# --- precedence and file parsing -------------------------------------------------


def test_file_only(tmp_path: Path) -> None:
    path = write_env(tmp_path, "MELLOW_TIMEZONE=Asia/Kolkata\nMELLOW_BIND_PORT=9000\n")
    s = ok({}, path)
    assert s.owner_timezone.key == "Asia/Kolkata"
    assert s.bind_port == 9000


def test_environ_only() -> None:
    s = ok({**TZ, "MELLOW_BIND_PORT": "9100"})
    assert s.bind_port == 9100


def test_environ_overrides_file(tmp_path: Path) -> None:
    path = write_env(tmp_path, "MELLOW_TIMEZONE=Asia/Kolkata\nMELLOW_BIND_PORT=9000\n")
    s = ok({"MELLOW_BIND_PORT": "9200", "MELLOW_TIMEZONE": "UTC"}, path)
    assert s.bind_port == 9200
    assert s.owner_timezone.key == "UTC"


def test_quotes_comments_and_blank_lines(tmp_path: Path) -> None:
    path = write_env(
        tmp_path,
        "# comment\n\nMELLOW_TIMEZONE=\"Asia/Kolkata\"\nGROQ_API_KEY='" + FAKE_GROQ + "'\nUNRELATED=1\n",
    )
    s = ok({}, path)
    assert s.owner_timezone.key == "Asia/Kolkata"
    assert s.groq_api_key is not None and s.groq_api_key.reveal() == FAKE_GROQ


def test_no_variable_expansion(tmp_path: Path) -> None:
    path = write_env(tmp_path, "MELLOW_TIMEZONE=Asia/Kolkata\nLOCAL_BASE_URL=http://$HOST:1/v1\n")
    assert ok({}, path).local_base_url == "http://$HOST:1/v1"


def test_missing_file_is_not_an_error(tmp_path: Path) -> None:
    assert ok(TZ, tmp_path / "absent.env").bind_port == 8765
    assert ok(TZ, None).bind_host == "127.0.0.1"


def test_malformed_env_line_is_reported_without_content(tmp_path: Path) -> None:
    path = write_env(tmp_path, "MELLOW_TIMEZONE=Asia/Kolkata\nnot a pair secretish\n")
    e = err({}, path)
    assert "line 2" in e.safe_message
    assert "secretish" not in str(e)


def test_settings_can_be_forwarded_to_a_core_process_without_file_access() -> None:
    s = ok({
        **TZ,
        "MELLOW_CHAT_MODELS": "groq:chat-model,local:backup",
        "MELLOW_EVALUATION_MODELS": "nvidia:eval-model",
        "LOCAL_BASE_URL": "http://127.0.0.1:1234/v1",
        "GROQ_API_KEY": FAKE_GROQ,
    })

    environment = s.process_environment()

    assert environment["MELLOW_TIMEZONE"] == "Asia/Kolkata"
    assert environment["MELLOW_CHAT_MODELS"] == "groq:chat-model,local:backup"
    assert environment["MELLOW_EVALUATION_MODELS"] == "nvidia:eval-model"
    assert environment["LOCAL_BASE_URL"] == "http://127.0.0.1:1234/v1"
    assert environment["GROQ_API_KEY"] == FAKE_GROQ
    assert "OPENROUTER_API_KEY" not in environment


# --- timezone --------------------------------------------------------------------


def test_missing_timezone_fails() -> None:
    e = err({})
    assert "MELLOW_TIMEZONE" in e.safe_message


def test_empty_timezone_fails() -> None:
    assert "MELLOW_TIMEZONE" in err({"MELLOW_TIMEZONE": "  "}).safe_message


def test_no_geographic_default_for_timezone(tmp_path: Path) -> None:
    # Every other variable set: only the timezone is absent, and loading must still fail.
    env = {"MELLOW_BIND_HOST": "127.0.0.1", "MELLOW_BIND_PORT": "8765", "MELLOW_CHAT_MODELS": "groq:m"}
    assert isinstance(load_settings(None, env), Err)
    assert isinstance(load_settings(tmp_path / "none.env", {}), Err)


def test_invalid_timezone_fails() -> None:
    assert "valid IANA" in err({"MELLOW_TIMEZONE": "Mars/Olympus_Mons"}).safe_message


# --- provider chains -------------------------------------------------------------


def test_chain_parsing_free_suffix_whitespace_and_case() -> None:
    s = ok({**TZ, "MELLOW_CHAT_MODELS": " Groq:llama-x , openrouter:foo/bar:free,LOCAL:m "})
    assert s.chat_models == (
        ModelRef("groq", "llama-x"),
        ModelRef("openrouter", "foo/bar:free"),
        ModelRef("local", "m"),
    )
    assert s.evaluation_models == ()


def test_empty_chain_is_allowed() -> None:
    s = ok({**TZ, "MELLOW_CHAT_MODELS": "", "MELLOW_EVALUATION_MODELS": "nvidia:n1"})
    assert s.chat_models == ()
    assert s.evaluation_models == (ModelRef("nvidia", "n1"),)


@pytest.mark.parametrize(
    ("value", "needle"),
    [
        ("groq:a,nocolon", "entry 2"),
        (":model", "entry 1"),
        ("groq:", "entry 1"),
        ("groq:a,openrouter:b,acme:c", "entry 3"),
        ("groq:a,,nvidia:b", "entry 2"),
    ],
)
def test_malformed_chain_entries(value: str, needle: str) -> None:
    e = err({**TZ, "MELLOW_EVALUATION_MODELS": value})
    assert "MELLOW_EVALUATION_MODELS" in e.safe_message
    assert needle in e.safe_message


# --- bind address and port -------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost", "LOCALHOST", "[::1]", "127.0.0.2"])
def test_loopback_hosts_accepted(host: str) -> None:
    assert ok({**TZ, "MELLOW_BIND_HOST": host}).bind_host == host.strip("[]").lower()


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.5", "example.com", "my-machine"])
def test_non_loopback_hosts_rejected(host: str) -> None:
    e = err({**TZ, "MELLOW_BIND_HOST": host})
    assert "loopback only" in e.safe_message


def test_default_host_and_port() -> None:
    s = ok(TZ)
    assert (s.bind_host, s.bind_port) == ("127.0.0.1", 8765)


@pytest.mark.parametrize("port", ["1", "65535", "8765"])
def test_valid_ports(port: str) -> None:
    assert ok({**TZ, "MELLOW_BIND_PORT": port}).bind_port == int(port)


@pytest.mark.parametrize("port", ["0", "65536", "-1", "abc", "80.5", "+80", "1_000"])
def test_invalid_ports(port: str) -> None:
    assert "MELLOW_BIND_PORT" in err({**TZ, "MELLOW_BIND_PORT": port}).safe_message


# --- LOCAL_BASE_URL --------------------------------------------------------------


def test_local_base_url_default_none_and_valid() -> None:
    assert ok(TZ).local_base_url is None
    assert ok({**TZ, "LOCAL_BASE_URL": "http://127.0.0.1:1234/v1"}).local_base_url == "http://127.0.0.1:1234/v1"
    assert ok({**TZ, "LOCAL_BASE_URL": "https://localhost/v1"}).local_base_url == "https://localhost/v1"


@pytest.mark.parametrize("url", ["ftp://host/v1", "127.0.0.1:1234", "http://", "http://h:notaport/v1", "//host"])
def test_local_base_url_invalid(url: str) -> None:
    assert "LOCAL_BASE_URL" in err({**TZ, "LOCAL_BASE_URL": url}).safe_message


# --- secrets ---------------------------------------------------------------------


def test_absent_and_empty_keys_are_none() -> None:
    s = ok({**TZ, "GROQ_API_KEY": ""})
    assert s.groq_api_key is None and s.openrouter_api_key is None and s.nvidia_api_key is None


def test_repr_str_format_hide_secrets() -> None:
    s = ok({**TZ, "GROQ_API_KEY": FAKE_GROQ, "OPENROUTER_API_KEY": FAKE_OR, "NVIDIA_API_KEY": FAKE_NV})
    rendered = [repr(s), str(s), f"{s}", format(s, ""), repr(s.groq_api_key), f"{s.groq_api_key:>40}"]
    for text in rendered:
        for secret in (FAKE_GROQ, FAKE_OR, FAKE_NV, "fake-"):
            assert secret not in text
    assert s.groq_api_key is not None and s.groq_api_key.reveal() == FAKE_GROQ
    assert repr(Secret("abc")) == "Secret(***)"


def test_errors_never_contain_secret_values() -> None:
    e = err({"GROQ_API_KEY": FAKE_GROQ, "MELLOW_BIND_HOST": "0.0.0.0"})
    assert FAKE_GROQ not in str(e) and FAKE_GROQ not in repr(e)


# --- no I/O at import ------------------------------------------------------------


def test_import_performs_no_io(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("I/O attempted during import")

    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr(Path, "is_file", forbidden)
    importlib.reload(settings_module)


def test_module_level_code_does_not_touch_environ() -> None:
    tree = ast.parse(Path(settings_module.__file__).read_text(encoding="utf-8"))
    top_level = [node for node in tree.body if not isinstance(node, ast.FunctionDef | ast.ClassDef)]
    for node in top_level:
        for child in ast.walk(node):
            assert not (isinstance(child, ast.Attribute) and child.attr == "environ")


# --- M02 settings ---------------------------------------------------------------


def test_m02_defaults_are_local_and_typed() -> None:
    s = ok(TZ)
    assert s.store_path.is_absolute()
    assert s.key_reference == "dpapi:mellow-memory"
    assert s.backup_schedule == "daily"
    assert s.backup_destinations == ()
    assert s.extraction_retry_limit == 3
    assert s.extraction_lease_duration_seconds == 300
    assert s.retrieval_budget == 4096
    assert s.benchmark_sizes == (1_000, 100_000, 1_000_000)
    assert s.sensitivity_categories == ("credentials", "authentication", "private_identifiers")
    assert s.provider_quota_thresholds == {"groq": 0.8, "openrouter": 0.8, "nvidia": 0.8}
    assert s.local_model_fallback is None


def test_m02_values_parse_and_forward_as_typed_settings(tmp_path: Path) -> None:
    store = tmp_path / "memory.sqlite3"
    destination = tmp_path / "backups"
    s = ok(
        {
            **TZ,
            "MELLOW_STORE_PATH": str(store),
            "MELLOW_MEMORY_KEY_REFERENCE": "dpapi:owner-memory",
            "MELLOW_BACKUP_SCHEDULE": "weekly",
            "MELLOW_BACKUP_DESTINATIONS": str(destination),
            "MELLOW_EXTRACTION_MAX_RETRIES": "7",
            "MELLOW_EXTRACTION_LEASE_DURATION_SECONDS": "90",
            "MELLOW_RETRIEVAL_TOKEN_BUDGET": "8192",
            "MELLOW_BENCHMARK_SIZES": "1000, 100000",
            "MELLOW_SENSITIVITY_CATEGORIES": "financial, owner_alias",
            "MELLOW_PROVIDER_QUOTA_THRESHOLDS": "groq=80%, openrouter:0.9",
            "MELLOW_LOCAL_MODEL_FALLBACK": "local:llama.cpp",
        }
    )
    assert s.store_path == store
    assert s.key_reference == "dpapi:owner-memory"
    assert s.backup_schedule == "weekly"
    assert s.backup_destinations == (destination,)
    assert s.extraction_max_retries == 7
    assert s.extraction_lease_seconds == 90
    assert s.retrieval_token_budget == 8192
    assert s.benchmark_sizes == (1000, 100000)
    assert s.sensitivity_categories == ("financial", "owner_alias")
    assert s.provider_quota_thresholds == {"groq": 0.8, "openrouter": 0.9}
    assert s.local_model_fallback is not None
    assert (s.local_model_fallback.provider, s.local_model_fallback.model) == ("local", "llama.cpp")
    forwarded = s.process_environment()
    assert forwarded["MELLOW_STORE_PATH"] == str(store)
    assert forwarded["MELLOW_LOCAL_MODEL_FALLBACK"] == "local:llama.cpp"


@pytest.mark.parametrize("name", ["MELLOW_STORE_PATH", "MELLOW_BACKUP_DESTINATIONS"])
def test_m02_paths_reject_relative_and_traversal_values(name: str, tmp_path: Path) -> None:
    for value in ("relative.sqlite3", str(tmp_path / ".." / "outside.sqlite3")):
        error = err({**TZ, name: value})
        assert name in error.safe_message
        assert value not in str(error)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MELLOW_RETRIEVAL_BUDGET", "0"),
        ("MELLOW_RETRIEVAL_BUDGET", "-1"),
        ("MELLOW_EXTRACTION_LEASE_SECONDS", "0"),
        ("MELLOW_BENCHMARK_SIZES", "1000,0"),
        ("MELLOW_PROVIDER_QUOTA_THRESHOLDS", "groq=1.1"),
    ],
)
def test_m02_invalid_budgets_and_thresholds_are_rejected(name: str, value: str) -> None:
    error = err({**TZ, name: value})
    assert name in error.safe_message


def test_m02_loopback_enforcement_remains_active_with_memory_settings(tmp_path: Path) -> None:
    error = err(
        {
            **TZ,
            "MELLOW_BIND_HOST": "0.0.0.0",
            "MELLOW_STORE_PATH": str(tmp_path / "memory.sqlite3"),
        }
    )
    assert "loopback only" in error.safe_message


def test_m02_repr_and_diagnostics_hide_secret_values(tmp_path: Path) -> None:
    key_reference = "owner-key-reference-that-must-not-render"
    api_key = "fictional-api-secret-7f9e"
    s = ok(
        {
            **TZ,
            "GROQ_API_KEY": api_key,
            "MELLOW_MEMORY_KEY_REFERENCE": key_reference,
            "MELLOW_STORE_PATH": str(tmp_path / "memory.sqlite3"),
        }
    )
    rendered = repr(s) + repr(s.diagnostics())
    assert api_key not in rendered
    assert key_reference not in rendered
    assert "<redacted>" in rendered
