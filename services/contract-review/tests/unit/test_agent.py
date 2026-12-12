"""CR-16：单点审查 Agent（FakeLLM + fake MCP client）。"""

from collections.abc import Callable
from typing import Any

import pytest
from adp_core.errors import AppError
from adp_llm import Gateway
from adp_llm.fake import FakeLLM
from adp_mcp_kit import McpCallError
from contract_review.domain.checklists import ChecklistItemSpec
from contract_review.domain.findings import Finding
from contract_review.domain.parsing.models import Block, block_id
from contract_review.domain.parsing.segmenter import segment
from contract_review.domain.ports import LawToolError
from contract_review.domain.review.agent import (
    MAX_TOOL_CALLS,
    UNVERIFIED,
    AgentConclusion,
    AgentStep,
    ReviewAgent,
)
from contract_review.domain.review.clauses import ClauseIndex
from contract_review.infra.llm import GatewayLLM, prompt_registry
from contract_review.infra.mcp_law_client import McpLawClient
from contract_review.settings import Settings
from pydantic import ValidationError

LINES = [
    "<title>采购合同",
    "第一条 合同价款",
    "总价为人民币100,000元。",
    "第二条 违约责任",
    "甲方逾期付款的，每日按应付金额千分之五支付违约金。",
    "乙方逾期交货的，每日按货值万分之三支付违约金。",
    "第三条 争议解决",
    "争议提交甲方所在地法院诉讼解决。",
]
ITEM = ChecklistItemSpec(
    id="PUR-007",
    name="违约责任对等性",
    description="双方违约责任是否对等",
    locate_hints=["违约", "违约金"],
    stance_sensitive=True,
    needs_law=True,
    risk_rules="我方违约金明显高于对方 → 高",
)
PRIOR = Finding(
    source="checklist",
    checklist_item_id="PUR-007",
    verdict="risk",
    risk_level="medium",
    title="违约责任对等性",
    clause_ids=["c-2"],
    reason="违约金不对等",
)
ART_585 = {
    "law_id": "civil-code-2020",
    "law_name": "中华人民共和国民法典",
    "article_no": "585",
    "article_label": "第五百八十五条",
    "validity": "现行有效",
    "content": "约定的违约金过分高于造成的损失的，可以请求予以适当减少。",
    "score": 0.9,
}
CONCLUSION = {
    "verdict": "risk",
    "risk_level": "high",
    "clause_ids": ["c-2-1", "c-9"],
    "quote": "每日按应付金额千分之五支付违约金",
    "reason": "甲方日千分之五远高于乙方日万分之三，违约责任明显不对等",
    "suggestion": "改为双方同一标准",
    "law_refs": [
        {"law_id": "civil-code-2020", "article_no": "585", "title": "民法典第585条"},
        {"law_id": "civil-code-2020", "article_no": "999", "title": "编造的法条"},
    ],
}


def _index() -> ClauseIndex:
    blocks = []
    for n, line in enumerate(LINES, start=1):
        kind, text = ("title", line[7:]) if line.startswith("<title>") else ("paragraph", line)
        blocks.append(Block(block_id=block_id(n), type=kind, text=text))
    return ClauseIndex(blocks, segment(blocks).clauses)


