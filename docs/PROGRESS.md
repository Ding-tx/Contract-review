# PROGRESS · 合同初审助手（contract-review）

## 当前状态（每次更新覆盖本节）
- 当前阶段 / 里程碑：阶段 1 / M4 开发完成：CR-24～CR-26 已完成，待 PR 合并；M4 第一批（CR-20～CR-23）已合并（PR 12）。TASKS 中阶段 1 的任务已全部完成
- 下一个任务：无未完成任务。剩余工作是下方"待验证 / 待人工验收"清单（需要真实模型、GPU 与人工），以及人工决定后的后续任务（回调内网限制、账号管理界面、保留期自动清理）
- 阻塞项（[!] 任务及原因）：无
- 待人工验收 / 待验证清单：
  - 待验证：仓库 Dockerfile 原样构建（云端沙箱拉不到 ghcr.io 的 uv 镜像、访问不了 deb.debian.org，只用临时 Dockerfile 验证过，见 CR-01；main CI 不构建应用镜像）。请在你的机器执行 `make up PROFILE=app` 确认
  - 需要你手动改：已有 `.env` 的机器把 `ADP_SERVICE_NAME=` 这一行的行尾注释删掉（见 CR-01"坑"）
  - 待验证：MinerU real 模式（CR-06）。有 MinerU 服务时核对 `/file_parse` 请求与响应字段，样例存 `services/contract-review/tests/fixtures/mineru/`，记录版本号
  - 待验证：classify 真实模型准确率 ≥ 0.92（CR-10）。配置 `ADP_LLM_ENDPOINTS` 的 chat-fast 后执行 `make eval P=contract-review SUBSET=classify`，结果写本文件
  - 需要你提供：完整法规文本（CR-13）。按 `deploy/seed/law-kb/README.md` 整理为 `laws/<law_id>.md` 后执行 `make seed S=law-kb`；配置 embed（bge-m3）端点后重跑一次生成向量
  - 需要你审定：8 份审查清单（CR-12，`deploy/seed/contract-review/checklists/`）为 AI 起草的开发用版本，每类 5 到 6 项，请法务主管提供或审定正式清单后重新 `make seed S=contract-review`
  - 待验证：法规检索在完整法规库上的 law_search 评测（CR-14）。放入完整法规、配置 embed / rerank 端点并重新导入后执行 `make eval P=contract-review SUBSET=law_search`（需 `CR_MCP_LAW_URL` 指向 mcp-law-search），按真实语料补充难例
  - 待人工验收：UC9 MCP 复用（CR-15）。`make up PROFILE=app` 后用 MCP Inspector（`npx @modelcontextprotocol/inspector`）以 Streamable HTTP 连接 `http://<主机>:8201/mcp`，Header `Authorization: Bearer <MCPLAW_TOKENS 中的一个>`，调 `search_law`（query="违约金过高"），应返回《民法典》第585条
  - 待验证：findings / citation 真实模型评测（CR-19）。配置 `ADP_LLM_ENDPOINTS` 的 chat-main、chat-fast，起 mcp-law-search 并导入法规后执行 `make eval P=contract-review SUBSET=findings` 和 `SUBSET=citation`，结果写本文件；未达 baseline 时拆调优任务 CR-19a…
  - 待验证：审查 workflow 端到端（CR-18）真实模型下的耗时与效果（UC1 / UC7 在真实 worker 上复核：任务执行中 `docker kill` worker 后重启，应从中断节点续跑）
  - 待人工决定（不阻塞）：回调地址是否限制内网（CR-22）。目前 `callback_url` 只校验为 http(s) URL、不跟随重定向，可指向内网地址（SSRF 风险）。可选：加域名 / 网段白名单配置，或只允许公网地址。决定后写入"人工决定"
  - 待人工验收：UC10 日志脱敏（CR-23）在真实容器上复核。`make up PROFILE=app` 跑完 UC1 后执行 `docker compose logs`，确认不含合同正文中任意连续 20 字（自动化测试已覆盖 API 与 worker 进程内日志）
  - 待人工验收：AC1 性能（CR-24）。在 2×4090 + Qwen3-32B AWQ 环境 `make up PROFILE=app` 后执行 `uv run python scripts/perf_contract.py --password <管理员密码>`（5 个 20 页任务并发），P95 ≤ 300 秒为通过，结果与 GPU 型号写本文件
  - 待人工验收：审查页（CR-25）。`make up PROFILE=app` 后浏览器打开 `http://<主机>:8180`，用管理员账号登录，上传样例合同走一遍：列表状态刷新、左右联动、采纳 / 驳回 / 修改、下载批注版
  - 人工事项（并行，不阻塞）：审核 `evals/contract-review/findings.jsonl` 的 67 条 AI 起草金标准，审核通过的记录把 `reviewed` 改为 `true`（生成器重新生成时会保留）
- 评测最新结果：segmentation.f1 = 1.000（24 份，2026-12-12，≥ 0.95 ✅）；law_search recall@5 = 0.975、mrr@10 = 0.828（40 条，开发语料，2026-12-12 ✅）；classify 待模型端点；findings / citation 已接入（CR-19），待模型端点
- 使用中的版本：Prompt classify=v1 checklist_item=v1 agent_system=v1；清单 8 类均为 2025.06（purchase 原 5 项 + AI 起草）

## 人工决定（只由人填写；AI 遇到【需人工确认】先查这里）
| 日期 | 任务 / 问题 | 决定 |
|---|---|---|
| 2026-12-10 | 前端技术选型（CR-25） | Vite + React + TypeScript，nginx 托管 |
| 2026-12-10 | findings 金标准审核 | 人工并行审核，不阻塞开发；未审核数据单独分组报告 |
| 2026-12-11 | MinIO 镜像来源（SK-13） | 用户决定"换一个仍在维护的 MinIO 镜像源"；AI 选定社区维护的 fork `pgsty/minio`，固定标签 `RELEASE.2026-08-04T00-00-00Z`，minio-init 复用该镜像内的 mc（AI 代为记录） |
| 2026-12-11 | 未知异常 / readyz 失败的错误码（SK-06） | 采纳 10000 服务内部错误，补入工程规范 §6（用户在项目 thread 的决策卡上选择，AI 代为记录） |
| 2026-12-11 | mcp-law-search 工具实现前的契约测试（CR-01） | 注册与契约签名一致的占位工具，调用返回 10010，契约测试保持严格；CR-15 替换为真实实现（用户在决策卡上选择，AI 代为记录） |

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

## 2026-12-11 · SK-02 创建共享包骨架
- 状态：完成
- 改动：`packages/{core,llm,mcp_kit,eval_kit}/`（各含 `pyproject.toml`、`src/<导入名>/__init__.py`、`src/<导入名>/py.typed`、`tests/unit/test_import.py`）；`uv.lock`；范围外：根 `pyproject.toml`（原因见"坑"）
- 包间依赖按 docs/01-架构总览.md §3：adp-core 无内部依赖；adp-llm、adp-mcp-kit → adp-core；adp-eval-kit → adp-core、adp-llm（均为 `{ workspace = true }`）。骨架阶段不引入第三方运行时依赖。
- 验证：
  - `make lint`：ruff check ✅ / ruff format ✅ / mypy `Success: no issues found in 8 source files` / lint-imports `共享包分层：core 最底层 KEPT`，`Contracts: 1 kept, 0 broken.`
  - `make test-fast`：4 passed
  - 契约反向验证：临时新建 `packages/core/src/adp_core/_violation.py`（内容 `import adp_llm`），`uv run lint-imports` 输出 `共享包分层：core 最底层 BROKEN`、`adp_core is not allowed to import adp_llm: adp_core._violation -> adp_llm (l.1)`，退出码 1；删除该文件后恢复 `1 kept, 0 broken`。
- 完成标准逐条：1 ✅ 2 ✅ 3 ✅
- 坑（均改根 `pyproject.toml`）：
  - RUF001/002/003 把中文全角标点（：（），；）判为易混淆字符，全仓中文 docstring 都会触发；在 `[tool.ruff.lint]` 加 `allowed-confusables`。
  - 四个包都有 `tests/unit/test_import.py`，pytest 默认 prepend 模式模块名冲突；`addopts` 增加 `--import-mode=importlib`。
  - mypy 同样报 `Duplicate module named "test_import"`；加 `explicit_package_bases = true`，并把各包 `src` 目录列入 `mypy_path`（使源码模块名仍为导入名），tests 放宽规则的 override 改为 `["tests.*", "*.tests.*"]`（已用临时的无注解测试函数确认 override 生效）。**后续新增服务（CR-01）时需把 `services/<svc>/src` 追加到 `mypy_path`。**
- 新增依赖 / 配置 / 表字段：无第三方依赖；新增 4 个 workspace 包
- 下一步：SK-03

## 2026-12-11 · SK-03 回填版本表
- 状态：完成（M0.1 里程碑结束）
- 改动：`docs/02-工程规范.md` §2 "锁定版本"列，并加一行说明回填口径
- 验证：
  - 逐项对照 `uv.lock`：ruff 0.17.7、mypy 2.4.1、pytest 9.2.0、pytest-asyncio 1.5.0、httpx 0.29.0、pydantic 2.14.4，`requires-python = "==3.12.*"`（本机解释器 3.12.3）
  - 尚未进入 lock 的组件（FastAPI、pydantic-settings、SQLAlchemy/Alembic、Celery、LangGraph、mcp、structlog、Langfuse）标"待引入（首次引入的任务号）"；PostgreSQL / Redis 为镜像版本，不进 lock，留 SK-13 核对
  - 里程碑结束执行 `make test`：4 passed，coverage TOTAL 100%（无集成测试）
  - `make lint` ✅、`make test-fast` 4 passed
- 完成标准逐条：1 ✅（lock 中已有的组件全部一致；未引入的组件需在后续任务 `uv add` 后回填，各任务完成时顺带更新本表）
- 坑：mypy 已到 2.x 主版本线，表中版本线写的是"最新稳定版"，不涉及 ADR
- 新增依赖 / 配置 / 表字段：无
- 下一步：SK-04

## 2026-12-11 · SK-04 Settings
- 状态：完成
- 改动：`packages/core/src/adp_core/settings.py`、`scripts/check_env_example.py`、`scripts/check_env.py`；测试 `packages/core/tests/unit/{test_settings.py,test_env_scripts.py}`；`packages/core/pyproject.toml`、`uv.lock`；`docs/02-工程规范.md` §2 版本表
- 设计要点：
  - `BaseServiceSettings` 公共字段与 `.env.example` 一一对应（`ENV`、`ADP_*`、`LANGFUSE_*`），每个字段都显式声明环境变量名（validation_alias），所以子类 `env_prefix="CR_"` 只作用于子类新增字段（单测 `test_subclass_prefix_only_affects_own_fields`）。
  - 密钥类字段用 `SecretStr`；`ADP_LLM_ENDPOINTS` 解析为 `dict[str, LLMEndpoint]`。
  - 检查逻辑放在 `adp_core.settings`（`missing_from_env_example`、`insecure_prod_values`、`read_env_file`），脚本只是 CLI 薄壳；`check_env_example.py` 会导入 `services/*/src/*/settings.py` 以发现服务 Settings。
  - `check_env.py` 与 docker compose 一致：同名 shell 环境变量优先于 `.env`；占位判断为"值中包含 change-me"（连接串里的密码也会被拦截）。
- 验证：
  - `make lint` ✅（mypy 11 个文件无问题，lint-imports KEPT）
  - `make test-fast`：17 passed
  - `uv run python scripts/check_env_example.py`：`.env.example 覆盖全部 Settings 字段 ✅`
- 完成标准逐条：1 ✅ 2 ✅（`test_missing_from_env_example_reports_subclass_field`、`test_check_env_example_detects_missing`）3 ✅（`test_check_env_rejects_placeholder_in_prod` 断言退出码 1）
- 坑：先写了实现再补测试，未严格按"先失败后通过"顺序；测试覆盖了全部完成标准。
- 新增依赖 / 配置 / 表字段：adp-core 新增 `pydantic-settings`（Settings 基类，规范指定）、`python-dotenv`（解析 `.env` / `.env.example`，pydantic-settings 本身也依赖它，这里显式声明）；无新增环境变量
- 下一步：SK-05

## 2026-12-11 · SK-05 日志与 trace
- 状态：完成
- 改动：`packages/core/src/adp_core/logging.py`、`packages/core/src/adp_core/fastapi/{__init__.py,middleware.py}`；测试 `test_logging.py`、`test_trace_middleware.py`；`packages/core/pyproject.toml`、`uv.lock`；范围外：根 `pyproject.toml`（tests 的 ruff per-file-ignores 增加 S105/S106，测试里的假口令会触发"硬编码密码"告警，SK-08 认证测试同样需要）；`docs/02-工程规范.md` 版本表
- 设计要点：
  - `configure_logging(service, level, stream)` 配置 structlog：JSON 单行（`ensure_ascii=False`），字段 `ts`（ISO UTC）、`level`、`service`、`trace_id`、`event`，`get_logger(__name__)` 额外带 `logger`。
  - trace_id 存在 contextvar（`get_trace_id` / `set_trace_id` / `reset_trace_id`），Celery、MCP 透传在 CR-05 / SK-10 中复用这些函数。
  - 脱敏 processor 对 `phone、id_card、content、text、password、token、sql_result` 掩码为 `***`，大小写不敏感，递归处理嵌套 dict / list。
  - `TraceMiddleware` 是纯 ASGI 中间件：合法的 `X-Trace-Id`（`[A-Za-z0-9._-]{1,64}`）透传，否则生成 32 位十六进制；写回响应头，并放入 `request.state.trace_id`。
- 验证：
  - `make lint` ✅（mypy 16 个文件无问题）
  - `make test-fast`：25 passed（新增 8 个：必带字段、脱敏含嵌套、级别过滤、中文不转义、生成 / 透传 / 拒绝非法 trace_id、请求内日志带 trace_id）
- 完成标准逐条：JSON 必带字段 ✅ · 中间件生成或透传 ✅ · 脱敏对规定键生效（断言输出）✅
- 坑：Starlette 1.10 的 TestClient 对 httpx 给出 DeprecationWarning（建议 httpx2），只影响测试输出，暂不处理。
- 新增依赖 / 配置 / 表字段：adp-core 新增 `structlog`（规范指定日志库）、`fastapi`（中间件与 SK-06 基础 app，规范指定）
- 下一步：SK-06

