"""CR-18：完整状态图（FakeLLM + fake MCP + 内存存储），含 UC5 与 UC7（内存检查点续跑）。"""

import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from adp_core.errors import AppError
from adp_core.storage import InMemoryStorage
from adp_llm import Gateway
from adp_llm.fake import FakeLLM
from contract_review.domain.checklists import ChecklistItemSpec, ChecklistSpec
from contract_review.domain.findings import Finding
from contract_review.domain.models import Contract, ReviewTask
from contract_review.domain.review.nodes import ReviewDeps, ReviewNodes, review_key
from contract_review.domain.review.runner import ReviewRunner
from contract_review.domain.review.workflow import NODE_PROGRESS, build_review_graph
from contract_review.infra.docx_content import read_paragraphs
from contract_review.infra.fake_parser import FakeParser, default_fixture_dir
from contract_review.infra.llm import GatewayLLM, prompt_registry
from contract_review.settings import Settings
from langgraph.checkpoint.memory import InMemorySaver

TENANT = uuid.UUID("00000000-0000-0000-0000-000000000001")
FILES = default_fixture_dir()
assert FILES is not None
DOCX = (FILES / "purchase-001.docx").read_bytes()

ITEMS = [
    ChecklistItemSpec(id="PUR-005", name="付款节点", description="付款比例与节点",
                      locate_hints=["付款", "支付"], critical=True),
    ChecklistItemSpec(id="PUR-007", name="违约责任对等性", description="违约金是否对等",
                      locate_hints=["违约", "违约金"], needs_law=True),
    ChecklistItemSpec(id="PUR-015", name="争议解决", description="管辖是否不利",
                      locate_hints=["争议", "法院"]),
]  # fmt: skip
CHECKLIST = ChecklistSpec(contract_type="purchase", version="2025.06", items=ITEMS)
BATCH = {
    "results": [
        {"item_id": "PUR-005", "verdict": "risk", "risk_level": "medium", "clause_ids": ["c-3-1"],
         "quote": "甲方于合同签订后五个工作日内支付合同总价的100%", "reason": "全额预付",
         "suggestion": "改为分期付款"},
        {"item_id": "PUR-007", "verdict": "risk", "risk_level": "medium", "clause_ids": ["c-6-2"],
         "quote": "每逾期一日按逾期金额的千分之五", "reason": "违约金不对等",
         "suggestion": "对等约定"},
        # UC5：quote 不在原文中，应被丢弃
        {"item_id": "PUR-015", "verdict": "risk", "risk_level": "low", "clause_ids": ["c-7-2"],
         "quote": "争议提交上海国际仲裁中心仲裁", "reason": "管辖不利", "suggestion": "改"},
    ]
}  # fmt: skip
AGENT_FINISH = {
    "action": "finish",
    "conclusion": {
        "verdict": "risk",
        "risk_level": "high",
        "clause_ids": ["c-6-1", "c-6-2"],
        "quote": "甲方逾期付款的，每逾期一日按逾期金额的千分之五向乙方支付违约金",
        "reason": "甲方日千分之五远高于乙方日万分之三",
        "suggestion": "改为双方同一标准",
        "law_refs": [
            {"law_id": "civil-code-2020", "article_no": "585"},
            {"law_id": "civil-code-2020", "article_no": "999"},
        ],
    },
}
RULES: list[dict[str, Any]] = [
    {"match": {"model": "chat-fast"},
     "response": {"content": {"contract_type": "purchase", "confidence": 0.95}}},
    {"match": {"contains": ["请开始深审"]},
     "response": {"content": {"action": "search_law", "args": {"query": "违约金过高"}}}},
    {"match": {"contains": ["工具结果（search_law"]}, "response": {"content": AGENT_FINISH}},
    {"match": {"contains": ["逐项审查下列清单项"]}, "response": {"content": BATCH}},
]  # fmt: skip


