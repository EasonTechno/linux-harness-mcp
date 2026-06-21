"""End-to-end tests against the live HTTP MCP server.

These start the server as a subprocess on an ephemeral port and drive the
real MCP Streamable HTTP surface with the official client SDK, then also
probe the auth/origin middleware with raw httpx.
"""

from __future__ import annotations

import asyncio
import os
import socket
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_health(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    last_exc: Exception | None = None
    url = f"http://127.0.0.1:{port}/health"
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200 and r.json().get("status") == "ok":
                return
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
        time.sleep(0.2)
    raise RuntimeError(f"server did not become healthy on {port}: {last_exc}")


@pytest.fixture()
def server_no_auth(tmp_path):
    port = _free_port()
    env = {**os.environ, "HARNESS_HOST": "127.0.0.1", "HARNESS_PORT": str(port)}
    import subprocess

    proc = subprocess.Popen(
        [sys.executable, "-m", "linux_harness.server"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        _wait_health(port)
        yield port
    finally:
        import signal

        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.wait(timeout=5)


@pytest.fixture()
def server_with_auth(tmp_path):
    port = _free_port()
    env = {
        **os.environ,
        "HARNESS_HOST": "127.0.0.1",
        "HARNESS_PORT": str(port),
        "HARNESS_TOKEN": "sekret",
        "HARNESS_ALLOWED_ORIGINS": "https://allowed.example",
    }
    import subprocess

    proc = subprocess.Popen(
        [sys.executable, "-m", "linux_harness.server"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        _wait_health(port)
        yield port
    finally:
        import signal

        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.wait(timeout=5)


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


async def _client_session(port: int, headers: dict[str, str] | None = None):
    from mcp.client.streamable_http import streamable_http_client
    from mcp.client.session import ClientSession

    url = f"http://127.0.0.1:{port}/mcp"
    http_client = httpx.AsyncClient(headers=headers) if headers else None
    ctx = streamable_http_client(url, http_client=http_client)
    read, write, _get_sid = await ctx.__aenter__()
    session = ClientSession(read, write)
    await session.__aenter__()
    await session.initialize()
    return session, ctx


async def _close(session, ctx):
    await session.__aexit__(None, None, None)
    await ctx.__aexit__(None, None, None)


def test_health_endpoint(server_no_auth):
    port = server_no_auth
    r = httpx.get(f"http://127.0.0.1:{port}/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["mcp_endpoint"] == "/mcp"
    assert body["transport"] == "streamable-http"
    assert body["auth"] == "disabled"


def test_list_and_call_tools(server_no_auth):
    port = server_no_auth

    async def go():
        session, ctx = await _client_session(port)
        try:
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            expected = {
                "shell_exec", "python_exec", "file_read", "file_write",
                "list_dir", "make_dir", "delete_path", "move_path",
                "stat_path", "glob_search",
            }
            assert expected.issubset(names), f"missing: {expected - names}"

            # shell
            res = await session.call_tool("shell_exec", {"command": "echo harness_ok"})
            assert not res.isError
            text = res.content[0].text
            assert "harness_ok" in text

            # python with argv
            res = await session.call_tool(
                "python_exec",
                {"code": "import sys; print('py', 2*3, sys.argv[1])", "args": ["Z"]},
            )
            assert not res.isError
            assert "py 6 Z" in res.content[0].text

            # file write + read roundtrip
            target = f"/tmp/harness_e2e_{port}.txt"
            res = await session.call_tool(
                "file_write", {"path": target, "content": "hello harness\n"}
            )
            assert not res.isError, res.content[0].text
            res = await session.call_tool("file_read", {"path": target})
            assert "hello harness" in res.content[0].text
            # stat
            res = await session.call_tool("stat_path", {"path": target})
            import json
            st = json.loads(res.content[0].text)
            assert st["type"] == "file"
            # cleanup via delete
            await session.call_tool("delete_path", {"path": target})
        finally:
            await _close(session, ctx)

    _run(go())


def test_tool_error_becomes_mcp_error(server_no_auth):
    port = server_no_auth

    async def go():
        session, ctx = await _client_session(port)
        try:
            res = await session.call_tool("file_read", {"path": "/no/such/path/xyz"})
            assert res.isError
            assert "not found" in res.content[0].text
        finally:
            await _close(session, ctx)

    _run(go())


def test_auth_rejects_missing_token(server_with_auth):
    port = server_with_auth
    # No Authorization header -> 401
    r = httpx.post(
        f"http://127.0.0.1:{port}/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        headers={"Accept": "application/json, text/event-stream"},
    )
    assert r.status_code == 401


def test_auth_accepts_valid_token(server_with_auth):
    port = server_with_auth

    async def go():
        session, ctx = await _client_session(
            port, headers={"Authorization": "Bearer sekret"}
        )
        try:
            res = await session.call_tool("shell_exec", {"command": "echo authed"})
            assert not res.isError
            assert "authed" in res.content[0].text
        finally:
            await _close(session, ctx)

    _run(go())


def test_origin_rejected_when_not_allowed(server_with_auth):
    port = server_with_auth
    r = httpx.post(
        f"http://127.0.0.1:{port}/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        headers={
            "Accept": "application/json, text/event-stream",
            "Origin": "https://evil.example",
            "Authorization": "Bearer sekret",
        },
    )
    assert r.status_code == 403