## 2026-12-11 · SK-06 错误码、响应包络、基础 app
- 状态：完成（含一项【需人工确认】，不阻塞，见"坑"）
- 改动：`packages/core/src/adp_core/errors.py`、`packages/core/src/adp_core/fastapi/{handlers.py,app.py,middleware.py,__init__.py}`；测试 `test_errors_and_app.py`
- 设计要点：
  - `AppError(code, message=None, http_status=None, data=None)`，缺省值取注册表；1xxxx / 2xxxx 内置，服务用 `register_error_codes({30001: (400, "...")})` 注册业务码（重复注册相同定义幂等，冲突报错）。
  - 处理器：AppError → 包络；参数校验 → 400 + 10001（message 列出字段路径）；HTTP 异常按状态映射（404→10004 等）；未知异常 → 500 + 10000，响应不含异常信息与堆栈，堆栈只进日志。
  - `create_base_app(title, version, readiness_checks=[ReadinessCheck(name, check, timeout_s)])`：/healthz 不查依赖；/readyz 并发执行检查，失败或超时返回 503 并在 `data.failed` / `data.checks` 列出（失败原因只写异常类型，避免连接串等泄露）。
- 验证：
  - `make lint` ✅（mypy 20 个文件无问题）
  - `make test-fast`：35 passed（新增 10 个）
- 完成标准逐条：1 ✅（`test_app_error_10004_maps_to_404_envelope`、`test_unknown_exception_returns_500_without_stack`）2 ✅（`test_readyz_all_pass`、`test_readyz_lists_failed_checks_with_503`）
- 坑：
  - Starlette 把 `Exception` 处理器放在最外层 ServerErrorMiddleware，位于 TraceMiddleware 之外，500 响应拿不到 `X-Trace-Id`（测试先失败暴露）。新增纯 ASGI 的 `UnhandledErrorMiddleware` 放在 TraceMiddleware 内侧处理未知异常，原处理器保留作兜底。
  - 【需人工确认】工程规范 §6 没有"未知异常 / 依赖不可用"的错误码。目前用 `10000 服务内部错误`（未知异常的 500 响应和 /readyz 的 503 响应都用它）。选项：A. 采用 10000 并补进 §6 错误码表（推荐，1xxxx 通用段内、不与已定义冲突）；B. 指定其他码。人工决定后更新 `docs/02-工程规范.md` §6。
- 新增依赖 / 配置 / 表字段：无
- 下一步：SK-07

## 2026-12-11 · SK-07 数据库、对象存储
- 状态：完成（MinIO 集成待验，见"坑"）
- 改动：`packages/core/src/adp_core/{db.py,storage.py,testing.py}`；测试 `tests/unit/test_db_storage.py`、`tests/integration/test_db_storage_integration.py`；`packages/core/pyproject.toml`、`uv.lock`；`docs/02-工程规范.md` 版本表
- 设计要点：
  - `db.py`：`create_engine`（async，pool_pre_ping）、`create_session_factory`、`make_session_dependency`（FastAPI 依赖，异常回滚，提交由业务显式调用）、`schema_metadata(schema)`（带约束命名规则，保证迁移可 downgrade）、`db_readiness_check(engine)`。
  - `storage.py`：`Storage` Protocol（put / get / presign / delete），`InMemoryStorage`（单测），`S3Storage`（aiobotocore，path-style，兼容 MinIO），`storage_readiness_check`；对象不存在抛 `ObjectNotFoundError`（10004，响应不含 key）。
  - `testing.py`：`make_test_engine()`（连 `ADP_TEST_DATABASE_URL`）、`make_test_s3_storage()`，并重导出 `InMemoryStorage`。
- 验证：
  - `make lint` ✅（mypy 25 个文件无问题）；`make test-fast`：40 passed
  - 本机启动 dockerd 后 `docker compose --profile infra up -d postgres redis`（两者 healthy），`uv run pytest -m integration packages/core/tests/integration`：`test_create_table_write_and_read_in_adp_test` 通过（在 `adp_test` 库建 schema、建表、写入"甲""乙"、读回一致，结束后删除 schema）
  - S3Storage 用临时启动的 moto S3 模拟服务（`uvx --from 'moto[server]' moto_server -p 9000`，不进依赖）验证：`test_s3_storage_roundtrip_on_minio` 通过（put / get / presign / delete / 删除后 404）
- 完成标准逐条：1 ✅ 2 ✅ 3 ✅（PG 集成测试实测通过）
- 坑：
  - 完成标准 1 写的是"按 schema 的 DeclarativeBase 工厂"。动态 `type()` 生成的基类 mypy 不认（`Invalid base class`），改为 `schema_metadata(schema)` + 服务里写 `class Base(DeclarativeBase): metadata = schema_metadata("contract_review")`，每个 schema 仍有独立的 metadata / registry，效果相同。
  - SQLAlchemy 最新已是 2.1.x，版本基线写 2.0.x，因此约束为 `>=2.0,<2.1`（锁定 2.0.59）。
  - **Docker Hub 上已拉不到 `minio/minio` 和 `minio/mc`**（`pull access denied`），compose 的 minio、minio-init 服务目前无法启动；`pgvector/pgvector:pg16`、`redis:7-alpine` 正常。这影响 SK-13，已写入待验证清单，SK-13 时需要人决定镜像来源。
- 新增依赖 / 配置 / 表字段：adp-core 新增 `sqlalchemy[asyncio]`（规范指定）、`asyncpg`（规范指定异步驱动）、`aiobotocore`（S3 / MinIO 异步客户端，支持 presign，无需额外服务端 SDK）
- 下一步：SK-08

## 2026-12-11 · SK-08 认证
- 状态：完成（M0.2 里程碑结束）
- 改动：`packages/core/src/adp_core/auth/{__init__.py,models.py,security.py,store.py,deps.py,router.py}`；测试 `tests/unit/test_auth.py`、`tests/integration/test_auth_integration.py`；`packages/core/pyproject.toml`、`uv.lock`
- 设计要点：
  - 模型：`auth.users` 按工程规范 §7 字段；迁移辅助 `create_auth_tables(op.get_bind())` / `drop_auth_tables(...)`（checkfirst，供 CR-02 的 Alembic 迁移调用）。
  - 安全：argon2id 哈希；JWT HS256，载荷 `sub`、`tenant_id`、`role`、`iat`、`exp`，解码时强制要求 exp / sub / tenant_id / role。
  - 路由：`make_auth_router(user_store)` 提供 `POST /api/v1/auth/login`，返回 `{access_token, expires_in, role}`（与 contracts 一致）；用户不存在、停用、密码错误统一返回 401 + 10002"用户名或密码错误"。`install_auth(app, settings, user_store)` 写入 JWT 配置并挂载路由。
  - 用户查询抽象为 `UserStore` Protocol，`SqlUserStore(session)` 为 PG 实现，单测用内存实现。
  - 依赖：`require_role(*roles)`（无 token / 过期 / 伪造 → 10002，角色不足 → 10003）；`require_service_token(env_name)` 读取逗号分隔 token（经 pydantic-settings 读取，不直接用 os.getenv），常量时间比较，调用方 `role="service"`。
  - `ensure_bootstrap_admin(session, settings)` 幂等，返回是否新建。
- 验证：
  - `make lint` ✅（mypy 33 个文件无问题，lint-imports KEPT）
  - `make test-fast`：50 passed（新增 10 个：正确登录含 JWT 载荷、错误密码 / 不存在 / 停用、过期 token、缺失与伪造 token、角色不足 403、必需 claims、服务 token）
  - 集成（PG 实测）：`test_bootstrap_admin_idempotent_and_login` 通过（建表两次不报错、bootstrap 第一次 True 第二次 False 且只有 1 行、真实库登录成功 / 错误密码 401）
  - 里程碑结束 `make test`（postgres、redis 容器 + moto 代替 MinIO，`ADP_TEST_S3_ENDPOINT=http://localhost:9000`）：53 passed，覆盖率 TOTAL 99%
- 完成标准逐条：1 ✅ 2 ✅ 3 ✅ 4 ✅
- 坑：`router.py` 不能用 `from __future__ import annotations`，否则 `Annotated[UserStore, Depends(user_store)]` 被字符串化，FastAPI 解析不到局部变量 `user_store`，把它当成 query 参数（单测先失败暴露，返回 400 `query.store`）。
- 新增依赖 / 配置 / 表字段：adp-core 新增 `argon2-cffi`（规范指定 argon2）、`pyjwt`（JWT HS256）；表 `auth.users`（规范 §7 已定义，由 CR-02 迁移创建）
- 下一步：SK-09（M0.3 adp_llm）

## 2026-12-11 · SK-08 补审（已合并的 adp_core，PR #3）
- 状态：完成
- 范围：人工逐文件审读 `adp_core` 的 auth、logging、fastapi、db、storage、settings，重点看认证与安全。
- 发现并修复（均先写复现测试，确认失败后修复）：
  1. 登录时用户不存在会跳过 argon2 校验，响应明显更快，可据此枚举用户名 → 用户不存在时对固定的假哈希做一次校验（`test_unknown_user_still_runs_password_verification`）。
  2. 登录请求未限制长度，超长口令会让 argon2 消耗大量 CPU → `username` / `password` 限 1–1024 字符，超长返回 400 + 10001（`test_overlong_credentials_rejected_before_hashing`）。契约只规定 required 与类型，不受影响。
  3. 多个 migrate 进程并发执行 `ensure_bootstrap_admin` 时，后提交者因唯一约束抛 IntegrityError → 捕获后回滚并返回 False（集成测试 `test_concurrent_bootstrap_creates_single_admin`，4 个并发，结果恰好一个 True、表中 1 行）。
- 审过未改：JWT 固定 HS256 且强制 exp / sub / tenant_id / role；服务 token 常量时间比较、空列表全部拒绝；脱敏递归嵌套结构；500 响应不含异常信息；readyz 失败原因只写异常类型。
- 验证：`make lint` ✅；`make test-fast` 52 passed；auth / DB 集成测试 3 passed
- 新增依赖 / 配置 / 表字段：无

## 2026-12-11 · SK-09 模型网关与 FakeLLM
- 状态：完成
- 改动：`packages/llm/src/adp_llm/{gateway.py,fake.py,prompts.py,tokens.py,__init__.py}`；测试 `packages/llm/tests/unit/{test_gateway.py,test_fake.py,test_prompts.py}`、fixture `packages/llm/tests/fixtures/llm/demo.yaml`；`packages/llm/pyproject.toml`、`uv.lock`；范围外：`adp_core/settings.py` 新增 `env_value(name)`，`adp_core/auth/deps.py` 改用它（原因见设计要点）；根 `pyproject.toml` dev 组加 `types-PyYAML`；`docs/02-工程规范.md` 版本表
- 设计要点：
  - `Gateway(settings, backend=None)`：`chat(model, messages, tools=None, response_model=None)`、`embed(texts)`、`rerank(query, docs)`。逻辑名经 `ADP_LLM_ENDPOINTS` 映射；`asyncio.Semaphore(ADP_LLM_MAX_CONCURRENCY)` 限并发；`asyncio.wait_for(ADP_LLM_TIMEOUT_S)` 超时抛 20001；结构化输出用 `response_format=json_schema`，Pydantic 校验失败把错误回喂重试 1 次，仍失败抛 20002；按逻辑名累计 token（`gw.usage`）；日志只记模型名、耗时、token，不记内容。
  - 协议实现抽象为 `LLMBackend`：`OpenAIBackend`（openai SDK 调 chat / embeddings；rerank 用 httpx 调 vLLM / Jina 风格 `POST {base_url}/rerank`；超时→20001、上下文超长→20003、其他→20004、工具参数非法 JSON→20002）和 `FakeLLM`。FakeLLM 走同一个 Gateway，所以超时、重试、并发逻辑都能用 FakeLLM 单测。
  - FakeLLM 实现 §9.1 fixture（model / contains 匹配最后一条 user 消息，content 或 tool_calls，未命中抛 `FakeLLMNoMatchError`），记录 `fake.calls`；另提供确定性伪向量和字符覆盖率 rerank。
  - `PromptRegistry(package).render(name, version="v1", **vars)`：读 `<package>/prompts/<name>.<version>.jinja2`，StrictUndefined，去掉文件头注释行的换行；`versions(name)` 按数字排序。
  - Langfuse：只有 `LANGFUSE_ENABLED=true` 时才 `importlib.import_module("langfuse")`；上报失败只告警。langfuse 作为 adp-llm 的可选 extra（`adp-llm[langfuse]`），需要上报的服务在自己的依赖里声明该 extra。
  - `api_key_env` 指向的变量要在运行时按名字读取，为遵守"配置只经 Settings 读取"，在 adp_core 增加 `env_value(name)`（内部用 pydantic-settings），服务 token 也改用它，去掉 auth 里的重复实现。
- 验证：
  - `make lint` ✅（mypy 40 个文件无问题）
  - `make test-fast`：74 passed（adp_llm 新增 21 个）
- 完成标准逐条：1 ✅ 2 ✅（`test_logical_name_mapped_to_endpoint`、`test_timeout_raises_20001`、`test_structured_output_retries_once_with_error_feedback`、`test_structured_output_fails_twice_raises_20002`、`test_concurrency_limited`）3 ✅ 4 ✅ 5 ✅（`test_langfuse_not_imported_when_disabled`、`test_langfuse_reports_when_enabled`）
- 坑：
  - openai SDK 3.x 底层已换成 httpx2，`AsyncOpenAI(http_client=...)` 要求 httpx2 客户端；测试注入 MockTransport 时 chat / embed 用 httpx2，rerank 用 httpx。
  - `api_key_env` 指向的变量为空时 openai SDK 直接报"Missing credentials"，被映射成 20004（测试暴露）；改为空时用占位 key `EMPTY`（vLLM 默认不校验）。
- 新增依赖 / 配置 / 表字段：adp-llm 新增 `openai`（OpenAI 兼容协议，ADR-0002）、`httpx`（rerank）、`jinja2`（Prompt 模板，规范指定）、`pyyaml`（FakeLLM fixture），可选 extra `langfuse>=3,<4`；dev 组新增 `types-PyYAML`（mypy 存根）
- 下一步：SK-10

## 2026-12-11 · SK-05 修复：模块级 logger 不跟随 configure_logging
- 状态：完成
- 现象：写 SK-10 审计日志测试时发现，模块顶部的 `_log = get_logger(__name__)` 在 `configure_logging()` 之前创建，之后的配置对它不生效（输出走 structlog 默认格式，缺 service / JSON）。原因是 `get_logger` 里调用了 `.bind(logger=name)`，导入时就按默认配置生成了 logger。生产中所有模块级 logger 都会受影响。
- 修复：`get_logger` 改为 `structlog.get_logger(logger_name=name)` 保持惰性代理，由 processor 改名输出为 `logger` 字段（直接用 `logger=` 会与 `structlog.wrap_logger` 参数冲突）。
- 验证：复现测试 `test_module_level_logger_created_before_configure_uses_new_config` 修复前失败、修复后通过；`make test-fast` 全绿
- 新增依赖 / 配置 / 表字段：无

