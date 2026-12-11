import asyncio
import io
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from adp_core.fastapi import create_base_app
from adp_core.logging import configure_logging, get_trace_id, reset_trace_id, set_trace_id
from adp_mcp_kit import (
    McpApp,
    McpCallError,
    McpClient,
    McpTimeoutError,
    ToolSchemaMismatchError,
    create_mcp_app,
)
from fastapi import FastAPI

SCHEMA = Path(__file__).resolve().parents[1] / "fixtures" / "demo.tools.json"
TOKEN = "tok-demo-1"


def _mcp(strict: bool = True, register_slow: bool = True) -> McpApp:
    mcp = create_mcp_app("demo", SCHEMA, strict, tokens=[TOKEN, "tok-other"])

    @mcp.tool()
    async def echo(text: str, times: int = 1, tags: list[str] | None = None) -> dict[str, object]:
        if text == "boom":
            raise ValueError("工具内部错误")
        return {"text": text * times, "trace_id": get_trace_id()}

    if register_slow:

        @mcp.tool()
        async def slow(seconds: float) -> str:
            await asyncio.sleep(seconds)
            return "done"

    return mcp


def _host_app(mcp: McpApp) -> FastAPI:
    app = create_base_app("demo-host")
    app.mount("/", mcp)
    return app


@asynccontextmanager
async def _running(mcp: McpApp) -> AsyncIterator[FastAPI]:
    app = _host_app(mcp)
    async with mcp.lifespan():
        yield app


def _client(app: FastAPI, token: str = TOKEN, timeout_s: float = 5.0) -> McpClient:
    def factory(headers: dict[str, str], timeout: float) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), headers=headers, timeout=timeout
        )

    return McpClient(
        "http://testserver/mcp", token, timeout_s=timeout_s, http_client_factory=factory
    )


async def test_call_tool_end_to_end_with_trace_and_audit() -> None:
    buf = io.StringIO()
    configure_logging("demo", stream=buf)
    mcp = _mcp()
    async with _running(mcp) as app:
        token = set_trace_id("trace-from-caller")
        try:
            result = await _client(app).call("echo", {"text": "违约金", "times": 2})
        finally:
            reset_trace_id(token)
    assert result == {"text": "违约金违约金", "trace_id": "trace-from-caller"}
    audits = [json.loads(x) for x in buf.getvalue().splitlines() if '"mcp_tool_call"' in x]
    (audit,) = audits
    assert audit["tool"] == "echo"
    assert audit["ok"] is True
    assert audit["caller"].startswith("caller-")
    assert audit["trace_id"] == "trace-from-caller"
    assert "duration_ms" in audit
    assert "违约金" not in buf.getvalue()
    assert TOKEN not in buf.getvalue()


async def test_unauthorized_requests_rejected() -> None:
    mcp = _mcp()
    async with _running(mcp) as app:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://testserver"
        ) as http:
            no_token = await http.post("/mcp", json={})
            bad = await http.post("/mcp", json={}, headers={"Authorization": "Bearer nope"})
            health = await http.get("/healthz")
        with pytest.raises(McpCallError):
            await _client(app, token="nope").call("echo", {"text": "x"})
    assert no_token.status_code == 401
    assert bad.status_code == 401
    assert health.status_code == 200


async def test_tool_error_raises_mcp_call_error() -> None:
    mcp = _mcp()
    async with _running(mcp) as app:
        with pytest.raises(McpCallError, match="工具返回错误"):
            await _client(app).call("echo", {"text": "boom"})


async def test_client_timeout() -> None:
    mcp = _mcp()
    async with _running(mcp) as app:
        with pytest.raises(McpTimeoutError):
            await _client(app, timeout_s=0.2).call("slow", {"seconds": 2})


async def test_strict_startup_rejects_schema_mismatch() -> None:
    mcp = _mcp(strict=True, register_slow=False)
    with pytest.raises(ToolSchemaMismatchError, match="缺少工具：slow"):
        async with mcp.lifespan():
            pass


async def test_non_strict_startup_only_warns() -> None:
    buf = io.StringIO()
    configure_logging("demo", stream=buf)
    mcp = _mcp(strict=False, register_slow=False)
    async with mcp.lifespan():
        pass
    assert "mcp_tool_schema_mismatch" in buf.getvalue()
    assert await mcp.validate() == ["缺少工具：slow"]


def test_tokens_required() -> None:
    with pytest.raises(ValueError, match="tokens_env"):
        McpApp("demo", SCHEMA)


def test_tokens_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MCP_TOKENS", "a, b,,")
    assert McpApp("demo", SCHEMA, tokens_env="DEMO_MCP_TOKENS").tokens() == {"a", "b"}


def test_tokens_read_once_not_per_request(monkeypatch: pytest.MonkeyPatch) -> None:
    from adp_mcp_kit import server as server_mod

    reads: list[str] = []

    def fake_env_value(name: str, default: str = "") -> str:
        reads.append(name)
        return "a"

    monkeypatch.setattr(server_mod, "env_value", fake_env_value)
    app = McpApp("demo", SCHEMA, tokens_env="DEMO_MCP_TOKENS")
    for _ in range(3):
        assert app.tokens() == {"a"}
    assert reads == ["DEMO_MCP_TOKENS"]
