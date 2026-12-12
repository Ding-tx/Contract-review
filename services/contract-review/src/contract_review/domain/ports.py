"""domain 依赖的外部能力（Protocol），由 infra 实现、api/deps.py 装配。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, TypeVar
from uuid import UUID

from pydantic import BaseModel

from contract_review.domain.models import AuditEvent, Contract, ReviewTask, TaskStatus

if TYPE_CHECKING:
    from contract_review.domain.checklists import Checklist, ChecklistSpec
    from contract_review.domain.findings import Finding
    from contract_review.domain.results import Feedback, StoredFinding

T = TypeVar("T", bound=BaseModel)
Message = dict[str, Any]


class FileStore(Protocol):
    """对象存储（adp_core.storage.Storage 满足此接口）。"""

    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        """写入对象。"""
        ...

    async def get(self, key: str) -> bytes:
        """读取对象。"""
        ...

    async def delete(self, key: str) -> None:
        """删除对象。"""
        ...


class DuplicateContractError(Exception):
    """同租户同 sha256 的合同已存在（并发上传时由唯一约束触发）。"""


class ContractRepo(Protocol):
    """合同持久化。"""

    async def get(self, tenant_id: UUID, contract_id: UUID) -> Contract | None:
        """按 ID 查询（限定租户）。"""
        ...

    async def find_by_sha256(self, tenant_id: UUID, sha256: str) -> Contract | None:
        """按文件哈希查询。"""
        ...

    async def add(self, contract: Contract) -> Contract:
        """新增；唯一约束冲突抛 ``DuplicateContractError``。返回含数据库默认值的实体。"""
        ...

    async def list(
        self, tenant_id: UUID, *, page: int, page_size: int, keyword: str | None = None
    ) -> tuple[list[Contract], int]:
        """按上传时间倒序分页，返回（本页、总数）。"""
        ...


class TaskRepo(Protocol):
    """审查任务持久化。"""

    async def add(self, task: ReviewTask) -> ReviewTask:
        """新增任务。"""
        ...

    async def get(self, tenant_id: UUID, task_id: UUID) -> ReviewTask | None:
        """按 ID 查询（限定租户）。"""
        ...

    async def fail(self, task_id: UUID, error_code: int, error_message: str) -> None:
        """把任务标为失败（如投递失败）。"""
        ...

    async def cancel(self, tenant_id: UUID, task_id: UUID) -> bool:
        """未结束的任务置为 cancelled（原子条件更新）；任务已结束时返回 False。"""
        ...


class TaskStateStore(Protocol):
    """worker 侧的任务状态读写（worker 只拿到 task_id，不限定租户）。每次调用自行提交。"""

    async def load(self, task_id: UUID) -> ReviewTask | None:
        """读取任务。"""
        ...

    async def mark_started(self, task_id: UUID, status: TaskStatus, progress: int) -> None:
        """进入执行：写 started_at、状态与进度。"""
        ...

    async def set_progress(self, task_id: UUID, status: TaskStatus, progress: int) -> None:
        """节点完成后更新状态与进度。"""
        ...

    async def mark_finished(
        self,
        task_id: UUID,
        status: TaskStatus,
        *,
        progress: int | None = None,
        stats: dict[str, Any] | None = None,
        error_code: int | None = None,
        error_message: str | None = None,
    ) -> None:
        """结束：写 finished_at 与结果；progress 为 None 时保留当前进度。"""
        ...


class TaskQueue(Protocol):
    """异步执行审查任务（Celery 实现）。"""

    def enqueue(self, task_id: UUID, trace_id: str) -> None:
        """投递任务。"""
        ...


class AuditLog(Protocol):
    """审计日志。"""

    async def record(self, event: AuditEvent) -> None:
        """写入一条审计记录。"""
        ...


class UnitOfWork(Protocol):
    """事务边界。"""

    async def commit(self) -> None:
        """提交。"""
        ...

    async def rollback(self) -> None:
        """回滚。"""
        ...


ContentList = list[dict[str, Any]]
"""MinerU content_list：每项至少有 type、page_idx，文本类有 text，表格有 table_body。"""


class Parser(Protocol):
    """文档解析（MinerU 或 mock），返回 content_list；失败抛 AppError(30002)。"""

    async def parse(self, data: bytes, file_type: str, filename: str) -> ContentList:
        """解析一个文件。"""
        ...


class LLMClient(Protocol):
    """结构化输出的模型调用（infra.llm.GatewayLLM 基于 adp_llm.Gateway 实现）。

    ``model`` 为逻辑模型名（chat-main / chat-fast）；``name`` 用于 trace 与用量统计。
    输出不符合 ``response_model`` 时由实现负责重试，最终失败抛 AppError(20002)。
    """

    async def structured(
        self, model: str, messages: list[Message], response_model: type[T], *, name: str
    ) -> T:
        """返回校验后的结构化结果。"""
        ...


class PromptRenderer(Protocol):
    """Prompt 模板渲染（adp_llm.PromptRegistry 满足此接口）。"""

    def render(self, name: str, version: str = "v1", **variables: Any) -> str:
        """渲染 ``<name>.<version>.jinja2``。"""
        ...


class ChecklistRepo(Protocol):
    """审查清单持久化。"""

    async def upsert(self, checklist: Checklist, source_yaml: str) -> Checklist:
        """按（租户, 类型, 版本）新增或覆盖清单项。

        返回入库后的清单；已存在时沿用原 ID 与激活状态。
        """
        ...

    async def activate(self, tenant_id: UUID, contract_type: str, checklist_id: UUID) -> None:
        """把该清单设为该类型唯一的激活版本。"""
        ...

    async def list(self, tenant_id: UUID) -> list[Checklist]:
        """租户全部清单。"""
        ...

    async def get_active(self, tenant_id: UUID, contract_type: str) -> Checklist | None:
        """某类型当前激活的清单。"""
        ...


class LawToolError(Exception):
    """法规检索工具调用失败（连接、超时或工具返回错误）；message 不含合同内容。"""


class LawTools(Protocol):
    """法规检索 MCP 工具（infra.mcp_law_client 基于 adp_mcp_kit.McpClient 实现）。

    失败一律抛 ``LawToolError``，由单点审查 Agent 告诉模型"工具不可用"后继续。
    """

    async def search_law(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """``search_law`` 的 results（契约 mcp-law-search.tools.json）。"""
        ...

    async def get_article(self, law_id: str, article_no: str) -> dict[str, Any]:
        """``get_article`` 的返回；找不到时 ``found`` 为 false。"""
        ...


class ReviewStore(Protocol):
    """worker 执行审查时的数据读写（不限定请求租户，调用方传入任务的租户）。每次调用自行提交。"""

    async def load_contract(self, tenant_id: UUID, contract_id: UUID) -> Contract | None:
        """读取任务对应的合同。"""
        ...

    async def save_parse_result(self, task_id: UUID, parsed_ref: str, segment_quality: str) -> None:
        """记录解析结果的对象键与切分质量（review_tasks.parsed_ref / segment_quality）。"""
        ...

    async def load_checklist(
        self, tenant_id: UUID, contract_type: str, version: str | None
    ) -> ChecklistSpec | None:
        """指定版本的清单；``version`` 为空时取该类型的激活版本。没有时返回 None。"""
        ...

    async def replace_findings(
        self, tenant_id: UUID, task_id: UUID, findings: list[Finding]
    ) -> None:
        """用最终意见整体替换该任务的意见（续跑时幂等），``sort_order`` 按列表顺序。"""
        ...

    async def save_artifacts(
        self, tenant_id: UUID, task_id: UUID, annotated_docx_key: str, summary_json_key: str
    ) -> None:
        """记录导出产物的对象键（review_artifacts，按任务覆盖）。"""
        ...


class ResultRepo(Protocol):
    """审查结果查询与反馈（限定租户）。"""

    async def annotated_key(self, tenant_id: UUID, task_id: UUID) -> str | None:
        """批注版 docx 的对象键；没有产物时为 None。"""
        ...

    async def list_findings(
        self, tenant_id: UUID, task_id: UUID, risk_level: str | None = None
    ) -> list[StoredFinding]:
        """任务的意见（按 sort_order），附最近一次反馈。"""
        ...

    async def finding_exists(self, tenant_id: UUID, finding_id: UUID) -> bool:
        """意见是否存在（限定租户）。"""
        ...

    async def add_feedback(self, tenant_id: UUID, feedback: Feedback) -> None:
        """追加一条反馈（保留历史，最近一次为当前状态）。"""
        ...


class CallbackNotifier(Protocol):
    """任务结束回调（infra.callback.HttpCallbackNotifier 实现）。失败只记日志，不抛出。"""

    async def notify(self, task: ReviewTask) -> bool:
        """POST 到 ``task.callback_url``；返回是否送达（2xx）。"""
        ...