## 2026-12-11 · SK-10 MCP 工具包
- 状态：完成
- 改动：`packages/mcp_kit/src/adp_mcp_kit/{server.py,client.py,auth.py,audit.py,testing.py,__init__.py}`；测试 `packages/mcp_kit/tests/unit/{test_schema_diff.py,test_server_client.py}`、fixture `tests/fixtures/demo.tools.json`；`packages/mcp_kit/pyproject.toml`、`uv.lock`；`docs/02-工程规范.md` 版本表
- 设计要点：
  - `create_mcp_app(name, tools_schema_path, strict=True, tokens_env=...)` 返回 `McpApp`：`@mcp.tool()` 注册工具；`mcp.lifespan()` 放进宿主 FastAPI 的 lifespan，启动时比对已注册工具与 `contracts/*.tools.json`（strict 不一致抛 `ToolSchemaMismatchError`，`strict=False` 只告警），并运行 Streamable HTTP 会话管理器；`app.mount("/", mcp)` 放在其他路由之后，端点 `/mcp`。传输使用 stateless + JSON 响应，便于多副本。
  - 鉴权：`BearerAuthMiddleware`，token 来自 `tokens_env`（逗号分隔，经 `env_value` 读取），常量时间比较，失败 401。容器内 Host 头是服务名，关闭 SDK 的 DNS rebinding 校验（靠 token 鉴权）。
  - 审计：`AuditMiddleware`（SDK 的 ServerMiddleware）对 `tools/call` 记 `mcp_tool_call`：caller（token 的 sha256 前 8 位，不记 token）、tool、ok、error_type、duration_ms，不记参数；同时把 `_meta.trace_id` 设为当前 trace_id。
  - `McpClient(url, token, timeout_s).call(tool, args)`：Bearer 头、`_meta.trace_id` 透传、整体超时抛 `McpTimeoutError`；工具 isError / 连接失败抛 `McpCallError`；返回 structuredContent 或解析文本 JSON。
  - `assert_tools_match(server_factory, schema_path)` 与启动校验共用 `diff_tool_schemas`：比对工具名、required、属性类型（实现可额外允许 null，对应 Python 可选参数）。
- 验证：
  - `make lint` ✅（mypy 47 个文件无问题，lint-imports KEPT）
  - `make test-fast`：87 passed（adp_mcp_kit 新增 12 个：端到端调用 + trace 透传 + 审计字段且不含参数与 token、无 token / 错误 token 401、工具报错、客户端超时、strict 启动失败、非 strict 告警、Schema 差异各类情况）
- 完成标准逐条：1 ✅ 2 ✅ 3 ✅ 4 ✅
- 坑：
  - MCP SDK 最新为 2.3.x，版本基线是 2.0.x，因此约束 `>=2.0,<2.1`（锁定 2.0.1）。SDK 2.x 已把 FastMCP 更名为 `mcp.server.mcpserver.MCPServer`，客户端为 `mcp.client.Client`，HTTP 层基于 httpx2。
  - `RequestParamsMeta` 是允许额外键的 TypedDict（PEP 728），mypy 还不支持，传 `trace_id` 时用 cast。
  - 写审计测试时发现 SK-05 的模块级 logger 问题，已单独修复（见上一节）。
- 新增依赖 / 配置 / 表字段：adp-mcp-kit 新增 `mcp>=2.0,<2.1`（规范指定）、`httpx2`（MCP SDK 客户端要求的 HTTP 库，McpClient 需要构造带鉴权头的客户端）
- 下一步：SK-11

## 2026-12-11 · M0.3 开 PR 前代码审核（SK-09、SK-10）
- 状态：完成
- 范围：逐文件审读 `adp_llm`（gateway / fake / prompts / tokens）与 `adp_mcp_kit`（server / client / auth / audit / testing），关注正确性、安全、性能。
- 发现并修复（先写测试确认失败）：
  1. `McpApp.tokens()` 每个 HTTP 请求都经 pydantic-settings 重新读取环境与 `.env` → 首次读取后缓存（`test_tokens_read_once_not_per_request`）。代价：修改 token 需重启服务，已写入 docstring。
  2. `OpenAIBackend` 每次调用都重新读取 `api_key_env` → 按变量名缓存（`test_api_key_resolved_once_per_endpoint`）。
- 审过未改、在 PR 中提示：Langfuse 开启时会把完整 messages（含合同条款）上报到 Langfuse，部署规范中它是自建服务且默认关闭；`McpClient` 每次调用新建连接，量大时再考虑复用。
- 验证：`make lint` ✅；`make test-fast` 89 passed；PG 集成测试 3 passed

## 2026-12-11 · SK-11 评测运行器
- 状态：完成
- 改动：`packages/eval_kit/src/adp_eval_kit/{dataset.py,registry.py,runner.py,metrics.py,report.py,cli.py,__init__.py}`；测试 `packages/eval_kit/tests/unit/test_eval_kit.py`；`packages/eval_kit/pyproject.toml`、`uv.lock`
- 设计要点：
  - `register(project, subsets=[Subset(name, dataset, target, metrics, group_by)])`，`load_project` 按 `evals/registry.yaml` 导入服务的评测模块。
  - 指标为 `Metric(name, fn, higher_is_better)`，`fn(results) -> {键: 值}`，键加子集前缀；内置通用指标 `accuracy`、`recall_at_k`、`mrr_at_k`、`p95_seconds`；findings 召回率等项目指标由服务的 `evals.py` 定义。
  - 运行：asyncio 并发（`--concurrency`）、`--limit N` 冒烟、target 同步 / 异步皆可；单个样例异常记入失败列表不中断评测（该样例在 accuracy 等指标中算错）。
  - 分组：按 `group_by` 字段（列表字段每个值一组，如 tags）分别计算全部指标，键为 `<subset>.<metric>.<group>`。
  - 报告：`reports/<项目>/<时间戳>.{json,md}`；baseline 比较：键以 `_max` 结尾或指标声明越低越好时阈值为上限，其余为下限；只比较本次运行过的子集，运行过但缺少指标视为失败。
  - 退出码：0 达标、1 低于 baseline、2 配置错误。
- 验证：
  - `make lint` ✅（mypy 54 个文件无问题）
  - `make test-fast`：98 passed（新增 10 个：达标出报告含分组、低于阈值（含分组阈值）退出 1、上限键、越低越好指标、缺失指标、limit 与并发、样例异常不中断、配置错误退出 2、检索指标与分位数）
  - `make eval P=contract-review`：输出"无法导入评测模块 contract_review.evals"，退出码 2（服务尚未创建，CR 阶段注册后可运行）
- 完成标准逐条：读取 registry ✅ · 指定项目 / 子集 ✅ · group_by 分组 ✅ · json + md ✅ · baseline 比较与退出码 ✅ · 并发与 `--limit` ✅
- 坑：baseline 中 `perf.p95_seconds_20pages` 没有 `_max` 后缀但越低越好，因此比较方向由产出该键的指标声明（`higher_is_better=False`），不靠键名猜。
- 新增依赖 / 配置 / 表字段：adp-eval-kit 新增 `pyyaml`（读取 registry.yaml）
- 下一步：SK-12

## 2026-12-11 · SK-12 运维脚本
- 状态：完成
- 改动：`scripts/{wait_healthy.py,seed.py,contract_test.py,check_compose.py}`；测试 `packages/core/tests/unit/test_ops_scripts.py`（与 SK-04 的脚本测试放在一起，测试目录只有 packages / services）
- 设计要点：
  - `wait_healthy.py --profile P --timeout 300`：用 `docker compose config --format json` 取 profile 内服务，`ps -a --format json` 轮询；长期服务要 healthy（无 healthcheck 要 running），一次性服务（restart "no" 且无 healthcheck）要退出码 0；一次性服务非 0 或长期服务退出立即失败；超时打印未就绪服务最后 50 行日志，退出 1。
  - `seed.py <svc>`：加载 `deploy/seed/<svc>/seed.py` 的 `main()`（同步或 async，返回非 0 整数视为失败），没有入口时提示并退出 1。
  - `contract_test.py`：按工程规范 §9.2 比对 `<module>.main:create_app().openapi()` 与 `contracts/<svc>/openapi.yaml`（展开 `$ref` / `allOf`，兼容 Pydantic 的 anyOf）；契约 required 字段必须存在，双方都有的字段比较类型并递归对象与数组元素；`*.tools.json` 约定调用 `<module>.main:create_mcp()` 后用 `assert_tools_match` 比对。没有服务时输出"无服务"退出 0。
  - `check_compose.py`：自建服务（有 build）必须非 root（compose `user` 或 Dockerfile 最后的 `USER`），长期服务必须有 healthcheck。
- 验证：
  - `make lint` ✅；`uv run mypy scripts`：7 个文件无问题（Makefile 的 mypy 不含 scripts，手动检查）
  - `make test-fast`：110 passed（新增 12 个）
  - `make contract-test`：`无服务：services/ 下还没有服务，跳过契约测试`，退出 0
  - `uv run python scripts/check_compose.py`：`compose 检查通过 ✅`
- 完成标准逐条：1 ✅（真实 compose 验证见 SK-13）2 ✅ 3 ✅ 4 ✅
- 坑：契约信封里的 `data` 不在 required 中，只检查 required 会漏掉 data 内部的字段；改为"required 必须存在 + 双方都有的字段递归比较"（测试先失败暴露）。
- 新增依赖 / 配置 / 表字段：无（脚本使用已有的 pyyaml）
- 下一步：SK-13

## 2026-12-11 · SK-13 infra 一键启动
- 状态：完成（§8 第 5 条待 CR-01 验证）
- 改动：`deploy/docker-compose.yml`（只改 infra 段：minio / minio-init 镜像、postgres 镜像标签）；`docs/02-工程规范.md` 版本表；`deploy/init/` 无需改动
- 内容：
  - MinIO：官方已停止发布社区版镜像（`minio/minio`、`minio/mc` 在 Docker Hub 上 `pull access denied`）。按用户决定换成仍在维护的社区 fork `pgsty/minio`（同一代码线、AGPLv3、镜像内含 mc，Dokploy 等项目也在迁移到它），固定标签 `RELEASE.2026-08-04T00-00-00Z`；minio-init 复用同一镜像的 mc（`mc mb -p` 幂等）。参考：pgsty/minio 镜像页 https://hub.docker.com/r/pgsty/minio 、项目说明 https://silo.pgsty.com/blog/post/minio-resurrect/
  - PostgreSQL：浮动标签 `pgvector/pgvector:pg16` 现在给出 pgvector 1.0.0（实测 `extversion=1.0.0`），超出版本基线 0.8.x，升级主版本需 ADR；因此固定为 `pgvector/pgvector:0.8.7-pg16`（0.8.x 最新可用标签，0.8.8 起不存在）。
- §8 清单验证（本机 dockerd，镜像已缓存）：
  1. `make up PROFILE=infra`：用全新项目名（`COMPOSE_PROJECT_NAME=cr-sk13`，全新数据卷，init 脚本执行）6 秒全部就绪，`wait_healthy` 输出"就绪 4/4"✅；首次拉镜像的时间取决于网络，本次未计入。
  2. `make down && make up PROFILE=infra` 后 PG 表数据与 MinIO 对象都还在 ✅（写入探针 → down → up → 读回 → 清理）
  3. `docker compose -f deploy/docker-compose.yml config` 无报错（`--profile all` 也无报错）✅
  4. `scripts/check_compose.py`：通过 ✅
  5. 断开 Redis 后 `/readyz` 503：还没有检查 redis 的服务，写入待验证清单，CR-01 验证 ⏳
- 其他验证：`make test`（真实 MinIO + PG + Redis）114 passed，覆盖率 97%；`adp_test` 库含 auth / contract_review / law_kb 三个 schema，pgvector 0.8.7。
- 坑：
  - 旧项目卷里已有 pgvector 1.0.0 创建的扩展，换回 0.8.7 镜像后不能直接复用；规则禁止删卷，因此验证使用新的项目名。**如果你的机器上已经用旧镜像起过 infra，需要你手动删 `contract-review_pg_data` 卷后重建**（AI 不执行删卷）。
  - pgsty/minio 镜像内以 root 运行；check_compose 只要求自建镜像非 root，第三方 infra 镜像不在要求内。
- 新增依赖 / 配置 / 表字段：无
- 下一步：SK-14

## 2026-12-11 · SK-14 CI
- 状态：完成（实际运行待 PR 上的 Actions 结果确认）
- 改动：`.github/workflows/ci.yml`
- 内容：
  - `checks`（PR 与 main 推送）：setup-uv → `uv sync --all-packages`（`UV_FROZEN=1`，lock 不一致即失败）→ `make lint` → `make test-fast` → `make contract-test` → `check_env_example.py`、`check_compose.py`、`docker compose --profile all config -q`。
  - `integration`（仅 main 推送，依赖 checks）：`cp .env.example .env` → `make up PROFILE=infra` → `make test`，失败时输出 infra 日志，最后 `make down`。
- 验证：
  - `actionlint`（`uvx --from actionlint-py actionlint`）无问题
  - 本地按相同步骤执行：lint ✅、test-fast 110 passed、contract-test "无服务" 退出 0、check_env_example ✅、check_compose ✅、compose config ✅；integration 步骤即 SK-13 中的 `make up PROFILE=infra` + `make test`（114 passed）
- 完成标准逐条：PR 上跑 lint、test-fast、contract-test ✅ · main 额外起 infra 跑 make test ✅（GitHub 上的首次运行结果见 PR）
- 新增依赖 / 配置 / 表字段：无
- 下一步：阶段 0 验收（打 tag `v0.1-skeleton` 需要人确认后执行），之后进入阶段 1 CR-01

## 2026-12-11 · M0.4 开 PR 前代码审核（SK-11～SK-14）
- 范围：逐文件审读 `adp_eval_kit`、四个运维脚本、compose 改动与 CI 工作流。
- 结论：未发现需要修改的正确性或安全问题。记录两处已知限制，暂不处理：评测 target 没有单样例超时（卡住的样例会拖住整个子集，CR 阶段若出现再加）；`contract_test` 按路径字面量比对，契约与实现的路径参数名必须一致。
- 写代码过程中已由测试暴露并修复的问题见 SK-12（契约信封 data 字段漏检）。

