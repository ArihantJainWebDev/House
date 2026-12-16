from __future__ import annotations

import importlib
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from mellow.bootstrap.settings import ModelRef, Settings
from mellow.interfaces.launcher import LaunchPlan, default_core_process_factory, launch
from mellow.shared.types import Err, Ok


class FakeProcess:
    def __init__(self) -> None:
        self.terminated = 0

    def terminate(self) -> None:
        self.terminated += 1


class FakeWorld:
    def __init__(self, tmp_path: Path) -> None:
        self.store = tmp_path / "mellow.sqlite3"
        self.token_path = tmp_path / "launch.token"
        self.core: list[FakeProcess] = []
        self.commands = []
        self.cleaned = []
        self.probes = 0

    def factory(self, plan):
        process = FakeProcess()
        self.core.append(process)
        return process

    def opener(self, command):
        self.commands.append(command)
        return object()

    def probe(self, host, port):
        self.probes += 1
        return True

    def cleanup(self, value):
        self.cleaned.append(value)


def start(world: FakeWorld, **overrides):
    options = dict(
        store_path=world.store,
        token_path=world.token_path,
        token_factory=lambda: "launch-token",
        core_process_factory=world.factory,
        terminal_opener=world.opener,
        health_probe=world.probe,
        cleanup=world.cleanup,
    )
    options.update(overrides)
    return launch(**options)


def test_default_core_factory_forwards_parent_settings(monkeypatch, tmp_path):
    captured = {}

    class FakeCore:
        stdout = None

    def popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return FakeCore()

    monkeypatch.setattr("mellow.interfaces.launcher.subprocess.Popen", popen)
    plan = LaunchPlan(
        "127.0.0.1",
        8765,
        tmp_path / "store.sqlite3",
        tmp_path / "launch.token",
        "launch-token",
        core_environment={
            "MELLOW_TIMEZONE": "Asia/Kolkata",
            "MELLOW_CHAT_MODELS": "groq:free-model",
            "MELLOW_EVALUATION_MODELS": "local:eval-model",
            "LOCAL_BASE_URL": "http://127.0.0.1:1234/v1",
            "GROQ_API_KEY": "fictional-groq-key",
        },
    )

    default_core_process_factory(plan)

    environment = captured["env"]
    assert environment["MELLOW_TIMEZONE"] == "Asia/Kolkata"
    assert environment["MELLOW_CHAT_MODELS"] == "groq:free-model"
    assert environment["MELLOW_EVALUATION_MODELS"] == "local:eval-model"
    assert environment["LOCAL_BASE_URL"] == "http://127.0.0.1:1234/v1"
    assert environment["GROQ_API_KEY"] == "fictional-groq-key"
    assert environment["MELLOW_LAUNCH_TOKEN"] == "launch-token"
    assert environment["MELLOW_STORE_PATH"] == str(tmp_path / "store.sqlite3")


def test_success_starts_one_core_then_chat_then_trace_without_secret_in_repr(tmp_path):
    world = FakeWorld(tmp_path)
    result = start(world)

    assert result.ok
    assert len(world.core) == 1
    assert world.probes == 1
    assert len(world.commands) == 2
    assert [command.argv[2] for command in world.commands] == ["mellow.interfaces.cli_chat", "mellow.interfaces.cli_trace"]
    assert world.commands[0].environment["MELLOW_LAUNCH_TOKEN"] == "launch-token"
    assert "launch-token" not in repr(world.commands[0])
    assert "launch-token" not in repr(result.handle)
    assert world.commands[0].environment == world.commands[1].environment


def test_non_loopback_rejects_before_side_effects(tmp_path):
    world = FakeWorld(tmp_path)
    result = start(world, host="192.0.2.1")
    assert result.status == "failed"
    assert result.failure and result.failure.code == "bind_host_not_loopback"
    assert not world.core and not world.commands
    assert not world.token_path.exists()


def test_duplicate_launch_does_not_open_terminals(tmp_path):
    first = FakeWorld(tmp_path)
    first_result = start(first)
    second = FakeWorld(tmp_path)
    second_result = start(second)

    assert first_result.ok
    assert second_result.status == "already_running"
    assert not second.commands and not second.core
    first_result.handle.shutdown()


def test_token_write_failure_stops_before_core(tmp_path):
    world = FakeWorld(tmp_path)
    result = start(world, token_writer=lambda path, factory: Err(object()))
    assert result.status == "failed"
    assert result.failure and result.failure.code == "token_write_failed"
    assert not world.core and not world.commands


