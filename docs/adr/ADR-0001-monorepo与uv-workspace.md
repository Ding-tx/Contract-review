# ADR-0001 采用 monorepo + uv workspace

- 状态：已接受 · 日期：2026-12-10

## 背景
项目包含多个服务（API、worker、MCP Server）和若干共享库。多仓库会导致共享库版本漂移，AI 在跨仓库修改时也难以保证一致性。公司其他项目也会复用同一套共享库结构（packages/core、llm、mcp_kit、eval_kit）。

## 备选方案
| 方案 | 优点 | 缺点 |
|---|---|---|
| 多仓库 + 私有 PyPI | 边界清晰 | 共享库每改一次要发版；AI 看不到全貌 |
| monorepo + Poetry | 成熟 | workspace 支持弱 |
| monorepo + uv workspace | 单一 lock、速度快、原生 workspace | 需熟悉 uv |

## 决策
monorepo + uv workspace，单一 `uv.lock`；用 import-linter 强制依赖方向（配置在根 `pyproject.toml`）。

## 后果
- 依赖统一升级，CI 跑全量测试。
- 每个服务仍可独立构建镜像（`uv sync --package`）。
