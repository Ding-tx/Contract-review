"""审查状态图（LangGraph）。

CR-05 阶段所有节点都是空节点，只为打通"创建任务 → worker 执行图 → 状态流转"；
各节点在 CR-06 起逐个实现，CR-18 加 PostgresSaver 检查点。
"""

from __future__ import annotations

import operator
from collections.abc import Awaitable
from typing import Annotated, Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from contract_review.domain.models import TaskStatus


class ReviewState(TypedDict, total=False):
    """图状态（技术设计 §3.1；大字段只放 MinIO 引用）。"""

    task_id: str
    tenant_id: str
    contract_id: str
    stance: str
    blocks_ref: str
    clauses: list[dict[str, Any]]
    contract_type: str
    checklist_version: str
    findings: Annotated[list[dict[str, Any]], operator.add]
    agent_queue: list[str]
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


def build_review_graph(nodes: dict[str, Node] | None = None) -> CompiledStateGraph[Any]:
    """组装状态图；``nodes`` 可替换个别节点实现（测试或后续任务注入），缺省为空节点。"""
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
    return graph.compile()
