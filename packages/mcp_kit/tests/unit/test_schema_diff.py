from pathlib import Path

import pytest
from adp_mcp_kit import assert_tools_match, diff_tool_schemas, load_tools_schema
from mcp.server.mcpserver import MCPServer

SCHEMA = Path(__file__).resolve().parents[1] / "fixtures" / "demo.tools.json"
CONTRACT = load_tools_schema(SCHEMA)
SLOW = {"type": "object", "required": ["seconds"], "properties": {"seconds": {"type": "number"}}}


def _echo(**overrides: object) -> dict[str, object]:
    schema: dict[str, object] = {
        "type": "object",
        "required": ["text"],
        "properties": {
            "text": {"type": "string"},
            "times": {"type": "integer"},
            "tags": {"anyOf": [{"type": "array"}, {"type": "null"}]},
        },
    }
    schema.update(overrides)
    return schema


def test_matching_schema_has_no_diff() -> None:
    assert diff_tool_schemas({"echo": _echo(), "slow": SLOW}, CONTRACT) == []


def test_missing_and_extra_tools() -> None:
    problems = diff_tool_schemas({"echo": _echo(), "other": SLOW}, CONTRACT)
    assert "缺少工具：slow" in problems
    assert "契约中没有的工具：other" in problems


def test_required_and_type_mismatch() -> None:
    bad = _echo(
        required=["text", "times"],
        properties={"text": {"type": "integer"}, "times": {"type": "integer"}, "x": {}},
    )
    problems = diff_tool_schemas({"echo": bad, "slow": SLOW}, CONTRACT)
    assert any(p.startswith("echo.required 不一致") for p in problems)
    assert any(p.startswith("echo.text 类型不一致") for p in problems)
    assert "echo.tags 实现中缺少该参数" in problems
    assert "echo.x 契约中没有该参数" in problems


def test_assert_tools_match_with_real_server() -> None:
    def factory() -> MCPServer:
        server = MCPServer("demo")

        @server.tool()
        def echo(text: str, times: int = 1, tags: list[str] | None = None) -> str:
            return text * times

        @server.tool()
        def slow(seconds: float) -> str:
            return "ok"

        return server

    assert_tools_match(factory, SCHEMA)

    def broken() -> MCPServer:
        server = MCPServer("demo")

        @server.tool()
        def echo(text: int) -> str:
            return ""

        return server

    with pytest.raises(AssertionError, match="缺少工具：slow"):
        assert_tools_match(broken, SCHEMA)
