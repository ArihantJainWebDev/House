from __future__ import annotations

import os
import queue
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _environment(*, token: str, store: Path, port: int, mode: str) -> dict[str, str]:
    environment = dict(os.environ)
    for name in (
        "GROQ_API_KEY", "OPENROUTER_API_KEY", "NVIDIA_API_KEY", "LOCAL_BASE_URL",
        "MELLOW_CHAT_MODELS", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
        "http_proxy", "https_proxy", "all_proxy",
    ):
        environment.pop(name, None)
    environment.update(
        {
            "MELLOW_TIMEZONE": "UTC",
            "MELLOW_PROVIDER_MODE": mode,
            "MELLOW_LAUNCH_TOKEN": token,
            "MELLOW_STORE_PATH": str(store),
            "MELLOW_BIND_HOST": "127.0.0.1",
            "MELLOW_BIND_PORT": str(port),
        }
    )
    return environment


def _wait_for_health(port: int, token: str) -> None:
    deadline = time.monotonic() + 15
    headers = {"Authorization": f"Bearer {token}"}
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"http://127.0.0.1:{port}/health", headers=headers, timeout=0.5, trust_env=False)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    raise AssertionError("the real Core Service did not become ready")


def _read_lines(process: subprocess.Popen[str], values: queue.Queue[str]) -> None:
    assert process.stdout is not None
    for line in process.stdout:
        values.put(line.rstrip("\r\n"))


def _stop(process: subprocess.Popen[str]) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_real_core_chat_and_trace_entry_modules_share_one_trace(tmp_path: Path) -> None:
    """Run the installed process path, not an ASGI or launcher fake."""
    token = "smoke-token-" + os.urandom(8).hex()
    store = tmp_path / "real-process.sqlite3"
    port = _free_port()
    environment = _environment(token=token, store=store, port=port, mode="scripted")
    core = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "mellow.bootstrap.wiring:create_app", "--factory", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    trace = chat = None
    trace_lines: queue.Queue[str] = queue.Queue()
    trace_reader = None
    try:
        _wait_for_health(port, token)
        base_url = f"http://127.0.0.1:{port}"
        trace = subprocess.Popen(
            [sys.executable, "-m", "mellow.interfaces.cli_trace", "--url", base_url, "--token", token],
            cwd=ROOT,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        trace_reader = threading.Thread(target=_read_lines, args=(trace, trace_lines), daemon=True)
        trace_reader.start()
        time.sleep(1.5)
        chat = subprocess.Popen(
            [sys.executable, "-m", "mellow.interfaces.cli_chat", "--url", base_url, "--token", token],
            cwd=ROOT,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        assert chat.stdin is not None
        chat_output, chat_error = chat.communicate(
            input=(
                "A fictional message about a moonlit attic.\n"
                "A fictional message about a silver hallway.\n"
                "A fictional message about a quiet cellar.\n"
            ),
            timeout=15,
        )
        assert chat.returncode == 0, chat_error
        expected = "[scripted demo] I received your message and traced the request."
        assert chat_output.count(expected) == 3
        assert "[completed: stop]" not in chat_output
        assert "[failed:" not in chat_output
        assert "> " in chat_output

        completed_lines: list[str] = []
        observed: list[str] = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and len(completed_lines) < 3:
            try:
                line = trace_lines.get(timeout=0.25)
            except queue.Empty:
                continue
            observed.append(line)
            if "reply.completed" in line:
                completed_lines.append(line)
        if not any("input.received" in line for line in observed):
            _stop(trace)
            _stop(core)
            trace_error = trace.stderr.read() if trace.stderr is not None else ""
            core_error = core.stderr.read() if core.stderr is not None else ""
            raise AssertionError(f"trace client produced no live events; stderr={trace_error!r}; core={core_error!r}; lines={observed!r}")
        assert len(completed_lines) == 3
        assert any("model.call" in line for line in observed)
        trace_ids = {line.split("trace=", 1)[1].split()[0] for line in completed_lines}
        assert len(trace_ids) == 3
        assert all(trace_id for trace_id in trace_ids)
        assert all("provider_unavailable" not in line and "internal_error" not in line for line in observed)
        for trace_id in trace_ids:
            assert any(trace_id in line and "input.received" in line for line in observed)
            assert any(trace_id in line and "reply.streaming" in line for line in observed)
            assert any(trace_id in line and "reply.completed" in line for line in completed_lines)
    finally:
        for process in (chat, trace, core):
            if process is not None:
                _stop(process)
        if trace_reader is not None:
            trace_reader.join(timeout=2)
        for suffix in ("", "-wal", "-shm", ".mellow.lock"):
            artifact = store.with_name(store.name + suffix)
            for _ in range(30):
                if not artifact.exists():
                    break
                try:
                    artifact.unlink()
                    break
                except PermissionError:
                    time.sleep(0.1)
            assert not artifact.exists()


def test_real_mellow_entrypoint_loads_project_env_and_starts_production(tmp_path: Path) -> None:
    """A project .env supplies provider settings to the production Core child."""
    token = "env-provider-token"
    store = tmp_path / "env-provider.sqlite3"
    port = _free_port()
    (tmp_path / ".env").write_text(
        "MELLOW_TIMEZONE=UTC\n"
        "MELLOW_CHAT_MODELS=local:fictional-smoke-model\n"
        "LOCAL_BASE_URL=http://127.0.0.1:1234/v1\n",
        encoding="utf-8",
    )
    environment = _environment(token=token, store=store, port=port, mode="production")
    result = subprocess.run(
        [sys.executable, "-m", "mellow.interfaces.launcher", "--store", str(store), "--port", str(port)],
        cwd=tmp_path,
        env=environment,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "Core ready in production mode" in result.stdout
    assert "no_chat_provider" not in result.stdout + result.stderr
    assert "cli_chat" not in result.stdout + result.stderr
    assert "cli_trace" not in result.stdout + result.stderr
    assert store.exists()
    assert not store.with_name(store.name + ".mellow.lock").exists()
    assert not store.with_suffix(".token").exists()