class MemoryReviewStore:
    def __init__(self, contract: Contract, checklist: ChecklistSpec | None = CHECKLIST) -> None:
        self.contract = contract
        self.checklist = checklist
        self.parse_result: tuple[str, str] | None = None
        self.findings: list[Finding] = []
        self.replaced = 0

    async def load_contract(self, tenant_id: uuid.UUID, contract_id: uuid.UUID) -> Contract | None:
        ok = (tenant_id, contract_id) == (self.contract.tenant_id, self.contract.id)
        return self.contract if ok else None

    async def save_parse_result(self, task_id: uuid.UUID, ref: str, quality: str) -> None:
        self.parse_result = (ref, quality)

    async def load_checklist(
        self, tenant_id: uuid.UUID, contract_type: str, version: str | None
    ) -> ChecklistSpec | None:
        return self.checklist if contract_type == "purchase" else None

    async def replace_findings(
        self, tenant_id: uuid.UUID, task_id: uuid.UUID, findings: list[Finding]
    ) -> None:
        self.findings = list(findings)
        self.replaced += 1

    async def save_artifacts(
        self, tenant_id: uuid.UUID, task_id: uuid.UUID, docx_key: str, summary_key: str
    ) -> None:
        self.artifacts = (docx_key, summary_key)


class FakeLaw:
    def __init__(self) -> None:
        self.calls = 0

    async def search_law(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        self.calls += 1
        return [{"law_id": "civil-code-2020", "law_name": "中华人民共和国民法典",
                 "article_no": "585", "article_label": "第五百八十五条",
                 "validity": "现行有效", "content": "违约金过高……"}]  # fmt: skip

    async def get_article(self, law_id: str, article_no: str) -> dict[str, Any]:
        return {"found": False}


class CountingParser(FakeParser):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def parse(self, data: bytes, file_type: str, filename: str) -> Any:
        self.calls += 1
        return await super().parse(data, file_type, filename)


class Env:
    def __init__(self, make_settings: Callable[..., Settings], **contract_kw: Any) -> None:
        self.task = ReviewTask(id=uuid.uuid4(), tenant_id=TENANT, contract_id=uuid.uuid4(),
                               created_by=uuid.uuid4())  # fmt: skip
        key = f"{TENANT}/contracts/{self.task.contract_id}/original.docx"
        contract = Contract(id=self.task.contract_id, tenant_id=TENANT, title="采购合同",
                            file_key=key, file_type="docx", file_sha256="0" * 64,
                            uploaded_by=uuid.uuid4(), stance="party_a", **contract_kw)  # fmt: skip
        self.storage = InMemoryStorage()
        self.store = MemoryReviewStore(contract)
        self.parser = CountingParser()
        self.law = FakeLaw()
        self.fake = FakeLLM(RULES)
        self.deps = ReviewDeps(
            store=self.store,
            files=self.storage,
            parser=self.parser,
            read_paragraphs=read_paragraphs,
            llm=GatewayLLM(Gateway(make_settings(), backend=self.fake)),
            prompts=prompt_registry(),
            law=self.law,
        )

    async def put_file(self) -> None:
        await self.storage.put(self.store.contract.file_key, DOCX)


class MemoryStateStore:
    def __init__(self, task: ReviewTask) -> None:
        self.task = task
        self.history: list[tuple[str, int]] = []
        self.started = 0
        self.finished: dict[str, Any] | None = None

    async def load(self, task_id: uuid.UUID) -> ReviewTask | None:
        return self.task

    async def mark_started(self, task_id: uuid.UUID, status: str, progress: int) -> None:
        self.started += 1
        self.history.append((status, progress))

    async def set_progress(self, task_id: uuid.UUID, status: str, progress: int) -> None:
        self.history.append((status, progress))

    async def mark_finished(self, task_id: uuid.UUID, status: str, **kw: Any) -> None:
        self.finished = {"status": status, **kw}


async def test_full_graph_end_to_end(make_settings: Callable[..., Settings]) -> None:
    env = Env(make_settings)
    await env.put_file()
    states = MemoryStateStore(env.task)
    graph = build_review_graph(ReviewNodes(env.deps).as_dict())
    assert await ReviewRunner(states, graph).run(env.task.id) == "succeeded"

    # 进度按节点单调递增，经过 agent_review
    progresses = [p for _, p in states.history]
    assert progresses == sorted(progresses)
    assert (NODE_PROGRESS["agent_review"][1]) in progresses
    assert states.finished is not None and states.finished["progress"] == 100

    # 解析结果存对象存储
    ref = review_key(str(TENANT), str(env.task.id), "parsed.json")
    assert env.store.parse_result == (ref, "ok")
    assert await env.storage.get(ref)

    findings = env.store.findings
    by_item = {f.checklist_item_id: f for f in findings}
    # UC5：幻觉 quote 的意见被丢弃并计数
    assert "PUR-015" not in by_item
    stats = states.finished["stats"]
    assert stats["citation_dropped"] == 1
    # Agent 结论覆盖清单初审，法条只保留工具返回过的
    agent = by_item["PUR-007"]
    assert agent.source == "agent" and agent.risk_level == "high"
    assert [r.article_no for r in agent.law_refs] == ["585"]
    assert agent.citation_status == "law_unverified"
    # 规则：金额大小写不一致
    assert any(f.source == "rule" for f in findings)
    # 排序：高风险在前
    levels = [f.risk_level for f in findings]
    assert levels == sorted(levels, key=lambda lv: {"high": 0, "medium": 1, "low": 2}[lv or "low"])
    assert stats["findings"] == len(findings) and stats["high"] >= 2
    assert "duration_ms" in stats
    assert env.law.calls == 1


async def test_user_type_skips_model_classify(make_settings: Callable[..., Settings]) -> None:
    env = Env(make_settings, contract_type="purchase")
    await env.put_file()
    graph = build_review_graph(ReviewNodes(env.deps).as_dict())
    assert await ReviewRunner(MemoryStateStore(env.task), graph).run(env.task.id) == "succeeded"
    assert all(c.model != "chat-fast" for c in env.fake.calls)


async def test_missing_checklist_keeps_rule_findings(
    make_settings: Callable[..., Settings],
) -> None:
    env = Env(make_settings)
    env.store.checklist = None
    await env.put_file()
    states = MemoryStateStore(env.task)
    graph = build_review_graph(ReviewNodes(env.deps).as_dict())
    assert await ReviewRunner(states, graph).run(env.task.id) == "succeeded"
    assert env.store.findings and all(f.source == "rule" for f in env.store.findings)


async def test_checklist_all_batches_failed_fails_task(
    make_settings: Callable[..., Settings],
) -> None:
    env = Env(make_settings)
    await env.put_file()
    real = env.deps.llm

    class DownLLM:
        async def structured(self, model: str, *a: Any, **kw: Any) -> Any:
            if model == "chat-fast":
                return await real.structured(model, *a, **kw)
            raise AppError(20004, "模型不可用")

    env.deps.llm = DownLLM()
    states = MemoryStateStore(env.task)
    graph = build_review_graph(ReviewNodes(env.deps).as_dict())
    assert await ReviewRunner(states, graph).run(env.task.id) == "failed"
    assert states.finished is not None and states.finished["error_code"] == 20004


class Killed(BaseException):
    """模拟 worker 进程被杀（不是 Exception，runner 不会把任务标为失败）。"""


async def test_uc7_resume_from_checklist_review(make_settings: Callable[..., Settings]) -> None:
    env = Env(make_settings)
    await env.put_file()
    saver = InMemorySaver()
    nodes = ReviewNodes(env.deps).as_dict()
    real_checklist = nodes["checklist_review"]

    async def crash(state: Any) -> dict[str, Any]:
        raise Killed

    states = MemoryStateStore(env.task)
    graph = build_review_graph({**nodes, "checklist_review": crash}, checkpointer=saver)
    with pytest.raises(Killed):
        await ReviewRunner(states, graph).run(env.task.id)
    assert env.parser.calls == 1 and states.finished is None
    assert states.history[-1] == NODE_PROGRESS["rule_checks"]

    # worker 重启：新的节点实例（无进程内缓存）、同一检查点
    resumed = build_review_graph(
        {**ReviewNodes(env.deps).as_dict(), "checklist_review": real_checklist},
        checkpointer=saver,
    )
    states.task = replace(env.task, status="reviewing")
    assert await ReviewRunner(states, resumed).run(env.task.id) == "succeeded"
    assert env.parser.calls == 1  # parse 没有重复执行
    assert states.started == 1  # 续跑不重置开始时间与进度
    resumed_nodes = states.history[states.history.index(NODE_PROGRESS["rule_checks"]) + 1 :]
    assert resumed_nodes[0] == NODE_PROGRESS["checklist_review"]
    assert states.finished is not None and states.finished["stats"]["citation_dropped"] == 1
    assert await saver.aget_tuple({"configurable": {"thread_id": str(env.task.id)}}) is None


def test_review_key_layout() -> None:
    assert review_key("t", "k", "parsed.json") == "t/reviews/k/parsed.json"
    assert Path(review_key("t", "k", "x")).parts[1] == "reviews"