class FakeLaw:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def search_law(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        self.calls.append(("search_law", (query, top_k)))
        if self.fail:
            raise LawToolError("search_law 调用失败")
        return [ART_585]

    async def get_article(self, law_id: str, article_no: str) -> dict[str, Any]:
        self.calls.append(("get_article", (law_id, article_no)))
        if (law_id, article_no) != ("civil-code-2020", "585"):
            return {"found": False}
        return {"found": True, **{k: v for k, v in ART_585.items() if k != "score"}}


def _step(action: str, **args: Any) -> dict[str, Any]:
    return {"response": {"content": {"thought": "t", "action": action, "args": args}}}


def _agent(
    make_settings: Callable[..., Settings], rules: list[dict[str, Any]], law: FakeLaw, **kw: Any
) -> tuple[ReviewAgent, FakeLLM]:
    fake = FakeLLM(rules)
    llm = GatewayLLM(Gateway(make_settings(), backend=fake))
    return ReviewAgent(llm, prompt_registry(), law, **kw), fake


async def test_search_then_article_then_conclusion(make_settings: Callable[..., Settings]) -> None:
    rules = [
        {"match": {"contains": ["请开始深审"]}, **_step("search_law", query="违约金过高 调整")},
        {
            "match": {"contains": ["工具结果（search_law"]},
            **_step("get_article", law_id="civil-code-2020", article_no="585"),
        },
        {
            "match": {"contains": ["工具结果（get_article"]},
            "response": {"content": {"action": "finish", "conclusion": CONCLUSION}},
        },
    ]
    law = FakeLaw()
    agent, fake = _agent(make_settings, rules, law)
    run = await agent.review(
        ITEM, _index(), contract_type="purchase", stance="party_b", prior=PRIOR
    )

    assert run.error is None and not run.exhausted
    assert run.llm_calls == 3
    assert [c.tool for c in run.tool_calls] == ["search_law", "get_article"]
    assert run.tool_calls[0].args == {"query": "违约金过高 调整"}
    assert all(c.ok for c in run.tool_calls)
    assert set(run.seen_articles) == {("civil-code-2020", "585")}
    assert law.calls == [
        ("search_law", ("违约金过高 调整", 5)),
        ("get_article", ("civil-code-2020", "585")),
    ]

    finding = run.finding
    assert finding is not None
    assert finding.source == "agent" and finding.checklist_item_id == "PUR-007"
    assert finding.verdict == "risk" and finding.risk_level == "high"
    assert finding.clause_ids == ["c-2-1"]  # 不存在的 c-9 被过滤
    verified, invented = finding.law_refs
    assert verified.title == "《中华人民共和国民法典》第五百八十五条"
    assert verified.validity == "现行有效"
    assert (invented.article_no, invented.validity) == ("999", UNVERIFIED)

    system = fake.calls[0].messages[0]["content"]
    assert "PUR-007 违约责任对等性" in system and "乙方" in system
    assert "[c-2-1] 甲方逾期付款的" in system  # 初审结论的条款作为上下文
    assert "初审结论" in system and "最多调用 6 次工具" in system
    # 第二步能看到第一步的工具结果
    assert "第五百八十五条" in fake.calls[1].messages[-1]["content"]


async def test_steps_exhausted_forces_conclusion(make_settings: Callable[..., Settings]) -> None:
    final = {k: v for k, v in CONCLUSION.items() if k != "law_refs"}
    rules = [
        {"match": {"contains": ["工具调用次数已用完"]}, "response": {"content": final}},
        {"match": {}, **_step("search_contract", query="违约金")},
    ]
    agent, fake = _agent(make_settings, rules, FakeLaw())
    run = await agent.review(ITEM, _index(), contract_type="purchase")

    assert run.exhausted is True
    assert len(run.tool_calls) == MAX_TOOL_CALLS
    assert run.llm_calls == MAX_TOOL_CALLS + 1
    assert [c.step for c in run.tool_calls] == list(range(1, MAX_TOOL_CALLS + 1))
    assert run.finding is not None and run.finding.law_refs == []
    assert run.finding.verdict == "risk"
    # 最后一次请求要求直接输出结论
    assert fake.calls[-1].response_format is not None
    assert "工具调用次数已用完（6 次）" in fake.calls[-1].messages[-1]["content"]


async def test_law_tool_unavailable_is_reported_to_model(
    make_settings: Callable[..., Settings],
) -> None:
    final = {**CONCLUSION, "law_refs": []}
    rules = [
        {"match": {"contains": ["请开始深审"]}, **_step("search_law", query="违约金")},
        {
            "match": {"contains": ["暂时不可用"]},
            "response": {"content": {"action": "finish", "conclusion": final}},
        },
    ]
    agent, _ = _agent(make_settings, rules, FakeLaw(fail=True))
    run = await agent.review(ITEM, _index(), contract_type="purchase", prior=PRIOR)
    assert run.tool_calls[0].ok is False and run.tool_calls[0].error == "unavailable"
    assert run.finding is not None and run.seen_articles == {}


async def test_local_tools_and_bad_args(make_settings: Callable[..., Settings]) -> None:
    rules = [
        {"match": {"contains": ["请开始深审"]}, **_step("get_clause", clause_id="c-2-2")},
        {"match": {"contains": ["（get_clause"]}, **_step("search_contract", query="法院诉讼")},
        {
            "match": {"contains": ["（search_contract"]},
            **_step("get_standard_clause", item_id="PUR-007"),
        },
        {"match": {"contains": ["（get_standard_clause"]}, **_step("get_article")},
        {"match": {"contains": ["（get_article"]}, **_step("get_clause", clause_id="c-99")},
        {
            "match": {"contains": ["（get_clause，第 5 次"]},
            "response": {"content": {"action": "finish", "conclusion": CONCLUSION}},
        },
    ]
    # 第 5 次与第 1 次同为 get_clause，规则按顺序匹配：把更具体的"第 5 次"放在最前
    rules.insert(0, rules.pop())
    agent, fake = _agent(make_settings, rules, FakeLaw(), standard_clauses={"PUR-007": "标准条款"})
    run = await agent.review(ITEM, _index(), contract_type="purchase")

    tool_msgs = [c.messages[-1]["content"] for c in fake.calls[1:]]
    assert "乙方逾期交货的" in tool_msgs[0] and "甲方逾期付款" not in tool_msgs[0]
    assert '"clause_id": "c-3"' in tool_msgs[1]
    assert "标准条款" in tool_msgs[2]
    assert "需要 law_id 与 article_no" in tool_msgs[3]
    assert '"found": false' in tool_msgs[4]
    assert [c.error for c in run.tool_calls] == [None, None, None, "bad_args", None]
    # 没有调用过法规工具，结论中的法条全部未核验
    assert run.finding is not None
    assert {r.validity for r in run.finding.law_refs} == {UNVERIFIED}


class FailingLLM:
    async def structured(self, *args: Any, **kwargs: Any) -> Any:
        raise AppError(20004, "模型不可用")


async def test_llm_failure_returns_no_finding() -> None:
    agent = ReviewAgent(FailingLLM(), prompt_registry(), FakeLaw())
    run = await agent.review(ITEM, _index(), contract_type="purchase", prior=PRIOR)
    assert run.finding is None and run.error == "PUR-007:20004"


def test_step_and_conclusion_schema() -> None:
    with pytest.raises(ValidationError):
        AgentStep(action="finish")
    with pytest.raises(ValidationError):
        AgentStep(action="delete_everything")
    with pytest.raises(ValidationError):
        AgentConclusion(verdict="missing", reason="r")
    assert AgentConclusion(verdict="ok", risk_level="high", reason="r").risk_level is None


class FakeMcp:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((tool, args))
        if self.error:
            raise self.error
        return (
            {"results": [ART_585], "kb_version": "t"} if tool == "search_law" else {"found": False}
        )


async def test_mcp_law_client_maps_calls_and_errors() -> None:
    mcp = FakeMcp()
    client = McpLawClient(mcp)  # type: ignore[arg-type]
    assert (await client.search_law("违约金", 3))[0]["article_no"] == "585"
    assert await client.get_article("civil-code-2020", "1") == {"found": False}
    assert mcp.calls == [
        ("search_law", {"query": "违约金", "top_k": 3}),
        ("get_article", {"law_id": "civil-code-2020", "article_no": "1"}),
    ]
    failing = McpLawClient(FakeMcp(McpCallError("boom")))  # type: ignore[arg-type]
    with pytest.raises(LawToolError):
        await failing.search_law("违约金")


def test_mcp_law_client_from_settings(make_settings: Callable[..., Settings]) -> None:
    client = McpLawClient.from_settings(make_settings())
    assert client.client.url.endswith("/mcp")
