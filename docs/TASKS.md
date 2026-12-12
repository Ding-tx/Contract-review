# TASKS · 合同初审助手（contract-review）

> 推进规则见 `docs/04-AI长程协作规程.md`。粒度 1–3 小时。状态：`[ ]` `[~]` `[x]` `[!]` `[-]`。
> 路径简写：SVC = `services/contract-review/`。所有"参考"都是仓库内路径。
> 总验收：PRD §5 AC1–AC9 全部通过（手动项写入 PROGRESS 待人工验收清单并由人确认），`make eval P=contract-review` 达到 baseline，打 tag `v1.0`。

## 阶段 0：仓库骨架与共享库

> 阶段验收：`make setup && make lint && make test-fast` 全绿；`make up PROFILE=infra` 全部就绪；打 tag `v0.1-skeleton`。
> 仓库中已经存在：CLAUDE.md、AGENTS.md、Makefile、pyproject.toml、.env.example、.gitignore、.pre-commit-config.yaml、deploy/、contracts/、evals/、docs/。不要删除或重写它们，只按任务补充。

### M0.1 工具链
- [x] **SK-01 初始化 workspace 与 git**
  - 依赖：无
  - 文件范围：`uv.lock`（生成）、`scripts/__init__.py`
  - 参考：docs/02-工程规范.md §1
  - 完成标准：
    1. `git init`（若尚未初始化），首个 commit 只包含现有文档与配置
    2. `uv sync --all-packages` 成功并提交 `uv.lock`
    3. `make lint`、`make test-fast` 在没有任何代码时通过
- [x] **SK-02 创建共享包骨架**
  - 依赖：SK-01
  - 文件范围：`packages/core/`、`packages/llm/`、`packages/mcp_kit/`、`packages/eval_kit/`
  - 参考：docs/02-工程规范.md §1、根 pyproject.toml 的 `[tool.importlinter]`
  - 完成标准：
    1. 每个包有 `pyproject.toml`（hatchling、src 布局）、`src/<导入名>/__init__.py`、`tests/unit/test_import.py`
    2. `make lint` 通过（含 lint-imports）
    3. 临时写一个违反契约的 import，确认 `lint-imports` 报错后删除，过程写入 PROGRESS
- [x] **SK-03 回填版本表**
  - 依赖：SK-02
  - 文件范围：`docs/02-工程规范.md` §2
  - 完成标准：锁定版本列与 `uv.lock` 一致

### M0.2 adp_core
- [x] **SK-04 Settings**
  - 文件范围：`packages/core/src/adp_core/settings.py`、`scripts/check_env_example.py`、`scripts/check_env.py`
  - 参考：docs/02-工程规范.md §4、docs/03-部署规范.md §6
  - 完成标准：
    1. `BaseServiceSettings` 含公共字段；子类可声明自己的 env_prefix
    2. `check_env_example.py` 能发现 Settings 有而 `.env.example` 缺的字段（单测）
    3. `check_env.py` 在 `ENV=prod` 且存在 `change-me` 时退出码 1（单测）
- [x] **SK-05 日志与 trace**
  - 文件范围：`adp_core/logging.py`、`adp_core/fastapi/middleware.py`
  - 参考：docs/02-工程规范.md §5
  - 完成标准：JSON 日志含必带字段；中间件生成或透传 `X-Trace-Id`；脱敏 processor 对规定键生效（单测断言输出）
- [x] **SK-06 错误码、响应包络、基础 app**
  - 文件范围：`adp_core/errors.py`、`adp_core/fastapi/{handlers.py,app.py}`
  - 参考：docs/02-工程规范.md §6、docs/03-部署规范.md §4
  - 完成标准：
    1. `AppError(10004)` → HTTP 404 + 包络；未知异常 → 500 且响应不含堆栈
    2. `create_base_app(readiness_checks=[...])` 提供 /healthz、/readyz；任一检查失败 /readyz 返回 503 并列出失败项
- [x] **SK-07 数据库、对象存储**
  - 文件范围：`adp_core/db.py`、`adp_core/storage.py`、`adp_core/testing.py`
  - 完成标准：
    1. async engine、session 依赖、按 schema 的 DeclarativeBase 工厂
    2. storage 提供 put/get/presign/delete，并有内存实现 `InMemoryStorage` 供单测
    3. 集成测试：在 `adp_test` 库建表读写成功（`@pytest.mark.integration`）
