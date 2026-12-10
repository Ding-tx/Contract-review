# 合同初审助手（contract-review） · vibecoding 工作区

这是一个**可以直接作为仓库根目录**的文档包。解压到空的工作区后，用 AI 编程工具（Claude Code、Codex、Cursor Agent 等）打开即可开始长程开发。

## 快速开始
1. 解压到空目录（压缩包内没有外层文件夹，`CLAUDE.md` 就在根目录）。
2. 人先读一遍 `docs/product/PRD.md` 和 `docs/01-架构总览.md`，不同意的地方先改文档。
3. 在 `docs/PROGRESS.md` 的"人工决定"表里补充你的决定（已预填两条默认决定，可改）。
4. 对 AI 说（复制即用）：

> 先完整阅读 CLAUDE.md 和 docs/04-AI长程协作规程.md，然后按规程的"会话启动仪式"确定当前任务，从 docs/TASKS.md 中第一个可做的任务开始，逐个完成并提交。每完成一个任务就更新 docs/PROGRESS.md。遇到需要人工确认且"人工决定"表中没有记录的事项，记录后跳过，继续做其他任务，直到没有可做的任务为止。

5. 会话中断或上下文被压缩后，重复第 4 步的话即可，AI 会从 PROGRESS 恢复。

## 目录
```
CLAUDE.md / AGENTS.md          AI 每次必读的规则
Makefile / pyproject.toml      统一命令、workspace 与 lint 契约
.env.example                   全部配置项
deploy/                        docker-compose（profiles：infra/app/models/all）、Dockerfile、初始化 SQL、种子数据
contracts/                     OpenAPI 与 MCP 工具 Schema（接口唯一来源）
evals/                         评测集种子、baseline、样例合同说明
docs/
  01-架构总览.md  02-工程规范.md  03-部署规范.md  04-AI长程协作规程.md
  product/PRD.md
  design/技术设计.md  数据模型.md  评测与验收.md
  adr/                         架构决策记录
  TASKS.md  PROGRESS.md        任务清单与进度（长程任务的核心）
```
`packages/`、`services/`、`scripts/`、`web/` 由 AI 按 TASKS 创建。

## 人需要参与的地方
- 金标准意见审核（与开发并行）；法规原文文件（AI 无法联网下载时）；AC1 在 2×4090 上的性能复测；UC9 的 MCP Inspector / Dify 手动验收。
- 每个里程碑结束时 review 并在 PROGRESS"人工决定"表中记录意见。