## 2026-12-11 · 阶段 0 验收
- 状态：完成（tag 推送待人工执行）
- 验证：
  - PR #5 上 CI（run 48711958526）：`lint / test-fast / contract-test` ✅；`make test（infra）` 按设计在 PR 上跳过。
  - 合并后 main 上 CI（run 48712432901，提交 eb0d13b）：`lint / test-fast / contract-test` ✅、`make test（infra）` ✅。SK-14 的"首次运行结果"待验证项关闭。
  - 阶段验收标准：`make setup && make lint && make test-fast` 全绿 ✅；`make up PROFILE=infra` 全部就绪 ✅（见 SK-13）；tag `v0.1-skeleton` ⏳。
- tag：用户在项目 thread 确认打 tag。AI 已在本地对 eb0d13b 创建附注 tag，但推送 tag 被所在环境的网络策略拒绝（HTTP 403，只允许推送开发分支），按规定不绕过，改为请人在本地执行（命令见"当前状态"）。
- 下一步：用户要求暂停；用户继续后开始阶段 1 CR-01（同时验证部署规范 §8 第 5 条，把服务 src 加入 mypy_path，启用 import-linter 中注释掉的服务契约）

## 2026-12-11 · 阶段 0 tag
- 状态：完成
- 用户在 GitHub 网页通过 New release 创建 release「阶段 0 仓库骨架」和 tag `v0.1-skeleton`，目标 main。
- 验证：`gh api repos/Ding-tx/Contract-review/git/refs/tags/v0.1-skeleton` 指向提交 b61288b（PR #6 合并提交）。它比 eb0d13b 只多了 PR #6 的 PROGRESS 文档改动，代码与通过 main CI 的 eb0d13b 相同。阶段 0 验收全部完成。
- 下一步：用户要求暂停；用户继续后开始阶段 1 CR-01

## 2026-12-11 · CR-01 创建服务与 compose 条目
- 状态：完成
- 改动：`services/contract-review/`（pyproject、settings.py、main.py、migrate.py、api/deps.py、infra/orm.py、workers/celery_app.py、alembic.ini、migrations/ 含 0001 auth.users、tests）；`services/mcp-law-search/`（pyproject、settings.py、main.py、migrate.py 空操作、tools.py 占位工具、tests）；范围外：`packages/core/src/adp_core/redis.py`（Redis 就绪检查，共享能力放 packages）、根 `pyproject.toml`（mypy_path、import-linter、celery 的 mypy 覆盖、测试允许 S107）、`deploy/Dockerfile.python`（加 `COPY contracts`，mcp-law-search 启动时要读工具契约）、新增 `.dockerignore`（构建上下文排除 .venv 等）、`.env.example`（见"坑"）、`scripts/` 未改
- 设计要点：
  - `create_app(settings=None, *, engine=None, storage=None, readiness_checks=None)`：创建时不连任何依赖；资源放 `app.state.container`，`api/deps.py` 提供 `SessionDep`、`StorageDep`、`SettingsDep`。`/readyz` 检查 postgres、redis、minio。
  - 迁移：Alembic 异步 env，版本表放 `contract_review` schema；0001 用 adp_core 的 `create_auth_tables` 建 `auth.users`（这样 CR-01 的 bootstrap 登录可用，CR-02 再加业务表）。`python -m contract_review.migrate` = upgrade head + `ensure_bootstrap_admin`。
  - Celery：broker 为 Redis，不配 result backend（任务状态以 PG 为准），`acks_late`、`prefetch=1`，日志改用 adp_core JSON 日志。
  - mcp-law-search：`/mcp` 以 strict=False 启动，按用户决定注册 4 个与契约签名一致的占位工具，调用返回 10010（见人工决定 2026-12-11）。
- 验证：
  - `make lint` ✅（import-linter 4 个契约全部 KEPT，含新启用的"共享包不依赖服务""服务之间互不 import""domain 不依赖框架"）
  - `make test-fast`：123 passed（新增 13 个）
  - 集成：`test_upgrade_bootstrap_login_downgrade`（adp_test 库 upgrade → bootstrap 幂等 → 真实登录 200 → downgrade base 后 auth.users 消失）passed
  - compose（本地 dockerd，`CR_MINERU_MODE=mock`）：`up --profile app` 后 `wait_healthy` 输出"就绪 9/9 ✅"（api、worker、mcp-law-search、两个 migrate、infra）；`/readyz` 返回 postgres / redis / minio 均 ok；admin 登录 200 拿到 JWT；mcp-law-search `/readyz` 200，`/mcp` 无 token 401
  - 部署规范 §8 第 5 条：停掉 redis 后 `/readyz` 返回 503 + `failed: ["redis"]`，重启 redis 后恢复 200 ✅（关闭 SK-13 留下的待验证项）
- 完成标准逐条：1 ✅ 2 ✅ 3 ✅ 4 ✅
- 坑：
  - `.env.example` 中 `ADP_SERVICE_NAME=        # 注释`：docker compose 的 env_file 对空值不剥离行尾注释，容器内服务名变成了注释文字（compose 日志里 `"service": "# 留空则使用服务目录名"`）。把注释移到上一行。**已有 .env 的机器需要同样修改这一行。**
  - 云端沙箱无法访问 ghcr.io 的镜像下载域名和 deb.debian.org，仓库的 Dockerfile 无法原样构建。本地验证时用 /tmp 下的临时 Dockerfile（加代理 CA、用 PyPI 的 uv 代替 ghcr 镜像、用 Python 写的 curl 替身做健康检查）构建镜像，再用临时 compose override 指定镜像起服务；仓库文件不受影响。正式 Dockerfile 的构建由 CI / 你的机器验证。
  - 服务 tests 目录不放 `__init__.py`（两个服务都有 tests 包时 mypy 报重名），测试公共对象通过 conftest fixture 提供。
- 新增依赖 / 配置 / 表字段：adp-core 新增 `redis`（Redis 就绪检查，Celery broker 也需要）；contract-review 新增 `celery[redis]`（规范指定异步任务）、`alembic`（规范指定迁移）；表 `auth.users`（规范 §7 已定义）；无新环境变量
- 下一步：CR-02

## 2026-12-11 · CR-02 数据模型与迁移
- 状态：完成
- 改动：`services/contract-review/src/contract_review/infra/orm.py`（9 张表）、`migrations/versions/0002_contract_review_tables.py`（autogenerate 后整理）、测试 `tests/integration/test_schema_integration.py`；范围外：`packages/core/src/adp_core/ids.py` + `test_ids.py`（数据模型要求"应用层生成 uuid7"，Python 3.12 标准库没有，共享能力放 adp_core）
- 设计要点：
  - 表结构按数据模型 §2 DDL 逐列实现：CHECK 约束、`(tenant_id, file_sha256)` 唯一索引、`review_tasks (tenant_id, status, created_at DESC)`、`findings (task_id, sort_order)`、外键级联与 DDL 一致；约束名走 adp_core 的命名规则，downgrade 可稳定删除。
  - 主键默认值 `adp_core.ids.uuid7()`（48 位毫秒时间戳 + 版本 7 + 随机位）；`audit_logs.id` 为 bigserial。
  - 数据模型开头写"所有表含 tenant_id / created_at / updated_at"，但 DDL 中只有 contracts 有 updated_at、checklist_items 没有 tenant_id。按 DDL（目标结构）实现，未扩展。
- 验证：
  - `make migrate S=contract-review`（本机 infra 库）建出 9 张业务表 + alembic_version（`\dt contract_review.*` 共 10 行）
  - 集成 `test_upgrade_creates_all_tables_matching_orm_and_downgrades`：upgrade head 后 9 张表齐全；`alembic.autogenerate.compare_metadata` 与 ORM 无差异（防止漏写迁移）；`downgrade base` 后表全部消失；再次 upgrade 成功 ✅
  - `make lint` ✅；`make test-fast`：126 passed
- 完成标准逐条：建出全部表 ✅ · `downgrade base` 可回退 ✅ · 集成测试覆盖 upgrade / downgrade ✅
- 新增依赖 / 配置 / 表字段：表 `contract_review.*` 9 张（数据模型 §2 已定义）；无新依赖
- 下一步：CR-03

## 2026-12-11 · CR-03 契约落地与契约测试
- 状态：完成
- 改动：`services/contract-review/src/contract_review/api/{schemas.py,roles.py,routes_contracts.py,routes_reviews.py,routes_feedback.py,routes_checklists.py}`、`main.py`（挂载路由）；测试 `tests/unit/test_contract_routes.py`；范围外：`adp_core/fastapi/schemas.py`（通用 `Envelope[T]` / `ErrorEnvelope`）、`adp_core/fastapi/app.py`（/healthz、/readyz 改为出现在 OpenAPI 中，契约里有这两个路径）、`adp_core/auth/router.py`（登录接口声明 `response_model=Envelope[LoginData]`，契约要求 200 响应含 code / message / trace_id）
- 设计要点：
  - 所有业务路由按契约注册，响应模型为 `Envelope[...]`；路径 ID 与 `contract_id` 用 UUID 类型，非法值返回 400 + 10001。
  - 权限：上传、审查、意见、反馈要求 `legal_staff / legal_lead / admin`；导入清单要求 `legal_lead / admin`（PRD §2：主管维护清单）。
  - 未实现的接口统一 `raise AppError(10010)` → 501。
- 验证：
  - `make contract-test`：`契约测试通过 ✅（contract-review, mcp-law-search）`
  - `make lint` ✅；`make test-fast`：151 passed（新增 25 个：11 个未实现接口逐个断言 501 + 10010、逐个断言未登录 401、清单导入角色不足 403、非法 UUID 400、OpenAPI 含健康检查与登录包络）
- 完成标准逐条：所有路由已注册 ✅ · 未实现返回 501 + 10010 ✅ · `make contract-test` 通过 ✅
- 发现：PRD 中外部系统用服务 token 调用 API，但还没有对应配置；追加任务 CR-901（不影响 M1）。
- 新增依赖 / 配置 / 表字段：contract-review 新增 `python-multipart`（FastAPI 解析 multipart 上传的必需依赖）
- 下一步：CR-04

## 2026-12-11 · CR-04 合同上传接口
- 状态：完成（含开 PR 前自审，见下）
- 改动：`api/routes_contracts.py`（POST 上传）、`api/deps.py`（装配 `ContractService`、JWT → Actor）、`domain/{models.py,ports.py,files.py,contracts.py}`、`infra/repo_sqlalchemy.py`、`errors.py`（注册 3xxxx 错误码）；测试 `tests/unit/{test_upload_files.py,test_contract_upload.py}`、`tests/integration/test_upload_integration.py`
- 设计要点：
  - 流程：校验 → sha256 → 同租户已存在则直接返回（同一 contract_id）→ 写 MinIO `{tenant}/contracts/{id}/original.{ext}` → 入库 → 写审计（与合同同一事务提交）。
  - 校验（`domain/files.py`，只看结构不读正文）：扩展名不是 docx / pdf、docx 中没有 `word/document.xml`、pdf 没有 `%PDF-` 头 → 30001；超过 `CR_MAX_FILE_MB` → 30005（413）；docx 为 OLE 加密容器、pdf 含 `/Encrypt`、zip 损坏、pdf 缺 `%%EOF`、空文件 → 30002（422）；能读到页数且超过 `CR_MAX_PAGES` → 30004。页数读不到（pdf 页对象在压缩对象流里）时不拦截，准确页数留给解析阶段。
  - 并发上传同一文件：唯一索引冲突时回滚、删除本次写入的对象并返回先入库的合同；入库失败同样删除对象，不留孤儿文件。
  - 审计：`upload_contract` / `upload_contract_reused`，记录 user_id、target_id、IP；日志只记 contract_id、类型、大小、页数，不记标题与文件名。
  - 后续任务要用到的 `SqlTaskRepo` 一并放在 `repo_sqlalchemy.py`（CR-05 使用）。
- 验证：
  - `make lint` ✅；`make test-fast`：178 passed（新增 27 个）；`make contract-test` ✅
  - AC7（单测）：`test_upload_endpoint_ac7_errors` 三种非法输入经接口返回 xlsx → 400 / 30001、超大 pdf → 413 / 30005、加密 docx → 422 / 30002，且存储中没有残留对象；`test_upload_files.py` 另覆盖改扩展名、损坏、截断、空文件、超页数
  - 集成（真实 PG + MinIO）：`test_upload_writes_minio_db_and_audit` 同一文件上传两次返回同一 id；MinIO 约定路径读回内容一致；contracts 行的 file_key / page_count / uploaded_by 正确；audit_logs 依次为 upload_contract、upload_contract_reused ✅
- 完成标准逐条：AC7 三种非法输入单测 ✅ · 重复上传返回同一 contract_id ✅ · 写入 MinIO 约定路径 ✅ · 审计日志写入 ✅
- 说明：PRD AC7 写"返回明确错误码（30001）"，评测与验收 UC6 写"30001 / 413 / 30002"，技术设计 §10 把超大小定为 30005（HTTP 413）、加密定为 30002。按技术设计实现（与 UC6 一致）。
- 自审（认证、数据处理）：
  - 租户隔离：repo 的所有查询都带 tenant_id；对象键以 tenant_id 开头。
  - 同租户内重复上传会返回已有合同，即同租户用户可以得知某文件已被上传过；这是数据模型"同租户重复上传复用"的设计，不跨租户。
  - zip 炸弹：只读 namelist 和不超过 1MB 的 `docProps/app.xml`，不解压正文。
  - 已知限制（未改，部署时处理）：Starlette 会先把整个上传落到临时文件再交给路由，超大请求应由前端 nginx 的 `client_max_body_size` 拦截（CR-25 / 部署文档）；审计 IP 取直连地址，放在反向代理之后需要 uvicorn `--proxy-headers` 并限定可信代理，交付文档（CR-26）写明。
- 新增依赖 / 配置 / 表字段：无
- 下一步：CR-05

## 2026-12-11 · CR-05 审查任务创建与 Celery 骨架
- 状态：完成（M1 里程碑结束）
- 改动：`api/routes_reviews.py`（POST 创建、GET 状态）、`api/deps.py`、`domain/reviews.py`（ReviewService）、`domain/review/{workflow.py,runner.py}`、`domain/ports.py`（TaskRepo.fail、TaskStateStore、TaskQueue）、`infra/queue_celery.py`（Celery 工厂 + 投递）、`infra/repo_sqlalchemy.py`（SqlTaskRepo、SqlTaskStateStore）、`workers/{celery_app.py,tasks.py}`、`main.py`（注入 queue）；测试 `tests/unit/test_review_workflow.py`、`tests/integration/test_review_integration.py`
- 设计要点：
  - 状态图按技术设计 §3 的节点与边组装（select_for_agent 后按 agent_queue 条件分支），全部为空节点；`build_review_graph(nodes)` 可逐个替换节点实现，供 CR-06 起使用。
  - `NODE_PROGRESS` 定义每个节点完成后的状态与进度（parse / structure → parsing，classify…aggregate → reviewing，export → exporting，结束 → succeeded 100）。`ReviewRunner` 用 `astream(stream_mode="updates")` 在节点边界写进度，每次短事务立即提交，轮询能实时看到。
  - 创建任务：合同不存在或属于其他租户 → 404；先提交再投递（worker 一定查得到）；投递失败把任务标 failed 并返回 500，不会留下永远 pending 的任务；trace_id 随任务传给 worker。
  - 执行失败：AppError 保留错误码与提示，其他异常统一 10000"审查执行失败"，不把异常内容（可能含合同文本）写入任务。已结束的任务再次投递直接跳过（`acks_late` 重投时幂等）。
  - Celery 工厂放在 `infra/queue_celery.py`，API 只按任务名 `send_task`，不导入 worker 代码；worker 入口仍是 `workers/celery_app.py`。
