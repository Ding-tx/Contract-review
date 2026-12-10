# ADR-0003 可复用的工具能力以独立 MCP Server 提供

- 状态：已接受 · 日期：2026-12-10

## 背景
部分工具能力需要被多个调用方使用（本项目的业务服务、客户的 Dify、公司其他项目的 Agent）。为每个调用方单独做适配成本高。

## 决策
- 可复用的工具能力做成独立的 MCP Server（Streamable HTTP 传输），工具 Schema 先写在 `contracts/<server>/*.tools.json`，再写代码。
- 鉴权：静态 Bearer Token（每个调用方一个），由 `adp_mcp_kit` 统一校验并写审计日志（调用方、工具、耗时、成败，不记参数原文）。
- 服务内部私有函数不做成 MCP，避免过度拆分。

## 后果
- 每个 MCP Server 多一个部署单元，需要健康检查。
- Dify、MCP Inspector 等第三方可直接接入。