- [x] **SK-08 认证**
  - 文件范围：`adp_core/auth/`（模型、迁移辅助、路由工厂、依赖）
  - 参考：docs/02-工程规范.md §7
  - 完成标准：
    1. `make_auth_router()` 提供 `POST /api/v1/auth/login`；`require_role(...)` 依赖
    2. `ensure_bootstrap_admin(session, settings)` 幂等
    3. 服务间静态 token 校验依赖 `require_service_token(env_name)`
    4. 单测覆盖：正确登录、错误密码、过期 token、角色不足

### M0.3 adp_llm 与 adp_mcp_kit
- [x] **SK-09 模型网关与 FakeLLM**
  - 文件范围：`packages/llm/src/adp_llm/{gateway.py,fake.py,prompts.py,tokens.py}`
  - 参考：docs/02-工程规范.md §9.1 §11 §12、docs/adr/ADR-0002
  - 完成标准：
    1. `Gateway.chat(model, messages, tools=None, response_model=None)`、`Gateway.embed(texts)`、`Gateway.rerank(query, docs)`
    2. 逻辑名经 `ADP_LLM_ENDPOINTS` 映射；超时抛 20001；结构化输出失败重试 1 次后抛 20002；并发受 `ADP_LLM_MAX_CONCURRENCY` 限制
    3. FakeLLM 实现 §9.1 的 fixture 格式并记录调用
    4. `PromptRegistry` 按包和版本渲染 Jinja2
    5. `LANGFUSE_ENABLED=true` 时上报，false 时不导入 langfuse
- [x] **SK-10 MCP 工具包**
  - 文件范围：`packages/mcp_kit/src/adp_mcp_kit/{server.py,client.py,auth.py,audit.py,testing.py}`
  - 参考：docs/adr/ADR-0003
  - 完成标准：
    1. `create_mcp_app(name, tools_schema_path, strict=True)` 返回可挂载到 FastAPI 的 Streamable HTTP 应用，启动时校验已注册工具与 Schema 文件一致；`strict=False` 时只告警（服务骨架阶段使用，工具全部实现后必须改回 True）
    2. Bearer Token 鉴权、审计日志
    3. `McpClient(url, token).call(tool, args)` 透传 trace_id，超时可配
    4. `assert_tools_match()` 可用于契约测试

### M0.4 adp_eval_kit、脚本与部署
- [x] **SK-11 评测运行器**
  - 文件范围：`packages/eval_kit/src/adp_eval_kit/{dataset.py,registry.py,runner.py,metrics.py,report.py,cli.py}`
  - 参考：docs/02-工程规范.md §10
  - 完成标准：读取 `evals/registry.yaml`；运行指定项目 / 子集；按 group_by 分组汇总；输出 json + md 报告；与 baseline 比较并设置退出码；支持并发与 `--limit N` 快速冒烟
- [x] **SK-12 运维脚本**
  - 文件范围：`scripts/{wait_healthy.py,seed.py,contract_test.py,check_compose.py}`
  - 参考：docs/03-部署规范.md §3 §5、docs/02-工程规范.md §9.2
  - 完成标准：
    1. `wait_healthy.py` 行为符合部署规范 §3
    2. `seed.py <svc>` 执行 `deploy/seed/<svc>/` 下的导入（约定入口 `deploy/seed/<svc>/seed.py:main`）
    3. `contract_test.py` 实现工程规范 §9.2；当前没有服务时输出"无服务"并退出 0
    4. `check_compose.py` 断言所有自建服务非 root、长期服务都有 healthcheck
- [x] **SK-13 infra 一键启动**
  - 文件范围：`deploy/docker-compose.yml`（只调整 infra 段）、`deploy/init/`
  - 完成标准：docs/03-部署规范.md §8 清单全部满足（没有 Docker 时按规程 §8 记录待验）
- [x] **SK-14 CI**
  - 文件范围：`.github/workflows/ci.yml`
  - 完成标准：PR 上跑 lint、test-fast、contract-test；main 分支额外起 infra 跑 `make test`

## 阶段 1：合同初审助手

> 阶段验收：同文件头"总验收"。