- 验证：
  - `make lint` ✅（import-linter：domain 引入 langgraph 后"domain 不依赖框架与外部 IO"仍 KEPT）；`make test-fast`：187 passed；`make contract-test` ✅
  - 集成：`test_create_run_and_poll_review`（真实 PG + MinIO）上传 → 创建任务 pending、投递带 trace_id → 执行 → 再次执行幂等 → GET 返回 succeeded / 100 / finished_at ✅
  - compose 端到端（本地镜像，真实 Celery worker）：admin 登录 → 上传 docx（page_count 4、stance party_a）→ 创建任务返回 pending → 3 秒后查询 succeeded、progress 100、duration_ms 82；`mc ls` 看到 `{tenant}/contracts/{id}/original.docx`；worker 日志有 review_started / review_succeeded ✅
  - 里程碑结束 `make test`（infra + 真实 MinIO）：195 passed，覆盖率 TOTAL 97%
- 完成标准逐条：创建任务 → worker 执行只有空节点的图 → 状态流转到 succeeded ✅ · 状态查询接口返回 progress ✅
- M1 验收：能上传合同并在 MinIO 看到文件 ✅，任务进入 pending ✅（并由 worker 跑完）
- 新增依赖 / 配置 / 表字段：contract-review 新增 `langgraph>=1.2,<1.3`（规范指定 workflow 框架，锁定 1.2.25）；无新配置与表字段
- 下一步：CR-06

## 2026-12-12 · PR 8（M1）合并后 main CI
- PR 8 于 2026-12-11 合并（合并提交 6d5c457）。PR 上 CI（提交 8d8efaf）`lint / test-fast / contract-test` ✅；合并后 main 上 CI run 48741293345：`lint / test-fast / contract-test` ✅、`make test（infra）` ✅。
- 仍待验证：main CI 只起 infra 镜像、不构建应用镜像，仓库 Dockerfile 原样构建仍待你的机器执行 `make up PROFILE=app` 确认（见"当前状态"）。

## 2026-12-12 · CR-06 MinerU 客户端与 mock
- 状态：完成（real 模式集成待验）
- 改动：`infra/{mineru_client.py,fake_parser.py,docx_content.py}`、`domain/ports.py`（`Parser` Protocol、`ContentList`）、`scripts/make_fake_parsed.py`；测试 `tests/unit/test_parsers.py`、`tests/conftest.py`（`real_docx` fixture）
- 设计要点：
  - `MineruClient.parse`：`POST {CR_MINERU_URL}/file_parse`，multipart 字段 `files`，表单 `lang_list=ch`、`return_content_list=true`（可选 `backend`）；从 `results.<文件名>.content_list` 取结果，字符串或列表都接受，也接受直接返回列表。超时、连接失败、HTTP 错误、响应结构不符都转 30002（422），日志只记状态码 / 异常类型。
  - `FakeParser`：按文件 sha256 匹配 `evals/contract-review/files/` 中的样例，返回 `<case_id>.parsed.json`；匹配不到时 docx 现场用 python-docx 生成 content_list（compose 镜像里没有评测目录，mock 模式下上传任意 docx 也能跑），pdf 报 30002。`load_case(case_id)` 供评测直接读取。
  - `docx_to_content_list`：按正文顺序输出 text（标题样式带 `text_level`）、table（`table_body` 为 HTML），并按页加 header / footer / page_number 项，模拟 MinerU 输出中需要 normalize 去除的内容；页码按显式分页符估算，无分页符时每 30 段一页。`read_paragraphs` 返回 python-docx 段落序列（含空段落，保证下标与 `document.paragraphs` 一致），供 CR-07 对齐。
  - `make_parser(mode, ...)` 按 `CR_MINERU_MODE` 选择实现；接入 workflow 的 parse 节点在 CR-18 组装。
- 验证：
  - `make lint` ✅；`make test-fast`：201 passed（新增 14 个）
  - MockTransport 覆盖：正常（content_list 为 JSON 字符串）、5 类错误（超时、500、结构不符、非 JSON、连接失败）均为 30002
- 完成标准逐条：1 ✅（`test_fake_parser_returns_fixture_by_content_hash`）2 ✅（单测）/ 集成待验 3 ✅ 4 ✅（`test_make_fake_parsed_script`）
- 待验证：没有 MinerU 服务。接入时按技术设计 §9 打开部署版本的 `/docs` 核对字段，把真实请求 / 响应样例存到 `services/contract-review/tests/fixtures/mineru/` 并记录版本号（已写入"当前状态"待验证清单）。官方输出格式说明：https://opendatalab.github.io/MinerU/reference/output_files
- 新增依赖 / 配置 / 表字段：contract-review 新增 `python-docx`（技术设计 §2.1 指定，读 docx 段落 / 生成批注）、`rapidfuzz`（技术设计 §2.1 指定，CR-07 段落对齐用）；无新配置
- 下一步：CR-07

## 2026-12-12 · CR-07 normalize 与 docx 段落对齐
- 状态：完成
- 改动：`domain/parsing/{models.py,normalize.py,locator.py}`；测试 `tests/unit/{test_normalize_locator.py,test_sample_alignment.py}`；范围外（提前做 CR-09 的样例生成，因为本任务完成标准需要 3 份样例 docx）：`scripts/make_eval_contracts.py`、`evals/contract-review/corpus/{templates.yaml,cases.yaml}`、`evals/contract-review/files/`（24 份虚构合同及 parsed.json）、重写 `segmentation.jsonl` / `classify.jsonl` / `findings.jsonl`（数据集标注细节见 CR-09）
- 设计要点：
  - `Block` / `SourceRef` / `ClauseNode` 按技术设计 §2.1、§2.2 定义（pydantic）。
  - `normalize(content_list)`（pdf 主路径）：丢弃 header / footer / page_number / image 等类型；再识别未标注的页眉页脚：只看每页最前、最后 2 个文本项，在 ≥ 2 页且 ≥ 50% 页面重复出现的短文本（≤ 40 字；含"页"的文本忽略数字比较）视为页眉页脚，避免误删正文中重复的"甲方："；页码样式（第 X 页 / - 3 - / 3/10 / Page 2）直接丢弃。`text_level` → title，表格 HTML 转制表符文本，签署区（甲方（盖章）、日期：）→ signature，列表 → list_item。
  - `build_docx_blocks(paragraphs, content_list)`（ADR-CR-003）：以 python-docx 非空段落为主序列，MinerU 文本块按 NFKC + 去空白后的 rapidfuzz 相似度在单调窗口（8 段）内对齐，阈值 85；MinerU 拆开的段落按包含关系匹配（短于 6 字的碎片只认精确包含）。对齐率 ≥ 95% 时按位置插入 MinerU 识别的表格，否则只用 docx 段落。段落块带 `paragraph_idx`（`document.paragraphs` 下标），表格块带 `table_idx`。
  - 样例生成器：8 类合同模板 × 每类 3 份 = 24 份，覆盖 6 种编号体系（第一条 / 第一条+（一） / 第1条+1） / 1.+1.1 / 一、+（一） / 第一章+第一条），18 份 docx、6 份 pdf（其中 2 份为栅格化的扫描件）。docx 的 parsed.json 加入 MinerU 式噪声（拆段、全半角标点、丢空格）；pdf 的 parsed.json 每页带页眉、页脚、页码，扫描件的页眉页脚不标类型，用来检验启发式去除。
- 验证：
  - `make lint` ✅；`make test-fast`：218 passed（新增 17 个）
  - 完成标准：3 份样例 docx（purchase-001、nda-001、sales-amount-mismatch）对齐率均为 1.000（≥ 0.95），且块数与生成器给出的块序列一致、不含页眉页脚 / 页码；4 份 pdf 样例（含 2 份扫描件）normalize 后块数与金标准一致（页眉页脚、页码全部去除）。全部 24 份抽查：块数全部一致，docx 对齐率最低 1.000（修复短碎片匹配前 labor_outsourcing-001 为 0.950，原因是"按月结算。"5 字碎片被排除在包含匹配之外）
- 完成标准逐条：对齐成功率 ≥ 95% ✅ · 页眉页脚被去除 ✅
- 坑：YAML 1.1 把键 `no` 解析成布尔值 False，占位符改名 `contract_no`。
- 新增依赖 / 配置 / 表字段：无（生成器使用已有的 python-docx、pyyaml；本机工具 soffice、pdftoppm、pdfunite 只在重新生成 pdf 时需要）
- 下一步：CR-08

## 2026-12-12 · CR-08 条款树切分
- 状态：完成
- 改动：`domain/parsing/segmenter.py`；测试 `tests/unit/test_segmenter.py`
- 设计要点：
  - 识别 `第X章` / `第X条` / `X、` / `X.` / `X.Y` / `（X）` / `X）`（全角、半角括号与句点都认，中文数字与阿拉伯数字都认）。"第三条款"这类正文引用、"1.5万元"、"2026年"不当作编号。
  - 层级不写死，用"编号种类栈"按出现顺序推断：新种类压栈成为子级，序号须从 1 开始；已在栈中的种类弹回该层成为兄弟，序号须连续；`第X条` 跨章全文连续（每章重新从 1 起也接受）；`X.Y` 的 X 须等于最近的阿拉伯数字编号祖先。
  - 条款 ID：章 `ch-<n>`，条 `c-<n>`（文档中第一个出现的非章编号种类视为"条"层），下级 `<父ID>-<n>`；条下没有编号的正文段落各自成为一款 `c-<条>-<j>`，表格并入最后一款或当前最深节点。首个编号前（标题、当事人信息）归 `c-0`，最后一个编号之后从第一个签署块起归 `c-sign`（正文中像签署语的句子不会被当作签署区）。
  - `ClauseNode.block_ids` / `text` 含全部子孙块，便于审查时直接取整条原文；`boundaries()` 输出评测格式。
  - 跳号、混用编号体系（子级不从 1 开始、兄弟不连续、`X.Y` 前缀不符）或完全没有编号时，降级为按段落切分（`p-<k>`，每块一个节点），`quality="degraded"`，`issues` 记录原因（块 ID + 编号，不含正文）。写入 `reviews.segment_quality` 由 workflow 的 structure 节点负责（CR-14）。
- 验证：
  - `make lint` ✅；`make test-fast` ✅（新增 36 个）
  - segmentation 评测（24 份，6 种编号体系，docx 18 / pdf 6 含 2 份扫描件）：F1 = 1.000，降级 0 份
- 完成标准逐条：6 种编号体系单测 ✅（article_cn / article_cn_paren / article_arabic / arabic_dot / cn_dun / chapter_article 各有用例）· 跳号与混用降级并设置 quality ✅ · F1 ≥ 0.95 ✅（1.000）
- 说明：样例由生成器构造，编号规整，F1 满分不代表真实合同效果；真实合同的切分质量要靠客户环境评测和后续扩充样例（例如条内夹杂列表、附件、编号写在表格里）来检验。
- 新增依赖 / 配置 / 表字段：无
- 下一步：CR-09

## 2026-12-12 · CR-09 评测接入 segmentation 与 classify
- 状态：完成
- 改动：`SVC/src/contract_review/evals.py`（新建）、`domain/parsing/pipeline.py`（`structure()`：content_list + 可选 docx 段落 → Block → 条款树，评测与之后的 structure 节点共用）、测试 `tests/unit/test_evals.py`；`scripts/make_eval_contracts.py` 重新生成时保留 `reviewed: true` 的 findings；`evals/contract-review/files/README.md`、`docs/design/评测与验收.md` §2 更新样例说明与条款 ID 规则
- 设计要点：
  - segmentation：target 读样例 parsed.json（docx 另读原文段落对齐），切分后输出边界；指标 `f1` / `precision` / `recall`（`(clause_id, 起, 止)` 三元组，样例间合并计数）与 `degraded_ratio`（越低越好）；按 `tags`、`numbering` 分组。
  - classify：指标 `accuracy`，按 `tags` 分组；`make_classify_target(fn)` 供 CR-10 接入识别器。接入前 target 报"未实现"，该子集准确率为 0。
  - findings：按评测与验收 §3 匹配（checklist_item_id 相同且 clause_ids 有交集，缺失类不要求条款，一对一贪心），输出 `recall.{high,medium,low}`、`recall`、`precision`（只算 risk / missing）、`level_agreement`；按 `reviewed`、`tags` 分组，报告里有 `reviewed=False` / `reviewed=True` 两组。target 由 CR-14 接入。
- 验证：
  - `make lint` ✅；`make test-fast` ✅
  - `make eval P=contract-review SUBSET=segmentation`：24 个样例 0 失败，segmentation.f1 = 1（≥ 0.95，pass），degraded_ratio = 0，报告写到 `reports/contract-review/<时间戳>.{json,md}`（reports/ 不入库）
  - 不带 SUBSET 跑全部子集：classify.accuracy、findings.* 因 target 未接入为 0，退出码 1。这是预期状态，CR-10 / CR-14 完成后转绿
- 完成标准逐条：
  1. ≥ 10 份虚构合同 ✅ 24 份（docx 18、pdf 6 含 2 份扫描件），评测与验收 §5 需要的 purchase-001.docx、lease-scan-003.pdf、sales-amount-mismatch.docx、引用《合同法》的合同（purchase-002 / purchase-003）都在；加密 docx、35MB pdf 由测试运行时生成
  2. segmentation、classify 标注并注册 ✅；`make eval ... SUBSET=segmentation` 输出报告 ✅
  3. findings 由 AI 起草（67 条，`reviewed: false`）✅；报告按 reviewed 分组 ✅
- 观察：baseline 中未运行子集的指标在报告里一律显示 `>=`（如 `perf.p95_seconds_20pages >= 300`），只是 skipped 行的显示问题；perf 子集注册时用 `higher_is_better=False` 后比较方向会正确变为 `<=`，不改评测运行器。
- 新增依赖 / 配置 / 表字段：无
- 下一步：开 M2 PR；之后 CR-10

