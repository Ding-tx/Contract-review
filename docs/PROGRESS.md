# PROGRESS · 合同初审助手（contract-review）

## 当前状态（每次更新覆盖本节）
- 当前阶段 / 里程碑：阶段 0 / M0.1
- 下一个任务：SK-01
- 阻塞项（[!] 任务及原因）：无
- 待人工验收 / 待验证清单：无
- 评测最新结果：未建立
- 使用中的版本：Prompt classify=v1 checklist_item=v1 agent_system=v1；清单 purchase=2025.06

## 人工决定（只由人填写；AI 遇到【需人工确认】先查这里）
| 日期 | 任务 / 问题 | 决定 |
|---|---|---|
| 2026-12-10 | 前端技术选型（CR-25） | Vite + React + TypeScript，nginx 托管 |
| 2026-12-10 | findings 金标准审核 | 人工并行审核，不阻塞开发；未审核数据单独分组报告 |

---
## 日志（追加，最新在下；格式见 docs/04-AI长程协作规程.md §9）

## 2026-12-11 · SK-01 初始化 workspace 与 git
- 状态：完成
- 改动：`uv.lock`（生成）、`scripts/__init__.py`；范围外：根 `pyproject.toml`、`.pre-commit-config.yaml`（原因见"坑"）
- 验证：
  - `uv sync --all-packages`：Resolved 48 packages，Python 3.12.3 ✅
  - `make lint`：ruff check ✅ / ruff format --check ✅ / skip mypy（尚无代码）/ skip lint-imports（共享包尚未创建）
  - `make test-fast`：无测试，pytest 退出码 5 按 Makefile 视为通过 ✅
  - `uv run pre-commit run --all-files`：全部 Passed ✅
- 完成标准逐条：1 ✅（git 已初始化，首个文档与配置 commit 为 PR #1 的 0e8be57）2 ✅ 3 ✅
- 坑：
  - ruff 0.17 会格式化 Markdown 中的 Python 代码块，`docs/02-工程规范.md`、`docs/design/技术设计.md` 的示意片段被判为未格式化。设计文档 AI 不能实质修改，因此在根 `pyproject.toml` 的 `[tool.ruff]` 加 `extend-exclude = ["*.md"]`。
  - 根 `[tool.mypy]` 启用了 `pydantic.mypy` 插件，pre-commit 的 mypy 钩子在没有 pydantic 时报错，因此把 `pydantic` 加入 dev 依赖组。
  - pytest-asyncio 1.x 对未设置 `asyncio_default_fixture_loop_scope` 告警，在 `[tool.pytest.ini_options]` 设为 `function`。
  - 按 `.pre-commit-config.yaml` 注释执行了 `pre-commit autoupdate`：ruff-pre-commit v0.8.0 → v0.17.7（与 uv.lock 中 ruff 一致）、pre-commit-hooks v5.0.0 → v6.0.0；ruff 钩子 id 由已废弃的 `ruff` 改为 `ruff-check`。
- 新增依赖 / 配置 / 表字段：dev 依赖组新增 `pydantic`（理由：mypy 插件需要）
- 下一步：SK-02