### M1 服务骨架与上传（验收：能上传合同并在 MinIO 看到文件，任务进入 pending）
- [x] **CR-01 创建服务与 compose 条目**
  - 依赖：无
  - 文件范围：`services/contract-review/`（pyproject、src 骨架、main.py、settings.py、migrate.py、workers/celery_app.py）；`services/mcp-law-search/` 最小骨架（main.py 提供 /healthz、/readyz，/mcp 以 strict=False 启动、暂不注册工具，migrate.py 暂为空操作），保证 compose 的 app profile 能整体启动
  - 参考：docs/02-工程规范.md §3、docs/01-架构总览.md §4、`deploy/docker-compose.yml` 中已写好的 contract-review-* 服务
  - 完成标准：
    1. `make up PROFILE=app`（`CR_MINERU_MODE=mock`）后 contract-review-api、worker healthy（含 mcp-law-search 最小骨架）
    2. `/readyz` 检查 PG、Redis、MinIO
    3. 登录接口可用，bootstrap 管理员可登录
    4. 把新模块加入根 pyproject 的 importlinter `root_packages`，并取消注释对应的待启用契约；`make lint` 通过
- [x] **CR-02 数据模型与迁移**
  - 依赖：CR-01
  - 文件范围：`SVC/src/contract_review/infra/orm.py`、`SVC/migrations/`
  - 参考：docs/design/数据模型.md §2
  - 完成标准：`make migrate S=contract-review` 建出全部表；`alembic downgrade base` 可回退；集成测试覆盖一次 upgrade/downgrade
- [x] **CR-03 契约落地与契约测试**
  - 依赖：CR-01
  - 文件范围：`SVC/src/contract_review/api/`（路由占位与 schemas.py）
  - 参考：`contracts/contract-review/openapi.yaml`、docs/02-工程规范.md §9.2
  - 完成标准：契约中所有路由已注册，未实现的返回 501 + code 10010；`make contract-test` 通过
- [x] **CR-04 合同上传接口**
  - 依赖：CR-02、CR-03
  - 文件范围：`SVC/src/contract_review/api/routes_contracts.py`、`SVC/src/contract_review/domain/models.py`、`SVC/src/contract_review/infra/repo_sqlalchemy.py`（对象存储直接用 adp_core.storage）
  - 完成标准：AC7 三种非法输入单测通过；同文件重复上传返回同一 contract_id；文件写入 MinIO 约定路径；审计日志写入
- [x] **CR-05 审查任务创建与 Celery 骨架**
  - 依赖：CR-04
  - 文件范围：`SVC/src/contract_review/api/routes_reviews.py`、`SVC/src/contract_review/workers/celery_app.py`、`SVC/src/contract_review/workers/tasks.py`、`SVC/src/contract_review/domain/review/workflow.py`（空节点）
  - 完成标准：创建任务 → worker 执行一个只有空节点的图 → 状态流转到 succeeded；状态查询接口返回 progress

### M2 解析与结构化（验收：segmentation F1 ≥ 0.95）
- [x] **CR-06 MinerU 客户端与 mock**
  - 依赖：CR-05
  - 文件范围：`SVC/src/contract_review/infra/mineru_client.py`、`SVC/src/contract_review/infra/fake_parser.py`
  - 文件范围补充：`scripts/make_fake_parsed.py`
  - 参考：docs/design/技术设计.md §2.1、§9
  - 完成标准：
    1. mock 模式读取 `evals/contract-review/files/<case_id>.parsed.json`
    2. real 模式按技术设计 §9 调用；没有 MinerU 服务时 real 模式只写单测（用 httpx MockTransport），集成验证写入待验证清单
    3. 超时与错误转 30002
    4. `make_fake_parsed.py` 能从 docx 生成 content_list 格式的 parsed.json
- [x] **CR-07 normalize 与 docx 段落对齐**
  - 依赖：CR-06
  - 文件范围：`SVC/src/contract_review/domain/parsing/normalize.py`、`SVC/src/contract_review/domain/parsing/locator.py` 及测试
  - 完成标准：对 3 份样例 docx，Block 对齐到 paragraph_idx 的成功率 ≥ 95%；页眉页脚被去除
