# CLAUDE.md — 合同初审助手（contract-review）

> 每次会话开始必读。本文件只放每次都要遵守的规则，细节见链接文档。
> 冲突时的优先级：本文件 > docs/04-AI长程协作规程.md > docs/TASKS.md 完成标准 > docs/design/ > docs/product/ > 代码现状。

## 1. 这个仓库是什么
为民营集团法务部（及后续一家律所）私有化部署的**合同初审助手**：上传 docx/pdf 合同 → 解析为条款树 → 规则校验 + 清单驱动审查 + 单点审查 Agent → 出处强校验 → 输出带批注的 Word。
包含两个服务：
- `services/contract-review`：API（端口 8101）+ Celery worker，业务主体
- `services/mcp-law-search`：法规检索 MCP Server（端口 8201），可被 Dify 等外部调用方复用
以及四个共享包 `packages/{core,llm,mcp_kit,eval_kit}`（公司交付底座的标准结构，阶段 0 创建）。

## 2. 开工前必做（会话启动仪式，详见规程 §2）
1. `cat CLAUDE.md`，再看 `docs/PROGRESS.md` 的"当前状态"和最近日志。
2. `grep -nE '^\s*- \[( |~|!)\]' docs/TASKS.md | head -20`，按规程 §3 选任务。
3. 只读该任务"参考"指向的文档章节。
4. `git status --short`、`make test-fast`；基线不绿先修基线。

## 3. 文档地图
| 想知道 | 看 |
|---|---|
| 要做什么、给谁用、验收标准 | `docs/product/PRD.md` |
| 系统分层、服务清单、依赖方向 | `docs/01-架构总览.md` |
| 模块设计、流程、Prompt、错误码 | `docs/design/技术设计.md` |
| 表结构、对象存储布局 | `docs/design/数据模型.md` |
| 评测集、指标、阈值、验收用例 | `docs/design/评测与验收.md` |
| 接口（唯一来源） | `contracts/` |
| 代码规范、测试、配置、FakeLLM | `docs/02-工程规范.md` |
| Docker 与一键部署 | `docs/03-部署规范.md` |
| 长程任务怎么推进、何时停 | `docs/04-AI长程协作规程.md` |
| 任务清单 / 进度 / 决策 | `docs/TASKS.md` · `docs/PROGRESS.md` · `docs/adr/` |

## 4. 技术栈（版本见 docs/02-工程规范.md §2）
Python 3.12 · uv workspace · FastAPI · Pydantic v2 · pydantic-settings · SQLAlchemy 2.0 async + Alembic · PostgreSQL 16 + pgvector · Redis 7 · Celery 5 · LangGraph 1.x · MCP Python SDK 2.x · vLLM（OpenAI 兼容） · MinerU（文档解析，独立服务）· python-docx（批注导出）

## 5. 常用命令
```bash
make setup                      # 首次：uv sync + pre-commit
cp .env.example .env            # 首次
make up PROFILE=infra           # 起 PostgreSQL/Redis/MinIO（集成测试前）
make up PROFILE=app             # 起本项目全部服务
make test-fast                  # 单元测试，每次改动后
make test                       # 单元 + 集成（需 infra）
make lint                       # ruff + mypy + import-linter
make contract-test              # 实现 vs contracts/
make eval P=contract-review [SUBSET=xxx]
make logs S=<服务>  /  make down
```

## 6. 目录约定
```
packages/core|llm|mcp_kit|eval_kit/src/adp_*/   共享库（阶段 0）
services/contract-review/src/contract_review/{api,domain,infra,workers,prompts}/
services/mcp-law-search/src/mcp_law_search/
services/*/tests/{unit,integration}/
contracts/contract-review/openapi.yaml         REST 契约（唯一来源）
contracts/mcp-law-search/mcp-law-search.tools.json
evals/registry.yaml  evals/contract-review/    评测集、baseline、样例合同
deploy/docker-compose.yml  deploy/Dockerfile.python  deploy/init/  deploy/seed/
scripts/                                        运维与检查脚本（阶段 0 创建）
web/                                            审查页前端（CR-25 创建）
docs/                                           文档（见 §3）
```
上表之外不要新建顶层目录。

## 7. 必须遵守
- **契约先行**：改 API 或 MCP 工具时先改 `contracts/`，再改代码，`make contract-test` 必须通过。
- **分层**：`domain` 不得 import `fastapi`、`sqlalchemy`、`httpx`、`celery`、`openai`；外部依赖经 `domain` 中的 Protocol 由 `infra` 实现。
- **共享能力只放 packages/**：日志、配置、错误码、DB、存储、认证在 `adp_core`；模型调用在 `adp_llm`；MCP 在 `adp_mcp_kit`；评测在 `adp_eval_kit`。服务里发现缺能力时去 packages 补，禁止在服务内另写一份。
- **配置**：只经 Settings 读取；新增配置同步 `.env.example`。
- **模型**：只经 `adp_llm.Gateway` 和逻辑模型名（`chat-main`、`chat-fast`、`embed`、`rerank`）调用；单元测试只用 FakeLLM。
- **数据库**：表结构只通过 Alembic 迁移变更，且可 downgrade。
- **测试**：新代码必须带测试；修 bug 先写复现测试。
- **日志**：`adp_core.logging.get_logger`，带 trace_id；不得输出合同正文、条款原文、当事人名称与证件号。
- **提交**：一个任务一个 commit，`<type>(<scope>): <任务ID> <摘要>`。

## 8. 禁止事项
- 禁止删除、跳过、放宽已有测试或评测阈值（skip / xfail / 改 baseline 都算）。
- 禁止推翻"已接受"的 ADR；确需推翻时新建"提议"ADR，标【需人工确认】并停下。
- 禁止引入未记录的依赖；新增依赖在 PROGRESS 写明理由。
- 禁止提交密钥、真实客户数据、模型权重。
- 禁止执行 `make nuke`、`docker system prune`、`docker volume rm`、`DROP DATABASE`、`git push --force`。
- 禁止把任何真实合同放进仓库；样例合同必须是虚构的。

## 9. 完成定义（DoD）
完成标准逐条满足并在 PROGRESS 写出证据 + `make lint` 通过 + `make test-fast` 通过 + 涉及接口时 `make contract-test` 通过 + 涉及模型行为时相关评测不低于 baseline + TASKS 状态已更新 + 已 commit。

## 10. 卡住、受限、需要人时
- 同一问题两种思路都失败：回滚到绿的状态，按规程 §6 记录，标 `[!]`，转做其他任务。
- 没有 Docker / GPU：按规程 §8 处理，不要因此停下。
- 遇到【需人工确认】且 PROGRESS"人工决定"区没有记录：停下该任务，继续其他任务。
