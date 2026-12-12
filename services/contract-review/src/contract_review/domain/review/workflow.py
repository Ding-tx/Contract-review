"""审查状态图（LangGraph，技术设计 §3）。

节点实现见 ``nodes.ReviewNodes``；``build_review_graph`` 缺省为空节点，便于单测图结构。
检查点：传入 checkpointer（worker 用 PostgresSaver），thread_id = task_id，
worker 重启后从最近完成的节点续跑（见 runner）。
"""

from __future__ import annotations

import operator
from collections.abc import Awaitable
from typing import Annotated, Any, Protocol, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from contract_review.domain.models import TaskStatus


class ReviewState(TypedDict, total=False):
    """图状态（技术设计 §3.1）。大字段只放对象存储键；意见为可 JSON 序列化的 dict。

    节点按顺序执行，各来源意见分键保存（出处校验需要整体替换，不用累加 reducer）。
    """

    task_id: str
    tenant_id: str
    contract_id: str
    stance: str
    content_ref: str
    parsed_ref: str
    segment_quality: str
    contract_type: str
    classify_source: str
    checklist_version: str
    rule_findings: list[dict[str, Any]]
    checklist_findings: list[dict[str, Any]]
    agent_queue: list[str]
    agent_findings: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    verified_findings: list[dict[str, Any]]
    citation_dropped: int
    final_count: int
    final_findings: list[dict[str, Any]]
    annotated_key: str
    stats: dict[str, Any]
    errors: Annotated[list[str], operator.add]


NODE_PROGRESS: dict[str, tuple[TaskStatus, int]] = {
    "parse": ("parsing", 10),
    "structure": ("parsing", 20),
    "classify": ("reviewing", 30),
    "rule_checks": ("reviewing", 40),
    "checklist_review": ("reviewing", 60),
    "select_for_agent": ("reviewing", 65),
    "agent_review": ("reviewing", 80),
    "verify_citations": ("reviewing", 85),
    "aggregate": ("reviewing", 90),
    "export": ("exporting", 99),
}
"""节点完成后任务所处的状态与进度百分比（按节点更新进度，技术设计 §6）。"""


class Node(Protocol):
    """节点：接收状态，返回要合并进状态的增量。"""

    def __call__(self, state: ReviewState) -> Awaitable[dict[str, Any]]:
        """执行节点。"""
        ...


async def _noop(state: ReviewState) -> dict[str, Any]:
    return {}


def _route_after_select(state: ReviewState) -> str:
    return "agent_review" if state.get("agent_queue") else "verify_citations"


def build_review_graph(
    nodes: dict[str, Node] | None = None,
    *,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[Any]:
    """组装状态图；``nodes`` 替换节点实现（缺省为空节点），``checkpointer`` 开启检查点。"""
    impl: dict[str, Node] = {name: _noop for name in NODE_PROGRESS}
    impl.update(nodes or {})
    graph = StateGraph(ReviewState)
    for name in NODE_PROGRESS:
        graph.add_node(name, impl[name])
    linear = ["parse", "structure", "classify", "rule_checks", "checklist_review"]
    graph.add_edge(START, linear[0])
    for a, b in zip(linear, [*linear[1:], "select_for_agent"], strict=True):
        graph.add_edge(a, b)
    graph.add_conditional_edges(
        "select_for_agent",
        _route_after_select,
        {"agent_review": "agent_review", "verify_citations": "verify_citations"},
    )
    graph.add_edge("agent_review", "verify_citations")
    graph.add_edge("verify_citations", "aggregate")
    graph.add_edge("aggregate", "export")
    graph.add_edge("export", END)
    return graph.compile(checkpointer=checkpointer)
