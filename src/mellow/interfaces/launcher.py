"""Process launcher for the local Core Service and its two thin terminals.

The launcher owns no application state.  Service construction, readiness checks,
terminal creation, and cleanup are injected so startup can be tested without
opening a window or binding a socket.
"""
from __future__ import annotations

import argparse
import inspect
import os
import socket
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

from mellow.interfaces.api.app import create_launch_token, validate_bind_host
from mellow.shared.errors import ConfigurationError
from mellow.shared.types import Err, Ok, Result


class Process(Protocol):
    def terminate(self) -> Any: ...
    def wait(self, timeout: float | None = None) -> Any: ...


@dataclass(frozen=True, slots=True)
class TerminalCommand:
    """A child command whose environment is redacted from repr/log output."""

    argv: tuple[str, ...]
    environment: Mapping[str, str] = field(repr=False)

    def __repr__(self) -> str:
        return f"TerminalCommand(argv={self.argv!r}, environment=<redacted>)"


@dataclass(frozen=True, slots=True)
class LaunchPlan:
    host: str
    port: int
    store_path: Path
    token_path: Path
    token: str = field(repr=False)
    provider_mode: str = "production"
    cleanup_store: bool = False
    core_environment: Mapping[str, str] = field(default_factory=dict, repr=False)

    @property
    def base_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"

    def __repr__(self) -> str:
        return (
            "LaunchPlan(host={!r}, port={!r}, store_path={!r}, token_path={!r}, "
            "token=<redacted>)"
        ).format(self.host, self.port, self.store_path, self.token_path)


@dataclass(frozen=True, slots=True)
class LaunchFailure:
    code: str
    message: str

    def __repr__(self) -> str:
        return f"LaunchFailure(code={self.code!r}, message={self.message!r})"


@dataclass(frozen=True, slots=True)
class LaunchResult:
    status: str
    handle: LaunchHandle | None = None
    failure: LaunchFailure | None = None

    @property
    def ok(self) -> bool:
        return self.status == "started"


class _OwnedLock:
    def __init__(self, path: Path, descriptor: int, marker: str) -> None:
        self.path = path
        self.descriptor = descriptor
        self.marker = marker
        self.released = False

    @classmethod
    def acquire(cls, store_path: Path) -> Result[_OwnedLock, LaunchFailure]:
        path = store_path.with_name(store_path.name + ".mellow.lock")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            marker = f"pid={os.getpid()} owner={uuid.uuid4().hex}"
            with os.fdopen(descriptor, "w", encoding="ascii") as stream:
                stream.write(marker)
            # Reopen and retain a descriptor as an ownership witness.  The lock
            # is never removed merely because it looks stale.
            descriptor = os.open(path, os.O_RDONLY)
            return Ok(cls(path, descriptor, marker))
        except FileExistsError:
            return Err(LaunchFailure("already_running", "A Core Service already runs for this store."))
        except (OSError, TypeError):
            return Err(LaunchFailure("lock_failed", "The Core Service lock could not be created."))

    def release(self) -> None:
        if self.released:
            return
        self.released = True
        try:
            os.close(self.descriptor)
        except OSError:
            pass
        try:
            # Only this object can release its lock.  A replacement file is
            # left untouched if another process changed the path meanwhile.
            if self.path.read_text(encoding="ascii") == self.marker:
                self.path.unlink()
        except (OSError, UnicodeError):
            pass


class LaunchHandle:
    """Idempotent cleanup handle returned after successful startup."""

    def __init__(self, core: Any, terminals: Sequence[Any], lock: _OwnedLock, token_path: Path, token: str, cleanup: Callable[[Any], Any] | None, store_path: Path | None = None, cleanup_store: bool = False) -> None:
        self._core = core
        self._terminals = tuple(terminals)
        self._lock = lock
        self._token_path = token_path
        self._token = token
        self._cleanup = cleanup
        self._store_path = store_path
        self._cleanup_store = cleanup_store
        self._closed = False

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        for terminal in reversed(self._terminals):
            _safe_cleanup(terminal, self._cleanup)
        _safe_cleanup(self._core, self._cleanup)
        try:
            if self._token_path.read_text(encoding="utf-8") == self._token:
                self._token_path.unlink()
        except (OSError, UnicodeError):
            pass
        self._lock.release()
        if self._cleanup_store and self._store_path is not None:
            for suffix in ("", "-wal", "-shm"):
                try:
                    self._store_path.with_name(self._store_path.name + suffix).unlink()
                except OSError:
                    pass


def _safe_cleanup(value: Any, cleanup: Callable[[Any], Any] | None) -> None:
    try:
        if cleanup is not None:
            result = cleanup(value)
        elif hasattr(value, "terminate"):
            result = value.terminate()
            waiter = getattr(value, "wait", None)
            if waiter is not None:
                try:
                    waiter(timeout=5)
                except Exception:
                    killer = getattr(value, "kill", None)
                    if killer is not None:
                        killer()
        elif hasattr(value, "close"):
            result = value.close()
        else:
            return
        if inspect.isawaitable(result):
            # Startup/shutdown is deliberately synchronous.  Async injected
            # cleanup belongs to the caller's adapter, not this interface.
            return
    except Exception:
        return