@pytest.mark.parametrize("probe_result", [False, ""])
def test_core_startup_or_probe_failure_cleans_up_without_terminals(tmp_path, probe_result):
    world = FakeWorld(tmp_path)
    result = start(world, health_probe=lambda: probe_result)
    assert result.status == "failed"
    assert result.failure and result.failure.code == "core_not_ready"
    assert not world.commands
    assert world.cleaned == world.core


def test_core_factory_failure_is_safe_and_cleans_lock(tmp_path):
    world = FakeWorld(tmp_path)

    def fail(_plan):
        raise RuntimeError("token launch-token and private path")

    result = start(world, core_process_factory=fail)
    assert result.status == "failed"
    assert result.failure and result.failure.code == "startup_failed"
    assert "launch-token" not in repr(result)
    assert not list(tmp_path.glob("*.mellow.lock"))


def test_terminal_opener_failure_cleans_core_and_lock(tmp_path):
    world = FakeWorld(tmp_path)

    def fail(command):
        raise OSError("private terminal launch-token")

    result = start(world, terminal_opener=fail)
    assert result.status == "failed"
    assert result.failure and result.failure.code == "startup_failed"
    assert world.cleaned == world.core
    assert not list(tmp_path.glob("*.mellow.lock"))


def test_shutdown_is_idempotent_and_removes_only_owned_lock(tmp_path):
    world = FakeWorld(tmp_path)
    result = start(world)
    handle = result.handle
    assert handle is not None
    lock = world.store.with_name(world.store.name + ".mellow.lock")
    handle.shutdown()
    handle.shutdown()
    assert not lock.exists()
    assert len(world.cleaned) == 3


def test_second_instance_cannot_remove_first_lock(tmp_path):
    first = FakeWorld(tmp_path)
    first_result = start(first)
    assert first_result.handle is not None
    lock = first.store.with_name(first.store.name + ".mellow.lock")
    second = FakeWorld(tmp_path)
    second_result = start(second)
    assert second_result.status == "already_running"
    assert lock.exists()
    first_result.handle.shutdown()


def test_import_has_no_startup_side_effects(monkeypatch):
    module = importlib.import_module("mellow.interfaces.launcher")
    monkeypatch.setattr(module.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("import started a process"))
    importlib.reload(module)


def test_entrypoint_importable():
    module = importlib.import_module("mellow.interfaces.launcher")
    assert callable(module.main)


def test_main_loads_project_env_path_and_forwards_validated_settings(monkeypatch, tmp_path):
    module = importlib.import_module("mellow.interfaces.launcher")
    world = FakeWorld(tmp_path)
    result = start(world)
    called = {}
    loaded = {}

    def load_settings(env_file):
        loaded["env_file"] = env_file
        return Ok(Settings(owner_timezone=ZoneInfo("UTC"), chat_models=(ModelRef("local", "test"),)))

    monkeypatch.setattr("mellow.bootstrap.settings.load_settings_from_process", load_settings)
    monkeypatch.setattr(module, "launch", lambda **kwargs: (called.update(kwargs) or result))
    monkeypatch.setattr("builtins.input", lambda: (_ for _ in ()).throw(KeyboardInterrupt))
    monkeypatch.chdir(tmp_path)

    assert module.main(["--store", str(world.store)]) == 0
    assert loaded["env_file"] == tmp_path / ".env"
    assert called["core_environment"] == {
        "MELLOW_TIMEZONE": "UTC",
        "MELLOW_BIND_HOST": "127.0.0.1",
        "MELLOW_BIND_PORT": "8765",
        "MELLOW_CHAT_MODELS": "local:test",
        "MELLOW_EVALUATION_MODELS": "",
    }
    assert len(world.cleaned) == 3


def test_main_ctrl_c_shuts_down_cleanly(monkeypatch, tmp_path):
    module = importlib.import_module("mellow.interfaces.launcher")
    world = FakeWorld(tmp_path)
    result = start(world)
    called = {}
    monkeypatch.setattr(module, "launch", lambda **kwargs: (called.update(kwargs) or result))
    monkeypatch.setattr("builtins.input", lambda: (_ for _ in ()).throw(KeyboardInterrupt))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MELLOW_TIMEZONE", "UTC")
    monkeypatch.setenv("MELLOW_CHAT_MODELS", "local:test")
    assert module.main(["--store", str(world.store)]) == 0
    assert called["core_environment"]["MELLOW_TIMEZONE"] == "UTC"
    assert called["core_environment"]["MELLOW_CHAT_MODELS"] == "local:test"
    assert len(world.cleaned) == 3