- [x] **CR-08 条款树切分**
  - 依赖：CR-07
  - 文件范围：`SVC/src/contract_review/domain/parsing/segmenter.py` 及测试
  - 完成标准：覆盖 6 种编号体系的单测；跳号和混用时降级并设置 segment_quality；segmentation 评测 F1 ≥ 0.95
- [x] **CR-09 评测接入 segmentation 与 classify**
  - 依赖：CR-08
  - 文件范围：`SVC/src/contract_review/evals.py`、`evals/contract-review/`
  - 参考：docs/design/评测与验收.md、`evals/contract-review/files/README.md`
  - 完成标准：
    1. 构造 ≥ 10 份虚构合同（docx 与 pdf 都有，覆盖评测与验收 §5 所需文件）及 parsed.json
    2. segmentation、classify 两个子集完成标注并注册；`make eval P=contract-review SUBSET=segmentation` 输出报告
    3. findings 子集由 AI 起草金标准，标注 `"reviewed": false`；评测报告区分 reviewed / 未 reviewed 两组。金标准人工审核是并行的人工事项，不阻塞后续任务

### M3 审查 workflow（验收：findings 评测达到 baseline，UC3/UC4/UC5 通过）
- [x] **CR-10 合同类型识别**（真实模型评测待验）
  - 依赖：CR-08
  - 文件范围：`SVC/src/contract_review/domain/classify.py`、`SVC/src/contract_review/prompts/classify.v1.jinja2`
  - 完成标准：FakeLLM 单测；真实模型 classify 准确率 ≥ 0.92（eval 结果写 PROGRESS）
- [x] **CR-11 确定性规则**
  - 依赖：CR-08
  - 文件范围：`SVC/src/contract_review/domain/rules/*.py`
  - 参考：docs/design/技术设计.md §3.3
  - 完成标准：中文大写金额解析覆盖"万/亿/角/分/整"；UC3 通过；每条规则至少 5 个单测
- [x] **CR-12 清单导入与清单驱动审查**
  - 依赖：CR-10
  - 文件范围：`SVC/src/contract_review/api/routes_checklists.py`、`SVC/src/contract_review/domain/review/checklist_runner.py`、`SVC/src/contract_review/prompts/checklist_item.v1.jinja2`、`deploy/seed/contract-review/checklists/`
  - 完成标准：YAML 导入校验（缺字段报错）；批量 3–5 项一次调用；输出走 Pydantic 校验；FakeLLM 单测覆盖 risk/ok/missing/na 四种结论
- [x] **CR-13 法规库导入（mcp-law-search 数据部分）**（完整法规文本待人工放入）
  - 依赖：阶段 0
  - 文件范围：`services/mcp-law-search/`（骨架、migrate.py、migrations/、index/）、`deploy/seed/law-kb/`
  - 参考：`deploy/seed/law-kb/README.md`、docs/design/数据模型.md §3
  - 完成标准：
    1. law_kb 迁移；`make seed S=law-kb` 幂等导入
    2. 按条切分（处理"第X条之一"）、生成 tsv 与 embedding
    3. 无法获取完整法规文本时，按 README 用 fixture 完成，并在 PROGRESS 待人工清单中写明需要放入的文件
- [x] **CR-14 混合检索**
  - 依赖：CR-13
  - 文件范围：`services/mcp-law-search/src/mcp_law_search/index/hybrid.py` 及测试
  - 完成标准：BM25 + 向量 RRF + rerank；law_search 评测 Recall@5 ≥ 0.85
- [x] **CR-15 MCP Server 封装**
  - 依赖：CR-14
  - 文件范围：`services/mcp-law-search/src/mcp_law_search/{server.py,tools.py,main.py}`
  - 参考：`contracts/mcp-law-search/mcp-law-search.tools.json`、docs/design/技术设计.md §5
  - 完成标准：strict 改回 True；4 个工具与 Schema 一致（`make contract-test`）；Bearer 鉴权；审计日志；UC9 的 MCP Inspector 步骤写入待人工验收清单
- [x] **CR-16 单点审查 Agent**
  - 依赖：CR-12、CR-15
  - 文件范围：`SVC/src/contract_review/domain/review/agent.py`、`SVC/src/contract_review/infra/mcp_law_client.py`、`SVC/src/contract_review/prompts/agent_system.v1.jinja2`
  - 参考：docs/design/技术设计.md §3.5
  - 完成标准：最多 6 步；工具调用记录保存到状态；用 fake MCP client 的单测覆盖"检索→取法条→给结论"路径和"步数耗尽"路径
