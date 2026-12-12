"""实现 vs contracts/ 静态比对（docs/02-工程规范.md §9.2），不需要启动服务。

1. 对每个 ``services/<svc>``：导入 ``<module>.main:create_app``，取 ``app.openapi()``；
2. ``contracts/<svc>/openapi.yaml`` 中每个 path + method 必须在实现中存在；
3. 请求体与 200 响应：契约 required 字段必须出现在实现 schema 中；双方都有的字段类型一致
   （递归比较对象与数组元素）；
4. ``contracts/<svc>/*.tools.json``：调用 ``<module>.main:create_mcp``（返回 McpApp）并用
   ``adp_mcp_kit.testing.assert_tools_match`` 比对。

没有任何服务时输出"无服务"并退出 0；有差异退出 1。
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
METHODS = ("get", "post", "put", "patch", "delete")


def resolve(schema: dict[str, Any] | None, doc: dict[str, Any]) -> dict[str, Any]:
    """展开 ``$ref`` 与 ``allOf``（合并 properties 与 required）。"""
    if not schema:
        return {}
    if "$ref" in schema:
        node: Any = doc
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node.get(part, {})
        return resolve(node, doc)
    if "allOf" in schema:
        merged: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
        for sub in schema["allOf"]:
            r = resolve(sub, doc)
            merged["properties"].update(r.get("properties", {}))
            merged["required"] = sorted(set(merged["required"]) | set(r.get("required", [])))
        return merged
    return schema


def types_of(schema: dict[str, Any], doc: dict[str, Any]) -> set[str]:
    """JSON 类型集合（兼容 ``type: [..]`` 与 anyOf / oneOf）。"""
    s = resolve(schema, doc)
    if "type" in s:
        t = s["type"]
        return set(t) if isinstance(t, list) else {t}
    found: set[str] = set()
    for sub in s.get("anyOf", []) + s.get("oneOf", []):
        found |= types_of(sub, doc)
    if not found and ("properties" in s or "allOf" in schema):
        found.add("object")
    return found


def _object_branch(schema: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    s = resolve(schema, doc)
    for sub in s.get("anyOf", []) + s.get("oneOf", []):
        r = resolve(sub, doc)
        if r.get("properties"):
            return r
    return s


def compare_schema(
    where: str,
    want: dict[str, Any],
    got: dict[str, Any],
    want_doc: dict[str, Any],
    got_doc: dict[str, Any],
    seen: frozenset[str] = frozenset(),
) -> list[str]:
    """契约 required 字段必须在实现中存在且类型一致；对象与数组元素递归比较。

    ``seen`` 记录当前路径上已展开的契约 ``$ref``，自引用的 schema（如条款树）只比较一层。
    """
    problems: list[str] = []
    ref = want.get("$ref") if isinstance(want, dict) else None
    if ref:
        if ref in seen:
            return problems
        seen = seen | {ref}
    w, g = _object_branch(want, want_doc), _object_branch(got, got_doc)
    want_props, got_props = w.get("properties", {}), g.get("properties", {})
    required = set(w.get("required", []))
    for field in sorted(required - got_props.keys()):
        problems.append(f"{where}.{field}：实现中缺少（契约 required）")
    # 契约中声明、实现中也存在的属性（无论是否 required）都比较类型并递归，
    # 这样信封中非 required 的 data 字段内部也能被检查到。
    for field in sorted(want_props.keys() & got_props.keys()):
        wt, gt = types_of(want_props[field], want_doc), types_of(got_props[field], got_doc)
        if wt and gt and not (wt - {"null"}) <= gt:
            problems.append(f"{where}.{field}：类型不一致，契约 {sorted(wt)}，实现 {sorted(gt)}")
            continue
        if "object" in wt:
            problems += compare_schema(
                f"{where}.{field}", want_props[field], got_props[field], want_doc, got_doc, seen
            )
        if "array" in wt:
            wi = resolve(want_props[field], want_doc).get("items", {})
            gi = _object_branch(got_props[field], got_doc).get("items", {})
            if not gi:
                for sub in resolve(got_props[field], got_doc).get("anyOf", []):
                    gi = resolve(sub, got_doc).get("items", gi)
            if wi:
                problems += compare_schema(f"{where}.{field}[]", wi, gi, want_doc, got_doc, seen)
    return problems


def _body_schema(op: dict[str, Any]) -> dict[str, Any] | None:
    content = (op.get("requestBody") or {}).get("content", {})
    return (content.get("application/json") or {}).get("schema")


def _ok_schema(op: dict[str, Any]) -> dict[str, Any] | None:
    resp = (op.get("responses") or {}).get("200") or (op.get("responses") or {}).get(200) or {}
    return ((resp.get("content") or {}).get("application/json") or {}).get("schema")


def diff_openapi(contract: dict[str, Any], impl: dict[str, Any]) -> list[str]:
    """比较契约与实现的 OpenAPI 文档。"""
    problems: list[str] = []
    impl_paths = impl.get("paths", {})
    for path, item in sorted((contract.get("paths") or {}).items()):
        for method in METHODS:
            if method not in item:
                continue
            got_op = (impl_paths.get(path) or {}).get(method)
            where = f"{method.upper()} {path}"
            if got_op is None:
                problems.append(f"{where}：实现中不存在")
                continue
            want_op = item[method]
            for label, getter in (("请求体", _body_schema), ("200 响应", _ok_schema)):
                want_schema = getter(want_op)
                if not want_schema:
                    continue
                got_schema = getter(got_op) or {}
                problems += compare_schema(
                    f"{where} {label}", want_schema, got_schema, contract, impl
                )
    return problems


def service_dirs(root: Path) -> list[Path]:
    """``services/*`` 中有 pyproject.toml 的目录。"""
    return sorted(p for p in (root / "services").glob("*") if (p / "pyproject.toml").is_file())


def check_service(svc_dir: Path, root: Path) -> list[str]:
    """检查一个服务的 REST 与 MCP 契约。"""
    name = svc_dir.name
    module = name.replace("-", "_")
    contract_dir = root / "contracts" / name
    problems: list[str] = []
    main_mod = importlib.import_module(f"{module}.main")
    openapi_file = contract_dir / "openapi.yaml"
    if openapi_file.is_file():
        contract = yaml.safe_load(openapi_file.read_text(encoding="utf-8"))
        impl = main_mod.create_app().openapi()
        problems += [f"[{name}] {p}" for p in diff_openapi(contract, impl)]
    for tools_file in sorted(contract_dir.glob("*.tools.json")):
        from adp_mcp_kit.testing import assert_tools_match

        factory = getattr(main_mod, "create_mcp", None)
        if factory is None:
            problems.append(f"[{name}] 有 {tools_file.name}，但 {module}.main 没有 create_mcp()")
            continue
        try:
            assert_tools_match(factory, tools_file)
        except AssertionError as exc:
            problems.append(f"[{name}] {exc}")
    return problems


def main(argv: list[str] | None = None) -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    services = service_dirs(args.root)
    if not services:
        print("无服务：services/ 下还没有服务，跳过契约测试")
        return 0
    problems: list[str] = []
    for svc in services:
        problems += check_service(svc, args.root)
    if problems:
        print("契约测试未通过：")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"契约测试通过 ✅（{', '.join(s.name for s in services)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