def _remove_token(path: Path, token: str) -> None:
    try:
        if path.read_text(encoding="utf-8") == token:
            path.unlink()
    except (OSError, UnicodeError):
        pass


def _call_probe(probe: Callable[..., Any], plan: LaunchPlan) -> bool:
    try:
        parameters = inspect.signature(probe).parameters
        result = probe(plan.host, plan.port) if len(parameters) >= 2 else probe(plan) if len(parameters) == 1 else probe()
        return bool(result)
    except Exception:
        return False


def _failure(code: str, message: str) -> LaunchResult:
    return LaunchResult("failed", failure=LaunchFailure(code, message))


def _commands(plan: LaunchPlan) -> tuple[TerminalCommand, TerminalCommand]:
    env = {
        "MELLOW_API_URL": plan.base_url,
        "MELLOW_LAUNCH_TOKEN": plan.token,
        "MELLOW_TOKEN_PATH": str(plan.token_path),
        "MELLOW_PROVIDER_MODE": plan.provider_mode,
    }
    # The token is passed only in the child environment, never in a URL.
    chat = TerminalCommand((sys.executable, "-m", "mellow.interfaces.cli_chat", "--url", plan.base_url), env)
    trace = TerminalCommand((sys.executable, "-m", "mellow.interfaces.cli_trace", "--url", plan.base_url), env)
    return chat, trace


def launch(
    *,
    store_path: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    token_path: Path | None = None,
    token_factory: Callable[[], str] | None = None,
    token_writer: Callable[..., Result[str, Any]] = create_launch_token,
    core_process_factory: Callable[[LaunchPlan], Any],
    terminal_opener: Callable[[TerminalCommand], Any],
    health_probe: Callable[..., Any],
    cleanup: Callable[[Any], Any] | None = None,
    provider_mode: str = "production",
    cleanup_store: bool = False,
    core_environment: Mapping[str, str] | None = None,
) -> LaunchResult:
    """Start one Core Service, then Chat and Trace, in that order."""
    bind = validate_bind_host(host)
    if isinstance(bind, Err):
        return _failure("bind_host_not_loopback", "Core Service bind host must be loopback.")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        return _failure("bind_port_invalid", "Core Service bind port is invalid.")
    if not isinstance(store_path, Path):
        return _failure("store_path_invalid", "Core Service store path is invalid.")
    token_path = token_path or store_path.with_name(store_path.name + ".token")
    lock_result = _OwnedLock.acquire(store_path)
    if isinstance(lock_result, Err):
        return LaunchResult("already_running" if lock_result.error.code == "already_running" else "failed", failure=lock_result.error)
    lock = lock_result.value
    try:
        writer = token_factory
        token_result = token_writer(token_path, writer) if writer is not None else token_writer(token_path)
        if isinstance(token_result, Err):
            lock.release()
            return _failure("token_write_failed", "The per-launch token could not be written.")
        token = token_result.value
        if not isinstance(token, str) or not token:
            lock.release()
            return _failure("token_invalid", "The per-launch token is invalid.")
        plan = LaunchPlan(
            bind.value,
            port,
            store_path,
            token_path,
            token,
            provider_mode,
            cleanup_store,
            dict(core_environment or {}),
        )
        core = core_process_factory(plan)
        if core is None or not _call_probe(health_probe, plan):
            _safe_cleanup(core, cleanup)
            _remove_token(token_path, token)
            lock.release()
            return _failure("core_not_ready", "The Core Service did not become ready.")
        terminals: list[Any] = []
        for command in _commands(plan):
            opened = terminal_opener(command)
            if opened is None:
                raise RuntimeError("terminal opener returned no process")
            terminals.append(opened)
        return LaunchResult("started", handle=LaunchHandle(core, terminals, lock, token_path, token, cleanup, store_path, cleanup_store))
    except Exception:
        # No exception detail, path, token, or process representation crosses
        # the interface boundary.
        try:
            if "terminals" in locals():
                for terminal in reversed(terminals):
                    _safe_cleanup(terminal, cleanup)
            if "core" in locals():
                _safe_cleanup(core, cleanup)
        finally:
            _remove_token(token_path, token) if "token" in locals() else None
            lock.release()
        return _failure("startup_failed", "The Core Service could not be started.")


def _forward_core_output(process: subprocess.Popen[str]) -> None:
    if process.stdout is None:
        return
    try:
        for line in process.stdout:
            print(f"[core] {line.rstrip()}", flush=True)
    except OSError:
        pass