## 2026-12-12 · PR 9（M2）合并
- PR 9 合并为 main 2843df6；PR 上 lint / test-fast / contract-test ✅；main 推送后 run 48936048472：lint / test-fast / contract-test ✅、make test（infra）✅。

## 2026-12-12 · CR-10 合同类型识别
- 状态：完成（真实模型评测待验，见待验证清单）
- 改动：`domain/classify.py`、`prompts/classify.v1.jinja2`；`domain/ports.py` 新增 `LLMClient`（结构化输出）与 `PromptRenderer` 两个 Protocol；`infra/llm.py`（`GatewayLLM` 基于 `adp_llm.Gateway` 实现 `LLMClient`，`prompt_registry()`）；`domain/models.py` 新增 `ContractType`；`settings.py` 新增 `prompt_versions`（`CR_PROMPT_VERSIONS`，已同步 `.env.example`）；`evals.py` 的 classify 子集接入真实模型 target；测试 `tests/unit/test_classify.py`
- 设计要点：
  - domain 不直接 import `adp_llm`：`adp_llm` 顶层依赖 httpx，会触发 import-linter 的"domain 不依赖外部 IO"契约，所以在 domain 定义 Protocol，由 infra 适配。
  - 用户已指定类型时直接采用、不调模型；否则取标题 + 前 3000 字，chat-fast + JSON Schema（guided decoding）输出 `{contract_type, confidence}`；置信度 < 0.6 归 other，保留模型原判 `model_type` 供排查。输出不合 Schema 由 Gateway 回喂重试 1 次，仍失败抛 20002。
  - Prompt 版本经 `Settings.prompt_version(name)` 读取（工程规范 §11"settings 中切换默认版本"）。
- 验证：`make lint` ✅；`make test-fast` ✅（新增 13 个）；FakeLLM 覆盖正常识别、低置信度回退、阈值边界、用户指定跳过、非法类型、输出非法重试后 20002、重试后恢复
- 完成标准逐条：FakeLLM 单测 ✅ · 真实模型准确率 ≥ 0.92：⏳ 云端环境没有模型端点（规程 §8），已写入待验证清单。有端点后执行 `make eval P=contract-review SUBSET=classify`
- 新增依赖 / 配置 / 表字段：配置 `CR_PROMPT_VERSIONS`
- 下一步：CR-11

## 2026-12-12 · CR-11 确定性规则
- 状态：完成
- 改动：`domain/findings.py`（`Finding` / `LawRef`，与契约 Finding 字段一致，规则、清单、Agent 共用）；`domain/rules/{__init__,base,amount,dates,parties,required_fields,law_validity}.py`；测试 `tests/unit/test_rules.py`
- 设计要点：
  - `RuleContext(blocks, clauses, contract_type)`：每个块归属最深条款，意见的 `clause_ids` 指向款；`quote` 一律是原文逐字片段，供 CR-17 出处校验。
  - RULE-AMOUNT（高）：大写金额支持 零壹贰…玖 / 拾佰仟 / 万 / 亿（含万亿）/ 元(圆) / 角 / 分 / 整(正)，繁体变体也认；数字金额认 `1,280,000元`、`¥12,000.00`、`12.5万元`、全角数字。同段内大写与紧邻数字金额配对（前 30 字或后 15 字，中间无其他金额），差 ≥ 1 分报高风险。签署区不查。
  - RULE-DATE（中）：期限起止颠倒、日期不存在（如 2月30日）、签订日晚于期限届满日。认 `2025年7月1日`、`2025-07-01`、`2025/7/1`、`二〇二五年十月十五日`。
  - RULE-PARTY（高）：首部"甲方（买方）：名称"为准，括号里的别名角色（"卖方（甲方）"）同时登记；比对签署区与正文"甲方（XX公司）"，以及不同角色同名。
  - RULE-REQUIRED-*（中，missing）：只查通用要素：当事人、争议解决、签署区，有偿合同的价款。专项要素（验收、知识产权、保密等）留给审查清单，避免与清单意见重复。
  - RULE-LAW-VALIDITY（中）：范围外新增。引用民法典施行时废止的 9 部法律（合同法、担保法、物权法等）即报，对应评测金标准与 UC4 的确定性部分；其他法规的效力由 Agent 经 get_law_validity 判断（CR-16）。
- 验证：
  - `make lint` ✅；`make test-fast`：327 passed（新增 49 个）
  - 24 份评测样例：规则类金标准 7 条全部命中（RULE-AMOUNT 5、RULE-LAW-VALIDITY 2），多报 0 条（已固化为单测）
- 完成标准逐条：大写金额覆盖 万 / 亿 / 角 / 分 / 整 ✅ · UC3：sales-amount-mismatch.docx 产出 source=rule、RULE-AMOUNT、high 的意见 ✅（规则层单测；端到端 UC3 待 CR-18 组装 workflow 后复验）· 每条规则 ≥ 5 个单测 ✅（金额 8 + 解析 17、日期 6、主体 7、必备要素 5、废止法律 5）
- 新增依赖 / 配置 / 表字段：无
- 下一步：CR-12

## 2026-12-12 · CR-12 清单导入与清单驱动审查
- 状态：完成
- 改动：
  - 契约：`contracts/contract-review/openapi.yaml` 为 `/api/v1/checklists` 的 POST / GET 定义 `Checklist`、`ChecklistEnvelope`、`ChecklistListEnvelope` 响应和 422 错误（原为 EmptyEnvelope 占位），先改契约再实现，`make contract-test` ✅
  - `domain/checklists.py`（YAML 校验 `parse_checklist`、`ChecklistService` 导入 / 激活 / 列表）、`domain/ports.py` 新增 `ChecklistRepo`、`infra/repo_checklists.py`、`api/routes_checklists.py`、`api/deps.py`、`api/schemas.py`
  - `domain/review/clauses.py`（条级候选单元）、`domain/review/checklist_runner.py`、`prompts/checklist_item.v1.jinja2`
  - `deploy/seed/contract-review/checklists/`：purchase 补 PUR-005，新增其余 7 类清单（共 8 份、47 项，覆盖评测金标准引用的全部清单项）；`deploy/seed/contract-review/seed.py` + `contract_review/seed.py`（`make seed S=contract-review` 导入默认租户并激活，幂等）
  - 测试：`tests/unit/{test_checklists,test_checklist_runner}.py`、`tests/integration/test_checklists_integration.py`；`test_contract_routes.py` 把两个清单接口移出"未实现"列表
- 设计要点：
  - YAML 校验：pydantic `extra=forbid`，必填 id / name / description / locate_hints，清单项 ID 形如 `PUR-007` 且不可重复，contract_type 限 8 类；任何问题抛 30007（422），message 列出前 5 处（含字段路径，如 `items.1.name：缺少必填字段`），错误包络 data 仍为 null，符合契约。
  - 导入幂等：按（租户, 类型, 版本）upsert（PG `ON CONFLICT`），重写清单项；`activate=true` 时同类型其他版本自动取消激活。读取时以入库的 YAML 为准重新解析。
  - 定位：`locate_hints` 关键词计数（每词封顶 3 次，条标题命中 +2），可选叠加本合同条款向量相似度（`Embedder` Protocol，`Gateway.embed` 满足）；取 top-3 条。workflow 组装时（CR-18）决定是否开启向量。
  - 批量：默认每批 4 项，末批不足 3 项时与前一批合并或均分，保证每批 3 至 5 项；`Semaphore(4)` 并发；输出 `BatchVerdicts` 经 Gateway 的 JSON Schema 校验（risk / missing 必须带等级，ok / na 去掉等级），模型漏答的项单独补问一次；不存在的条款 ID 被过滤。失败只记"清单项 ID:错误码"，不记合同内容。
- 验证：
  - `make lint` ✅；`make contract-test` ✅；`make test-fast` ✅
  - `make test`（本机 infra）：382 passed，覆盖率 98%；清单集成测试 2 个（导入 / 激活 / 重复导入、种子幂等）通过
  - `make seed S=contract-review` 连续执行两次均成功，导入 8 份
- 完成标准逐条：YAML 导入校验（缺字段报错）✅ · 批量 3 至 5 项一次调用 ✅ · 输出走 Pydantic 校验 ✅ · FakeLLM 单测覆盖 risk / ok / missing / na ✅
- 开 PR 前自审（导入接口属于数据处理）：租户隔离（查询与 upsert 键都带 tenant_id）、角色（导入仅 legal_lead / admin）、`yaml.safe_load`、1MB 上限 ✅；补充修复：拒绝 YAML 锚点 / 别名（防止指数展开耗尽资源）、清单项上限 200（单独一个 fix commit）。
- 【人工事项】8 份清单中除原有 5 项外均为 AI 起草的开发用版本（文件头已注明），每类 5 到 6 项，远少于 PRD 的 20 到 40 项。请法务主管提供或审定正式清单，替换后重新 `make seed`。
- 新增依赖 / 配置 / 表字段：`CR_PROMPT_VERSIONS` 默认值加入 checklist_item；无新依赖
- 下一步：CR-13（法规库导入）

## 2026-12-12 · CR-13 法规库导入（mcp-law-search 数据部分）
- 状态：完成（用 fixture 完成；完整法规文本待人工放入，见待验证清单）
- 改动：`services/mcp-law-search/`：`alembic.ini`、`migrations/{env.py,script.py.mako,versions/0001_law_kb.py}`、`migrate.py`（原为空操作，改为 alembic upgrade）、`index/{splitter,tokens,importer}.py`、`seed.py`、`settings.py`（`law_version_tag`，已同步 `.env.example` 的 `MCPLAW_LAW_VERSION_TAG`）；`deploy/seed/law-kb/{seed.py,laws/_fixture_*.md,README.md}`；测试 `tests/unit/test_law_splitter.py`、`tests/integration/test_law_import_integration.py`；`test_skeleton.py` 中"迁移为空操作"的用例随行为变化改为检查迁移配置
- 设计要点：
  - 表结构按数据模型 §3：`law_kb.laws`、`law_kb.articles`（`tsv tsvector` + GIN，`embedding vector(1024)` + HNSW cosine）；validity 加 CHECK 约束；版本表放 law_kb；downgrade 删表、保留共用的 vector 扩展。
  - 切分：frontmatter 元数据 + `# 法规全称`；编 / 分编 / 章 / 节组成 `chapter_path`；"第X条之一" → `article_no` "133-1"；条号重复、内容为空、缺字段都报错。
  - tsv：jieba 搜索引擎模式分词、去标点，空格连接后 `to_tsvector('simple', …)`（技术设计 §5"jieba 预分词"）。
  - 幂等：laws 按 law_id upsert，articles 按 (law_id, article_no) upsert；内容未变保留原向量，变化则置空重算；文件中删掉的条文同步删除。tsv 先提交，embedding 分批生成、每批提交；没有 embed 端点或调用失败（20004 等）时只记数、不中断，下次导入补生成。
- 验证：
  - `make lint` ✅；`make test`（本机 infra）：407 passed，覆盖率 98%（新增单测 22 个、集成测试 3 个：导入幂等与向量、embed 失败保留 tsv、downgrade / upgrade）
  - 本机 `python -m mcp_law_search.migrate` + `make seed S=law-kb` 连续两次：法规 2 部、条文 11 条，结果一致（本机 .env 的 embed 端点是占位地址，向量未生成，按设计降级）
- 完成标准逐条：
  1. law_kb 迁移 ✅；`make seed S=law-kb` 幂等导入 ✅
  2. 按条切分（含"第X条之一"）✅、生成 tsv ✅ 与 embedding ✅（FakeLLM 1024 维验证；真实 bge-m3 待端点）
  3. 无法获取完整法规文本：云端网络不允许访问国家法律法规数据库，按 README 用 fixture 完成，待放入的文件已写入 README 与待验证清单 ✅
- 新增依赖：jieba 0.42.1（mcp-law-search，法规 BM25 预分词，已在 01-架构总览 依赖表中；无类型标注，mypy 中与 celery 一样 ignore_missing_imports）；alembic（mcp-law-search 迁移，与 contract-review 同版本线）
- 下一步：CR-14（混合检索）

## 2026-12-12 · PR 10（M3 第一批）合并后 main CI
- main CI run 48938511354（head 28b8c88）两个 job 均通过：lint / test-fast / contract-test ✅，make test（infra）✅

## 2026-12-12 · CR-14 混合检索
- 状态：完成（评测用开发语料达标；完整法规库上的 Recall@5 待重跑，见待验证清单）
- 改动：`services/mcp-law-search/src/mcp_law_search/index/hybrid.py`（`HybridSearcher`、`rrf`、`to_tsquery`）；`evals/contract-review/law_search.jsonl` 由 5 条扩充到 40 条；`contract_review/evals.py` 注册 law_search 子集（经 MCP 调 `search_law`，指标 recall@5 / mrr@10）；测试 `tests/unit/test_hybrid.py`、`tests/integration/test_hybrid_integration.py`、`contract-review/tests/unit/test_evals.py`（子集列表加 law_search，新增 target / 指标用例）
- 设计要点：
  - BM25：jieba 分词 OR 连接 → `to_tsquery('simple')`，`ts_rank_cd` 排序；SQL 全为字面量，查询只经绑定参数。
  - 向量：pgvector 余弦距离；两路各取 50 候选，RRF（k=60）融合，前 20 条 rerank 后截取 top_k。
  - 降级：embed / rerank 未配置或调用失败（AppError）时跳过该路，检索不报错。
  - 过滤：默认只返回现行有效；`include_invalid`、`levels` 过滤在 SQL 内完成。
- 验证：
  - `make lint` ✅；`make test-fast` ✅；mcp-law-search 全部测试（含集成）43 passed
  - 评测：本机起 mcp-law-search（只有 BM25，embed 端点为占位地址），`make eval P=contract-review SUBSET=law_search`：recall@5 = 0.975、mrr@10 = 0.828（40 条，≥ 0.85 / 0.70 ✅）
- 完成标准逐条：BM25 + 向量 RRF + rerank ✅（向量与 rerank 用 FakeLLM 在集成测试中走通）· law_search Recall@5 ≥ 0.85 ✅（开发语料只有 11 条，偏乐观；放入完整法规并配置 bge-m3 / reranker 后须重跑，已写入待验证清单）
- 坑：本机 `make up PROFILE=infra` 还会留着旧的 mcp-law-search 容器占用 8201，手动起新代码要换端口（评测时用 8211）。
- 新增依赖 / 配置：无（评测复用 `CR_MCP_LAW_URL` / `CR_MCP_LAW_TOKEN`）
- 下一步：CR-15