- [x] **CR-17 出处校验与汇总**
  - 依赖：CR-16
  - 文件范围：`SVC/src/contract_review/domain/review/citation.py`、`SVC/src/contract_review/domain/review/aggregate.py`
  - 完成标准：UC5 通过；法规引用不在工具记录中时被移除并标 law_unverified；去重规则单测
- [x] **CR-18 workflow 组装与 checkpoint**
  - 依赖：CR-11、CR-17
  - 文件范围：`SVC/src/contract_review/domain/review/workflow.py`、`SVC/src/contract_review/workers/tasks.py`
  - 完成标准：完整状态图跑通；PostgresSaver 检查点；UC7 集成测试通过；进度百分比按节点更新
- [x] **CR-19 findings 评测**（真实模型评测待验）
  - 依赖：CR-18
  - 文件范围：`SVC/src/contract_review/evals.py`
  - 完成标准：按评测与验收 §3 实现匹配和指标；报告按 tags 分组；真实模型跑一次，结果写 PROGRESS。未达 baseline 时拆出调优任务（CR-19a…）而不是改阈值

### M4 导出、反馈与交付（验收：AC1、AC5、AC8 通过）
- [x] **CR-20 批注版 Word 导出**
  - 依赖：CR-18
  - 文件范围：`SVC/src/contract_review/domain/export/docx_annotator.py`、`SVC/src/contract_review/api/routes_reviews.py`（下载接口）
  - 完成标准：quote 跨 run 时正确拆分；pdf 来源生成新 docx；末尾汇总表；LibreOffice headless 转换成功的集成测试
- [x] **CR-21 意见反馈与查询接口**
  - 依赖：CR-18
  - 文件范围：`SVC/src/contract_review/api/routes_feedback.py`、`SVC/src/contract_review/api/routes_reviews.py`（findings 列表）
  - 完成标准：契约测试通过；反馈可覆盖修改
- [x] **CR-22 回调与取消**
  - 依赖：CR-18
  - 完成标准：UC8 通过；取消后 worker 在下一个节点边界停止
- [x] **CR-23 日志脱敏与审计验收**
  - 完成标准：UC10 自动化测试通过
- [x] **CR-24 性能测试**
  - 文件范围：`scripts/perf_contract.py`
  - 完成标准：脚本对 `evals/contract-review/files/` 中 20 页样例并发提交 5 个任务，输出 P50/P95；当前环境的结果写 PROGRESS 并注明环境（GPU 型号或 remote 端点）。AC1 的正式结论需在 2×4090 上复测，写入待人工验收清单
- [ ] **CR-25 前端审查页（最小可用）**
  - 文件范围：`web/`、`deploy/docker-compose.yml`（新增 contract-review-web）
  - 参考：docs/design/技术设计.md §11
  - 完成标准：登录、上传、任务列表、左右分栏联动、采纳 / 驳回、下载；`npm run build` 与 `npm run lint` 通过；compose 中 healthy
- [ ] **CR-26 交付文档**
  - 文件范围：`docs/delivery/运维手册.md`、`docs/delivery/接口说明.md`
  - 完成标准：包含部署、法规库更新、清单更新、常见故障处理


## 新增任务（AI 在此追加执行中发现的任务，格式同上，ID 用 CR-9xx）
- [ ] **CR-901 外部系统用服务 token 调用业务接口**
  - 依赖：CR-05
  - 来源：CR-03 发现。PRD §2 有"外部系统（服务 token）通过 API 提交合同、回调获取结果"，但 `.env.example` 没有 contract-review 的调用方 token 变量，业务路由目前只接受 JWT（admin / legal_lead / legal_staff）。
  - 文件范围：`SVC/src/contract_review/api/roles.py`、`SVC/src/contract_review/settings.py`、`.env.example`
  - 完成标准：新增 `CR_SERVICE_TOKENS`（逗号分隔）；上传、创建任务、查询任务三个接口同时接受 JWT 与服务 token（`uploaded_by` / `created_by` 取固定服务用户 ID）；单测覆盖两种凭证与错误 token 401
