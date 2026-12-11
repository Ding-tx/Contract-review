"""工具 Schema 比对（docs/02-工程规范.md §9.2 第 4 条；启动校验与契约测试共用）。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer


def load_tools_schema(path: Path) -> dict[str, Any]:
    """读取 ``contracts/<server>/*.tools.json``。"""
    data: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    return data


def _types(prop: dict[str, Any]) -> set[str]:
    """属性的 JSON 类型集合，兼容 ``type: [..]`` 与 Pydantic 生成的 ``anyOf``。"""
    if "type" in prop:
        t = prop["type"]
        return set(t) if isinstance(t, list) else {t}
    found: set[str] = set()
    for sub in prop.get("anyOf", []) + prop.get("oneOf", []):
        found |= _types(sub)
    return found


def diff_tool_schemas(
    implemented: dict[str, dict[str, Any]], contract: dict[str, Any]
) -> list[str]:
    """比对 实现的 {工具名: inputSchema} 与契约；返回可读的差异列表（空列表表示一致）。

    规则：工具名集合一致；required 集合一致；契约中的每个属性在实现中存在，且类型一致
    （实现可额外允许 ``null``，对应 Python 的可选参数）。
    """
    problems: list[str] = []
    expected = {t["name"]: t["inputSchema"] for t in contract.get("tools", [])}
    for name in sorted(expected.keys() - implemented.keys()):
        problems.append(f"缺少工具：{name}")
    for name in sorted(implemented.keys() - expected.keys()):
        problems.append(f"契约中没有的工具：{name}")
    for name in sorted(expected.keys() & implemented.keys()):
        want, got = expected[name], implemented[name]
        want_req, got_req = set(want.get("required", [])), set(got.get("required", []))
        if want_req != got_req:
            problems.append(
                f"{name}.required 不一致：契约 {sorted(want_req)}，实现 {sorted(got_req)}"
            )
        got_props = got.get("properties", {})
        for prop, spec in want.get("properties", {}).items():
            if prop not in got_props:
                problems.append(f"{name}.{prop} 实现中缺少该参数")
                continue
            want_t, got_t = _types(spec), _types(got_props[prop])
            if not want_t <= got_t or not (got_t - want_t) <= {"null"}:
                problems.append(
                    f"{name}.{prop} 类型不一致：契约 {sorted(want_t)}，实现 {sorted(got_t)}"
                )
        for prop in sorted(got_props.keys() - want.get("properties", {}).keys()):
            problems.append(f"{name}.{prop} 契约中没有该参数")
    return problems


async def implemented_tools(server: MCPServer) -> dict[str, dict[str, Any]]:
    """读取 MCPServer 已注册工具的 inputSchema。"""
    return {t.name: dict(t.input_schema) for t in await server.list_tools()}


def assert_tools_match(server_factory: Callable[[], Any], schema_path: Path) -> None:
    """契约测试用：比对 ``server_factory()`` 与契约，不一致抛 AssertionError。

    ``server_factory()`` 可返回 ``McpApp`` 或 ``MCPServer``。
    """
    target = server_factory()
    server: MCPServer = getattr(target, "server", target)
    problems = diff_tool_schemas(
        asyncio.run(implemented_tools(server)), load_tools_schema(schema_path)
    )
    if problems:
        raise AssertionError("MCP 工具与契约不一致：\n" + "\n".join(f"  - {p}" for p in problems))