## 2026-12-12 · CR-15 MCP Server 封装
- 状态：完成
- 改动：`services/mcp-law-search/src/mcp_law_search/{service.py,tools.py,main.py}`；迁移 `0002_laws_replaced_by.py`（`law_kb.laws.replaced_by`，可 downgrade），切分器与导入器读写 `replaced_by`，fixture《合同法》补 `replaced_by`，`deploy/seed/law-kb/README.md` 与 `docs/design/数据模型.md` 同步；`docs/design/技术设计.md` 目录树与 §5 按实现更新（没有单独的 server.py，Server 在 `main.create_mcp` 中创建）
- 设计要点：
  - `create_mcp()` 改回 strict=True（工具签名与契约不一致时启动失败）；无参数调用时按 Settings 组装服务，供 `make contract-test` 使用。
  - 4 个工具：`search_law`（query 2～500 字、top_k 1～`MCPLAW_TOP_K_MAX`、levels 限 4 种）、`get_article`（article_no 形如 `585` / `133-1`，找不到返回 `found=false`）、`check_validity`（最多 50 条，法规名归一化后匹配，未收录返回"未收录"，已废止带 `replaced_by`）、`list_sources`。参数错误抛 10001，经 kit 转成 MCP 错误。
  - Bearer 鉴权与审计日志由 `adp_mcp_kit` 中间件提供（SK-10 已测），本任务的测试覆盖错误 token 被拒。
- 测试：`test_skeleton.py` 中"占位工具返回 10010"的用例随占位工具一起删除，由 `tests/unit/test_law_tools.py`（经 McpClient + ASGITransport 调 4 个工具、strict 启动、错误 token、参数校验）和 `tests/integration/test_law_tools_integration.py`（真实 PG：检索、取条文、效力核验、列表）替代，不是放宽测试。
- 验证：`make lint` ✅；`make contract-test` ✅；`make test-fast` ✅；mcp-law-search 全部测试 43 passed；本机 `python -m mcp_law_search.migrate` 升级到 0002、`make seed S=law-kb` 连续两次成功
- 完成标准逐条：strict=True ✅ · 4 个工具与 Schema 一致 ✅ · Bearer 鉴权 ✅ · 审计日志 ✅ · UC9 的 MCP Inspector 步骤写入待人工验收清单 ✅
- 新增依赖 / 配置 / 表字段：`law_kb.laws.replaced_by`（迁移 0002）；无新依赖
- 下一步：CR-16（单点审查 Agent）

## 2026-12-12 · CR-16 单点审查 Agent
- 状态：完成
- 改动：`domain/review/agent.py`（`ReviewAgent`、`AgentStep`、`AgentConclusion`、`ToolCallRecord`、`AgentRun`）；`domain/ports.py` 新增 `LawTools` Protocol 与 `LawToolError`；`infra/mcp_law_client.py`（`McpLawClient`）；`prompts/agent_system.v1.jinja2`；`settings.py` 与 `.env.example` 的 `CR_PROMPT_VERSIONS` 默认值加入 agent_system；测试 `tests/unit/test_agent.py`；技术设计 §3.5 补实现说明
- 设计要点：
  - 自建循环、每步结构化 JSON（不依赖原生 tool calling），每步都走 Gateway 的 Schema 校验与重试；最多 6 次工具调用，用完后要求直接给出当前最佳结论。
  - 5 个工具：search_law / get_article（MCP）、get_clause / search_contract（本合同，按字二元组重合打分）/ get_standard_clause（标准条款库未建，未配置时返回未找到）。
  - 工具调用记录（含工具返回的法条）保存在 `AgentRun.tool_calls`，CR-18 存入 workflow 状态；结论里的法规标题与效力以工具结果为准，未出现过的标"未核验"交给 CR-17。
  - 法规工具失败（含超时）不中断：告诉模型工具不可用、不要编造法条；参数错误回给模型；模型失败时不产出意见（workflow 保留清单结论）。
  - 日志只记清单项 ID、工具名序列、调用次数，不记参数与结果（可能含合同内容）。
- 验证：`make lint` ✅；`make test-fast` ✅（418 passed）；新增单测 8 个：检索 → 取法条 → 结论、步数耗尽、法规工具不可用、本地工具与参数错误、模型失败、Schema 校验、MCP 客户端映射与错误转换
- 完成标准逐条：最多 6 步 ✅ · 工具调用记录保存到状态 ✅（`AgentRun.tool_calls`，CR-18 写入 ReviewState）· fake MCP client 单测覆盖"检索→取法条→给结论"✅ 与"步数耗尽"✅
- 新增依赖 / 配置：无新依赖；`CR_PROMPT_VERSIONS` 默认值加 `agent_system`
- 下一步：CR-17（出处校验与汇总）

## 2026-12-12 · CR-17 出处校验与汇总
- 状态：完成
- 改动：`domain/review/citation.py`（`ContractText`、`verify_citations`、`check_quote`）、`domain/review/aggregate.py`（`dedupe`、`aggregate`）；测试 `tests/unit/test_citation_aggregate.py`；技术设计 §3.6 补实现说明
- 设计要点：
  - 原文引用：NFKC + 去空白 + 小写后，按"所引条款精确 → 全文精确 → 条款模糊 → 全文模糊"查找；命中后 quote 一律换成原文实际文本，模糊阈值 90（rapidfuzz `partial_ratio_alignment`），不足 6 字只认精确；都找不到丢弃并计 `citation_dropped`。
  - 法规引用：不在本任务工具记录中的删除，意见标 `law_unverified`。
  - 汇总：只输出 risk / missing；Agent 结论覆盖同项清单初审；同问题同位置去重（取高风险，同级 agent > checklist > rule），条款 / 法规并集；按等级、条款顺序排序；stats 与契约一致。
  - 日志只记来源与清单项 ID，不记 quote。
- 验证：`make lint` ✅；`make test-fast` ✅（429 passed）；新增单测 11 个
- 完成标准逐条：UC5 通过 ✅（`test_uc5_hallucinated_quote_dropped`：quote 不在原文的意见被丢弃，dropped = 1；写入 stats.citation_dropped 在 CR-18 集成测试中再验证）· 法规引用不在工具记录中时被移除并标 law_unverified ✅ · 去重规则单测 ✅
- 新增依赖 / 配置：无（rapidfuzz 已在 CR-07 引入）
- 下一步：CR-18（workflow 组装）

## 2026-12-12 · CR-18 workflow 组装与 checkpoint
- 状态：完成
- 改动：
  - `domain/review/nodes.py`（新增：9 个节点实现与 `ReviewDeps`）、`domain/review/workflow.py`（状态字段、`build_review_graph(checkpointer=…)`）、`domain/review/runner.py`（检查点续跑、stats 写回、结束后删除检查点）
  - `domain/ports.py`：`FileStore.get`、`ReviewStore` Protocol；`infra/repo_sqlalchemy.py`：`SqlReviewStore`（读合同 / 清单，写 parsed_ref、整体替换 findings）
  - `infra/checkpoint.py`（AsyncPostgresSaver，独立 psycopg 连接，search_path = lg_checkpoint）；迁移 `0003_langgraph_checkpoints.py`（可 downgrade）
  - `workers/tasks.py`：按 Settings 装配全部依赖（MinerU / mock、Gateway、MCP 法规客户端、`CR_AGENT_MAX_STEPS`、`CR_AGENT_MAX_ITEMS`），支持测试注入
  - 文档：技术设计 §3.1 / §3.2 补实现说明，数据模型补 lg_checkpoint 与 content_list.json，工程规范版本表补依赖
- 设计要点：
  - 大字段不进检查点：content_list 与 blocks + clauses 存 MinIO（`{tenant}/reviews/{task}/…`），状态只放键；意见按来源分键（出处校验需要整体替换）。
  - 续跑（UC7）：有检查点就从最近完成的节点继续，不重跑 parse、不重置 started_at；Celery 已配 acks_late + reject_on_worker_lost。
  - 结束后删除检查点（含条款原文），结果以 findings 表为准；最终意见整体替换写库，续跑幂等。
  - 失败策略：清单缺失只出规则意见；清单审查全部失败 → 任务失败 20004；单项 Agent 失败保留初审结论。
- 测试：`tests/unit/test_review_nodes.py`（完整图端到端、用户指定类型跳过识别、无清单、清单全部失败、UC7 内存检查点续跑）；`tests/integration/test_review_integration.py` 改为上传样例 docx（原先上传随机 pdf，在 mock 模式下真实 parse 节点会按设计报 30002，原用例只验证空节点图）并注入 FakeLLM / fake MCP，断言更严格（意见入库、排序、UC5、parsed_ref）；新增 UC7 集成测试（真实 PG 检查点，杀掉后续跑）
- 验证：`make lint` ✅；`make contract-test` ✅；`make test-fast` ✅；`make test`（本机 infra）：451 passed，覆盖率 98%
- 完成标准逐条：完整状态图跑通 ✅ · PostgresSaver 检查点 ✅ · UC7 集成测试通过 ✅（`test_uc7_resume_after_worker_killed`：checklist_review 中被杀，重新投递后 parse 调用 0 次、任务成功）· 进度按节点更新 ✅
- 开 PR 前自审（涉及数据处理）：读合同、清单、写意见都限定租户；日志只有 ID、计数和错误码；检查点含条款原文，任务结束即删除；新增 MinIO 中间文件归入 180 天保留清理范围（已写入数据模型 §5，清理任务属后续任务）。
- 新增依赖：`langgraph-checkpoint-postgres>=3.2.1,<3.3`（技术设计指定的检查点实现；3.3.0 两天前发布且把 orjson 换成新库 meteorjson，出于供应链谨慎暂不跟进）、`psycopg[binary]>=3.2,<4`（该检查点库的驱动，binary 版免装 libpq）
- 下一步：CR-19（findings 评测）

## 2026-12-12 · CR-19 findings 评测
- 状态：完成（真实模型评测待验，见待验证清单）
- 改动：`contract_review/evals.py`：`run_workflow_case`（进程内跑完整 workflow）、`model_findings_target`（真实模型 + 法规 MCP，findings 与 citation 共用结果）、新增 citation 子集与 `pass_rate` / `dropped_ratio_max` 指标；`tests/unit/test_evals.py`；评测与验收 §3 补实现说明
- 设计要点：匹配与 findings 指标沿用 CR-09 已按 §3 实现的 `finding_matches` / `_findings_scores`；合同类型与立场取自样例，避免把识别错误算进风险召回；报告按 `reviewed`、`tags` 分组。
- 测试：`test_run_workflow_case_and_metrics`（FakeLLM 跑 purchase-001：清单 / Agent / 规则意见、UC5 丢弃、law_unverified 不计入通过率、findings 与 citation 指标计算）；原 `test_unwired_targets_raise`（断言 findings target 抛"未实现"）随接入删除，改为 `test_findings_and_citation_use_workflow_target`
- 验证：`make lint` ✅；`make test-fast` ✅（437 passed）；本机 `make eval … SUBSET=findings --limit 2` 能跑通流程，因模型端点为占位地址，每个样例按设计报 20004，指标为 0
- 完成标准逐条：按 §3 匹配和指标 ✅ · 报告按 tags 分组 ✅ · 真实模型跑一次：云端无模型端点，按规程 §8 写入待验证清单 · 未达 baseline 时拆调优任务：待真实结果出来后执行
- 新增依赖 / 配置：无
- 下一步：M3 完成，等待 PR 合并；之后是 M4（CR-20 批注版 Word 导出）

## 2026-12-12 · PR 11（M3 第二批）合并
- PR 11 的 lint / test-fast / contract-test 通过后合并（集成 job 按 CI 配置只在 main 上跑）

## 2026-12-12 · CR-20 批注版 Word 导出
- 状态：完成
- 改动：`domain/export/docx_annotator.py`（新增）；`domain/review/nodes.py` 实现 export 节点、aggregate 写 locator；`domain/results.py`（新增 `ResultService.download_annotated`）；`domain/ports.py`（`ReviewStore.save_artifacts`、`ResultRepo`）；`infra/repo_sqlalchemy.py`（`SqlReviewStore.save_artifacts` upsert、`SqlResultRepo`）；`api/routes_reviews.py` 下载接口、`api/deps.py`；契约 annotated.docx 补 404 响应；`domain/review/citation.py` 公开 `block_ids`；CI 集成 job 安装 libreoffice-writer；技术设计 §4、数据模型 locator 说明
- 设计要点：见技术设计 §4"实现"。批注定位优先精确 quote（跨 run 拆分、保留格式），其次整段，缺失类挂标题；pdf 来源重建 docx；末尾汇总表；日志只记计数（exact / paragraph / fallback）。
- 测试：`tests/unit/test_export.py`（跨 run 精确拆分且加粗格式保留、整段与标题兜底、汇总表内容、依据提示、pdf 来源重建、下载 200 / 30006 / 跨租户 404）；`tests/integration/test_export_integration.py`（docx 来源与扫描 pdf 来源的产物经 LibreOffice headless 转 PDF 成功）；`test_review_integration` 增加经 API 下载、批注数 = 意见数、LibreOffice 转换；`test_contract_routes` 把下载接口移出"未实现"列表；`tests/conftest.py` 新增 `docx_to_pdf` fixture
- 验证：`make lint` ✅；`make contract-test` ✅；`make test-fast` ✅（445 passed）；相关集成测试 4 passed（本机 LibreOffice）
- 完成标准逐条：quote 跨 run 正确拆分 ✅ · pdf 来源生成新 docx ✅ · 末尾汇总表 ✅ · LibreOffice headless 转换集成测试 ✅
- 开 PR 前自审（下载接口涉及数据）：按租户查任务与产物；未成功结束不给下载；写审计；文件名不含合同标题（避免当事人名称进入响应头与日志）。
- 新增依赖 / 配置：无 Python 依赖；CI 集成 job 新增系统包 libreoffice-writer（仅测试用，运行时不需要）
- 下一步：CR-21（意见列表与反馈）