def default_core_process_factory(plan: LaunchPlan) -> subprocess.Popen[str]:
    command = [sys.executable, "-m", "uvicorn", "mellow.bootstrap.wiring:create_app", "--factory", "--host", plan.host, "--port", str(plan.port)]
    environment = dict(os.environ)
    environment.update(plan.core_environment)
    environment.update({
        "MELLOW_LAUNCH_TOKEN": plan.token,
        "MELLOW_STORE_PATH": str(plan.store_path),
        "MELLOW_PROVIDER_MODE": plan.provider_mode,
        "MELLOW_TIMEZONE": "UTC" if plan.provider_mode == "scripted" else environment.get("MELLOW_TIMEZONE", ""),
        "MELLOW_BIND_HOST": plan.host,
        "MELLOW_BIND_PORT": str(plan.port),
        "MELLOW_CHAT_MODELS": environment.get("MELLOW_CHAT_MODELS", ""),
        "GROQ_API_KEY": environment.get("GROQ_API_KEY", ""),
        "OPENROUTER_API_KEY": environment.get("OPENROUTER_API_KEY", ""),
        "NVIDIA_API_KEY": environment.get("NVIDIA_API_KEY", ""),
    })
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=environment)
    threading.Thread(target=_forward_core_output, args=(process,), daemon=True).start()
    return process


def _default_health_probe(plan: LaunchPlan) -> bool:
    try:
        import httpx
        deadline = __import__("time").monotonic() + 15
        while __import__("time").monotonic() < deadline:
            try:
                response = httpx.get(f"{plan.base_url}/health", headers={"Authorization": f"Bearer {plan.token}"}, timeout=0.5, trust_env=False)
                if response.status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            __import__("time").sleep(0.05)
    except Exception:
        pass
    return False


def default_terminal_opener(command: TerminalCommand) -> subprocess.Popen[bytes]:
    environment = dict(os.environ, **command.environment)
    if os.name != "nt":
        return subprocess.Popen(list(command.argv), env=environment)
    # CREATE_NEW_CONSOLE avoids cmd.exe/start quoting and runs the current
    # house interpreter with the launch environment inherited verbatim.
    return subprocess.Popen(list(command.argv), env=environment, creationflags=subprocess.CREATE_NEW_CONSOLE)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mellow")
    parser.add_argument("--demo", action="store_true", help="run the safe local scripted demo")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--store", type=Path, default=None)
    parser.add_argument("--token-path", type=Path, default=None)
    parser.add_argument("--provider-mode", choices=("production", "scripted"), default="production", help="explicit local scripted mode for development only")
    args = parser.parse_args(argv)

    if args.demo:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = int(probe.getsockname()[1])
        demo_root = Path(tempfile.mkdtemp(prefix="mellow-demo-"))
        store = demo_root / "demo.sqlite3"
        mode = "scripted"
        host = "127.0.0.1"
        core_environment = {}
        cleanup_store = True
    else:
        from mellow.bootstrap.settings import load_settings_from_process
        settings_result = load_settings_from_process(Path.cwd() / ".env")
        if isinstance(settings_result, Err):
            print("[mellow] startup_failed: configuration is invalid; set MELLOW_TIMEZONE and provider settings, or use --demo.", file=sys.stderr, flush=True)
            return 1
        if not settings_result.value.chat_models:
            print("[mellow] no_chat_provider: configure MELLOW_CHAT_MODELS, or use --demo.", file=sys.stderr, flush=True)
            return 1
        port = args.port or settings_result.value.bind_port
        store = args.store or (Path.home() / "AppData" / "Local" / "Mellow" / "store.sqlite3")
        host = args.host or settings_result.value.bind_host
        mode = args.provider_mode
        core_environment = settings_result.value.process_environment()
        cleanup_store = False

    result = launch(
        store_path=store,
        host=host,
        port=port,
        token_path=args.token_path,
        provider_mode=mode,
        cleanup_store=cleanup_store,
        core_environment=core_environment,
        core_process_factory=default_core_process_factory,
        terminal_opener=default_terminal_opener,
        health_probe=_default_health_probe,
    )
    if not result.ok:
        failure = result.failure
        if failure is not None:
            print(f"[mellow] {failure.code}: {failure.message} Check the local Python environment and retry with --demo.", file=sys.stderr, flush=True)
        if cleanup_store:
            shutil.rmtree(demo_root, ignore_errors=True)
        return 1
    print(f"[mellow] Core ready in {mode} mode. Chat and Trace terminals opened.", flush=True)
    try:
        while True:
            input()
    except (EOFError, KeyboardInterrupt):
        if result.handle is not None:
            result.handle.shutdown()
        if cleanup_store:
            shutil.rmtree(demo_root, ignore_errors=True)
        return 0


__all__ = [
    "LaunchFailure", "LaunchHandle", "LaunchPlan", "LaunchResult", "TerminalCommand",
    "default_core_process_factory", "default_terminal_opener", "launch", "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