## 2026-12-12 · CR-21 意见反馈与查询接口
- 状态：完成
- 改动：契约先改（findings 列表补 404；feedback 补 400 / 404、`edited_text` maxLength 5000 及说明）；`domain/results.py`（`StoredFinding`、`Feedback`、`list_findings`、`feedback`）；`domain/ports.py`（`ResultRepo` 扩展）；`infra/repo_sqlalchemy.py`（`SqlResultRepo.list_findings` 用 DISTINCT ON 取最近一次反馈、`finding_exists`、`add_feedback`）；`api/routes_reviews.py`（列表）、`api/routes_feedback.py`、`api/schemas.py`；数据模型补反馈语义
- 设计要点：反馈追加保存（保留历史，PRD F10 用于评测集扩充），列表里的 `feedback` 取最近一次，满足"可覆盖修改"；edit 必须带非空 `edited_text`（10001 / 400）；意见与任务都按租户查，跨租户 404；每次反馈写审计 `feedback_<action>`；日志不记修改文本。
- 测试：`tests/unit/test_results_feedback.py`（列表与过滤、最近一次为准、edit 必填、跨租户 404）；`test_review_integration` 经 API 验证列表、过滤、反馈覆盖、400 / 404、数据库中保留两条历史；`test_contract_routes` 两个接口移出"未实现"列表
- 验证：`make lint` ✅；`make contract-test` ✅；`make test-fast` ✅；review 集成测试通过
- 完成标准逐条：契约测试通过 ✅ · 反馈可覆盖修改 ✅
- 新增依赖 / 配置 / 表字段：无
- 下一步：CR-22（回调与取消）

## 2026-12-12 · CR-22 回调与取消
- 状态：完成
- 改动：契约先改（`callback_url` 说明；cancel 补说明与 404 / 409；新增 `ReviewCallback` 回调体）；`api/schemas.py`（`callback_url` 校验为 http(s) URL）；`domain/ports.py`（`TaskRepo.cancel`、`CallbackNotifier`）；`domain/reviews.py`（`ReviewService.cancel`）；`domain/review/runner.py`（节点边界检查取消、结束后回调）；`infra/callback.py`（新增 `HttpCallbackNotifier`）；`infra/repo_sqlalchemy.py`（`SqlTaskRepo.cancel` 条件更新；`SqlTaskStateStore` 写状态加"非终态"条件）；`workers/tasks.py` 注入回调；`api/routes_reviews.py` 取消接口；技术设计 §6
- 设计要点：见技术设计 §6"实现"。取消与 worker 写状态都用条件更新，避免竞态下互相覆盖；回调至少一次，接收方按 task_id 幂等。
- 测试：`tests/unit/test_review_workflow.py` 新增取消服务（各非终态可取消、重复取消幂等、终态 409、跨租户 404）、取消接口、执行器在下一个节点边界停止且不覆盖 cancelled、结束后回调一次且重复投递不再回调、排队中取消也回调、签名针对原始 body 可验证、失败重试 3 次（1 / 2 / 4 秒）、不跟随重定向；`test_review_integration` 新增 UC8（真实 PG + MinIO 跑完整流程，回调 1 次且签名可验证）与执行中取消（经 API 取消后后续节点不执行、状态保持 cancelled、审计 1 条、检查点已删）
- 验证：`make lint` ✅；`make contract-test` ✅；`make test-fast` ✅（461 passed）；review 集成测试 4 passed
- 完成标准逐条：UC8 通过 ✅ · 取消后 worker 在下一个节点边界停止 ✅
- 开 PR 前自审（回调是对外请求，涉及安全）：签名针对实际发送的字节；不跟随重定向；超时 10 秒；日志不记 URL 路径与回调体；回调体只含状态与统计，不含合同内容。遗留风险：`callback_url` 可指向内网地址（SSRF），已写入"待人工决定"
- 新增依赖 / 配置：无（httpx 已是依赖；`CR_CALLBACK_SECRET` 已在 `.env.example`）
- 下一步：CR-23（日志脱敏与审计验收）

## 2026-12-12 · CR-23 日志脱敏与审计验收
- 状态：完成
- 改动：`packages/core/src/adp_core/logging.py`（新增 `safe_exc_info_processor` 替代 structlog 的 `format_exc_info`：异常只输出类型链与栈帧位置，不输出消息）；`domain/results.py`（查看意见列表写审计 `view_findings`）；工程规范 §5、技术设计 §6 审计说明
- 设计要点：排查时发现异常堆栈会带出异常消息，SQLAlchemy 错误消息含 SQL 参数（可能是条款原文、当事人名称），模型输出解析错误也可能带正文，因此在共享库统一处理；PRD 要求"审计日志记录谁看过哪份合同"，原来只有下载和反馈有审计，补上查看意见。
- 测试：`packages/core/tests/unit/test_logging.py` 新增异常链日志不含消息（`log.exception` 与 `exc_info=` 两种写法）；`test_review_integration` 新增 UC10：真实 PG + MinIO 跑完 UC1（上传、审查、查看、反馈、下载），同时采集 structlog 输出与根 logger（DEBUG，含第三方库）日志，断言不含样例合同正文（段落与表格）中任意连续 20 字，且审计含 upload_contract / create_review / view_findings / feedback_accept / download_annotated；`test_results_feedback` 断言查看写审计
- 验证：`make lint` ✅；`make contract-test` ✅；`make test` ✅（484 passed，含集成）
- 完成标准逐条：UC10 自动化测试通过 ✅（真实容器日志复核写入待人工验收清单）
- 开 PR 前自审（日志与审计属数据处理）：异常类型名与栈帧位置不含数据；审计只记 id 与动作；查看审计在读取后提交，不影响返回内容。
- 新增依赖 / 配置：无
- 下一步：M4 第一批开 PR；之后 CR-24（性能测试）

## 2026-12-12 · PR 12（M4 第一批）合并
- PR 12 的 lint / test-fast / contract-test 通过后合并（集成 job 按 CI 配置只在 main 上跑）

## 2026-12-12 · CR-24 性能测试脚本
- 状态：完成（AC1 正式结论待 2×4090 复测）
- 改动：`scripts/perf_contract.py`（新增）；`services/contract-review/tests/unit/test_perf_script.py`（新增）
- 设计要点：评测样例都只有 1～2 页，脚本以 purchase-001.docx 为底稿，在"其他"条款前插入 18 条虚构补充条款并分页（LibreOffice 渲染 20 页，`--save-sample` 可导出查看），"其他"条款顺延编号；每个任务追加随机编号避免上传去重。经 API 登录 → 上传 → 创建任务 → 轮询，耗时从上传开始计到终态；P50 / P95 用最近秩法；任一任务未成功或 P95 > `--p95-limit`（默认 300 秒）退出码为 1。
- 测试：百分位、样例条款编号与分页数、中文数字、MockTransport 驱动的 5 任务并发流程（样例互不相同）、超时、CLI 导出样例
- 验证：`make lint` ✅；新增单测 8 passed；本机实跑一次（见下）
- 当前环境结果：云端沙箱，CPU only，无模型端点，MinerU mock。本机运行中的 app 容器是 2026-12-11 构建的早期镜像（审查节点为空实现，云端拉不到 ghcr.io 无法重建），5 个任务全部 succeeded，P50 = P95 = 2.3 秒，只证明脚本流程可用，不代表真实审查耗时
- 完成标准逐条：并发 5 个 20 页任务并输出 P50 / P95 ✅ · 当前环境结果写 PROGRESS 并注明环境 ✅ · AC1 正式结论写入待人工验收清单 ✅
- 新增依赖 / 配置：无（httpx、python-docx 已在 workspace 中）
- 下一步：CR-25（前端审查页）

## 2026-12-12 · CR-25 审查页（第 1 步：后端接口）
- 状态：进行中（后端接口完成并提交；前端 web/ 与 compose 在第 2 步）
- 改动：契约先改（`GET /reviews/{task_id}/document` 与 Block / Clause / Document schema；合同列表、详情补说明）；`domain/contracts.py`（`list`、`get` 写审计 `view_contract`）；`domain/results.py`（`document` 写审计 `view_document`）；`domain/ports.py`（`ContractRepo.list`）；`domain/models.py`（`ReviewTask.parsed_ref`）；`infra/repo_sqlalchemy.py`（`SqlContractRepo.list`，关键字中 `%` `_` `\` 转义后 ILIKE）；`api/routes_contracts.py`、`api/routes_reviews.py`、`api/schemas.py`；`scripts/contract_test.py` 支持自引用 schema（条款树 children 引用自身时原实现无限递归）；技术设计 §11
- 设计要点：审查页左栏需要原文，原接口里没有；拆成单独的 document 接口（按任务取，和意见的 locator.block_ids 同源），只返回块 ID、类型、文本、页码与条款结构；合同详情不再返回条款树（契约描述原本写了"含条款树"，但 Contract schema 从未定义该字段），改为指向 document 接口
- 测试：上传用例单测新增列表（租户隔离、关键字、分页）与详情审计；结果单测新增 document（解析前 409、审计、跨租户 404）；`test_ops_scripts` 新增自引用 schema 比较；`test_review_integration` 新增列表 / 详情 / 原文接口集成测试（块 ID 覆盖意见定位、关键字通配符按字面匹配、审计）；`test_contract_routes` 三个接口移出"未实现"
- 验证：`make lint` ✅；`make contract-test` ✅；单测 313 passed；集成测试通过
- 开 PR 前自审（新增读接口涉及合同数据）：全部按租户查询；document 不返回 bbox 与条款正文副本；查看写审计；日志只记 id
- 下一步：CR-25 第 2 步（web/：Vite + React + TS，nginx 托管，compose 新增 contract-review-web）

## 2026-12-12 · CR-25 审查页（第 2 步：web/ 前端）
- 状态：进行中（前端完成并提交；镜像、compose 与 CI 在第 3 步）
- 改动：新增 `web/`（Vite 8 + React 19 + TypeScript 5.9 + ESLint 10，`package-lock.json` 锁定版本）；`src/api/schema.d.ts` 由 openapi-typescript 从契约生成；页面：登录、合同列表（上传即建任务、搜索、进行中自动刷新）、审查详情（左原文 / 右意见联动、风险过滤、采纳 / 驳回 / 修改、取消、下载）
- 设计要点：不引入路由和状态库（hash 路由 + useState，依赖最少）；意见定位优先 `locator.block_ids`，没有时按 quote 在原文块中查找（Agent 未给条款的意见也能定位）；解析完成前不请求原文；JWT 存 sessionStorage；文本只走 React 文本节点；下载文件名用 ASCII（无头 Chromium 会把中文文件名替换为 "download"）
- 新增依赖（前端，均为构建期）：react / react-dom 19.3.1；vite 8.4.2、@vitejs/plugin-react 6.3.1；typescript 5.9.3（openapi-typescript 与 typescript-eslint 尚不支持 TS 7）；eslint 10.17.0、typescript-eslint 8.75.0、eslint-plugin-react-hooks 7.1.1、@eslint/js、globals；openapi-typescript 7.13.0；vitest 5.1.2；@types/*。理由：人工决定"Vite + React + TS"的最小集合
- 验证：`npm run build` ✅；`npm run lint` ✅（0 warning）；`npm test` 4 passed；本机联调：当前代码的 API（uvicorn）+ vite dev server + Playwright 走完登录 → 上传 → 审查（FakeLLM 执行 workflow）→ 意见与原文高亮联动 → 采纳 → 过滤 → 下载（docx）→ 列表，浏览器控制台无错误
- 下一步：CR-25 第 3 步（deploy/Dockerfile.web、nginx 配置、compose 服务 contract-review-web 健康检查、CI 增加前端 job），之后 CR-26

## 2026-12-12 · CR-25 审查页（第 3 步：镜像、compose、CI）
- 状态：完成（CR-25 全部完成）
- 改动：`deploy/Dockerfile.web`、`deploy/web/nginx.conf`（新增）；`deploy/docker-compose.yml` 新增 `contract-review-web`（8180:8080，依赖 API healthy，wget `/healthz` 健康检查）；CI 新增 web job（`npm ci`、`check:api` 校验生成类型与契约一致、lint、test、build、镜像构建）；`.pre-commit-config.yaml` 的 end-of-file-fixer 排除生成文件 `web/src/api/schema.d.ts`（否则 check:api 永远不一致）；架构总览服务清单、技术设计 §11
- 验证：`npm run build` / `lint` / `test` / `check:api` ✅；`check_compose.py` ✅；`docker compose --profile app config` 含 contract-review-web ✅；本机用临时 Dockerfile（拷贝本地 dist，nginx 阶段与仓库一致）构建镜像，在 compose 中 `up --no-build contract-review-web` 后状态 healthy，容器 uid 101，安全头生效，经 8180 反向代理登录 API 成功
- 坑：云端沙箱的 docker build 容器内没有代理，`npm ci` 卡死（"Exit handler never called"），与 CR-01 构建 Python 镜像的情况相同；仓库 Dockerfile.web 原样构建交给 CI 的 web job 验证
- 完成标准逐条：登录、上传、任务列表、左右分栏联动、采纳 / 驳回、下载 ✅ · `npm run build` 与 `npm run lint` 通过 ✅ · compose 中 healthy ✅
- 开 PR 前自审（前端涉及认证与合同数据）：token 只放 sessionStorage，401 时清除并回到登录页；合同文本只作 React 文本节点渲染（无 innerHTML）；CSP 禁止外部脚本与被嵌入；同源代理不开 CORS
- 下一步：CR-26（交付文档）

## 2026-12-12 · CR-26 交付文档
- 状态：完成
- 改动：`docs/delivery/运维手册.md`、`docs/delivery/接口说明.md`（新增）
- 内容：运维手册含机器要求、首次部署、必改配置、服务端口、日常操作、备份、账号（SQL 增加账号）、法规库更新、清单更新、常见故障处理（按错误码与现象）、数据保留与审计；接口说明含约定、典型流程（curl 示例）、接口一览、任务状态、Finding 字段、回调与验签示例、错误码、法规检索 MCP
- 核对：文档中的命令与字段逐项对照代码与契约；账号 SQL 在本机数据库实测（auth.users 的 is_active 无数据库默认值，必须显式写 true；argon2id 哈希含 `$`，改用带引号的 heredoc），插入后经 API 登录成功并删除测试账号
- 发现的现状限制（已写入文档"当前版本"说明，作为后续任务候选）：没有账号管理界面与接口；`CR_RETENTION_DAYS` 只有配置，自动清理任务未实现
- 完成标准逐条：部署 ✅ · 法规库更新 ✅ · 清单更新 ✅ · 常见故障处理 ✅
- 新增依赖 / 配置：无
- 下一步：M4 第二批开 PR

## 2026-12-12 · M4 第二批收尾验证
- `make lint` ✅；`make contract-test` ✅；`make test`（含集成）492 passed、2 skipped ✅；web：build / lint / test / check:api ✅
- 修复：UC10 测试用 capfd 采集日志，结束后 structlog 仍绑定在已关闭的流上，排在它后面、且在 create_app 之前写日志的集成测试报 "I/O operation on closed file"（单独跑不出现）。`tests/conftest.py` 加 autouse fixture，每个测试开始时把日志重新指向当前 stdout
- 说明：`make test` 中的 2 个 skipped 是 `test_contract_routes` 里"未实现接口返回 501"的参数化用例：契约中的接口已全部实现，参数集为空，pytest 自动标为 skipped，不是新增的跳过
