"""审查状态图各节点的实现（技术设计 §3.2）。

大字段不进检查点：解析结果（content_list）与 blocks + 条款树存对象存储，
状态里只放对象键；后续节点按需加载，同一进程内缓存。
意见在状态里以 dict 保存（可 JSON 序列化），节点内转回 ``Finding``。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from adp_core.errors import LLM_UNAVAILABLE, NOT_FOUND, AppError
from adp_core.logging import get_logger

from contract_review.domain.checklists import ChecklistItemSpec, ChecklistSpec
from contract_review.domain.classify import classify_contract
from contract_review.domain.export.docx_annotator import annotate_docx, build_annotated_docx
from contract_review.domain.findings import RISK_ORDER, Finding
from contract_review.domain.models import Contract
from contract_review.domain.parsing.locator import SourceParagraph
from contract_review.domain.parsing.models import Block, ClauseNode
from contract_review.domain.parsing.pipeline import structure
from contract_review.domain.ports import (
    FileStore,
    LawTools,
    LLMClient,
    Parser,
    PromptRenderer,
    ReviewStore,
)
from contract_review.domain.review.agent import MAX_TOOL_CALLS, ReviewAgent, ToolCallRecord
from contract_review.domain.review.aggregate import aggregate
from contract_review.domain.review.checklist_runner import ChecklistRunner, Embedder
from contract_review.domain.review.citation import ContractText, verify_citations
from contract_review.domain.review.clauses import ClauseIndex
from contract_review.domain.rules import RuleContext, run_rules

_log = get_logger(__name__)
AGENT_QUEUE_MAX = 8
AGENT_CONCURRENCY = 2
ParagraphReader = Callable[[bytes], Sequence[SourceParagraph]]
State = Mapping[str, Any]
DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def review_key(tenant_id: str, task_id: str, name: str) -> str:
    """对象存储键（数据模型 §4）：``{tenant_id}/reviews/{task_id}/{name}``。"""
    return f"{tenant_id}/reviews/{task_id}/{name}"


@dataclass
class ReviewDeps:
    """节点依赖（由 workers.tasks 装配，测试注入 fake）。"""

    store: ReviewStore
    files: FileStore
    parser: Parser
    read_paragraphs: ParagraphReader
    llm: LLMClient
    prompts: PromptRenderer
    law: LawTools
    prompt_versions: Mapping[str, str] = field(default_factory=dict)
    agent_max_steps: int = MAX_TOOL_CALLS
    agent_max_items: int = AGENT_QUEUE_MAX
    embedder: Embedder | None = None  # 清单定位叠加向量；缺省只用关键词

    def version(self, name: str) -> str:
        """Prompt 使用中的版本，未列出时 v1。"""
        return self.prompt_versions.get(name, "v1")


@dataclass(frozen=True)
class Parsed:
    """blocks + 条款树。"""

    blocks: list[Block]
    clauses: list[ClauseNode]


def locator(f: Finding, text: ContractText, blocks: Mapping[str, Block]) -> dict[str, Any] | None:
    """意见在原文中的位置：所引条款的块 ID，以及首块的段落下标 / 页码（前端联动、导出用）。"""
    ids = text.block_ids(f.clause_ids)
    if not ids:
        return None
    first = blocks.get(ids[0])
    return {
        "block_ids": ids,
        "paragraph_idx": first.source_ref.paragraph_idx if first else None,
        "page": first.page if first else None,
    }


def _findings(rows: Sequence[Mapping[str, Any]]) -> list[Finding]:
    return [Finding.model_validate(r) for r in rows]


def _dump(findings: Sequence[Finding]) -> list[dict[str, Any]]:
    return [f.model_dump(mode="json") for f in findings]


class ReviewNodes:
    """一次任务执行用的节点集合（``as_dict()`` 交给 ``build_review_graph``）。"""

    def __init__(self, deps: ReviewDeps) -> None:
        """每次执行任务新建一个实例（缓存只在本次执行内有效）。"""
        self.deps = deps
        self._contract: dict[str, Contract] = {}
        self._parsed: dict[str, Parsed] = {}
        self._checklist: dict[tuple[str, str, str], ChecklistSpec | None] = {}

    def as_dict(self) -> dict[str, Any]:
        """节点名 → 实现。"""
        return {
            "parse": self.parse,
            "structure": self.structure,
            "classify": self.classify,
            "rule_checks": self.rule_checks,
            "checklist_review": self.checklist_review,
            "select_for_agent": self.select_for_agent,
            "agent_review": self.agent_review,
            "verify_citations": self.verify_citations,
            "aggregate": self.aggregate,
            "export": self.export,
        }

    # ------------------------------------------------------------ 加载

    async def _load_contract(self, state: State) -> Contract:
        key = state["contract_id"]
        if key not in self._contract:
            contract = await self.deps.store.load_contract(
                UUID(state["tenant_id"]), UUID(state["contract_id"])
            )
            if contract is None:
                raise AppError(NOT_FOUND, "合同不存在")
            self._contract[key] = contract
        return self._contract[key]

    async def _load_parsed(self, state: State) -> Parsed:
        ref = state["parsed_ref"]
        if ref not in self._parsed:
            data = json.loads(await self.deps.files.get(ref))
            self._parsed[ref] = Parsed(
                [Block.model_validate(b) for b in data["blocks"]],
                [ClauseNode.model_validate(c) for c in data["clauses"]],
            )
        return self._parsed[ref]

    async def _load_checklist(self, state: State) -> ChecklistSpec | None:
        key = (state["tenant_id"], state["contract_type"], state.get("checklist_version") or "")
        if key not in self._checklist:
            self._checklist[key] = await self.deps.store.load_checklist(
                UUID(key[0]), key[1], key[2] or None
            )
        return self._checklist[key]

    # ------------------------------------------------------------ 节点

    async def parse(self, state: State) -> dict[str, Any]:
        """调 MinerU（mock 模式读 fixture），content_list 存对象存储。"""
        contract = await self._load_contract(state)
        data = await self.deps.files.get(contract.file_key)
        items = await self.deps.parser.parse(
            data, contract.file_type, f"original.{contract.file_type}"
        )
        ref = review_key(state["tenant_id"], state["task_id"], "content_list.json")
        await self.deps.files.put(
            ref, json.dumps(items, ensure_ascii=False).encode(), "application/json"
        )
        return {"content_ref": ref, "stance": contract.stance}

    async def structure(self, state: State) -> dict[str, Any]:
        """content_list → blocks + 条款树（docx 以原文段落对齐），存 parsed.json。"""
        contract = await self._load_contract(state)
        items = json.loads(await self.deps.files.get(state["content_ref"]))
        paragraphs = None
        if contract.file_type == "docx":
            paragraphs = self.deps.read_paragraphs(await self.deps.files.get(contract.file_key))
        result = structure(items, paragraphs)
        ref = review_key(state["tenant_id"], state["task_id"], "parsed.json")
        payload = {
            "blocks": [b.model_dump(mode="json") for b in result.blocks],
            "clauses": [c.model_dump(mode="json") for c in result.segmentation.clauses],
        }
        await self.deps.files.put(
            ref, json.dumps(payload, ensure_ascii=False).encode(), "application/json"
        )
        self._parsed[ref] = Parsed(result.blocks, result.segmentation.clauses)
        quality = result.segmentation.quality
        await self.deps.store.save_parse_result(UUID(state["task_id"]), ref, quality)
        return {"parsed_ref": ref, "segment_quality": quality}

    async def classify(self, state: State) -> dict[str, Any]:
        """用户指定类型时直接采用，否则 chat-fast 识别（置信度不足归为 other）。"""
        contract = await self._load_contract(state)
        parsed = await self._load_parsed(state)
        result = await classify_contract(
            self.deps.llm,
            self.deps.prompts,
            parsed.blocks,
            user_type=contract.contract_type,
            version=self.deps.version("classify"),
        )
        return {"contract_type": result.contract_type, "classify_source": result.source}

    async def rule_checks(self, state: State) -> dict[str, Any]:
        """确定性规则。"""
        parsed = await self._load_parsed(state)
        ctx = RuleContext(parsed.blocks, parsed.clauses, state["contract_type"])
        return {"rule_findings": _dump(run_rules(ctx))}

    async def checklist_review(self, state: State) -> dict[str, Any]:
        """清单驱动审查；全部批次都失败时任务失败（避免只剩规则意见却显示成功）。"""
        checklist = await self._load_checklist(state)
        if checklist is None:
            _log.warning("checklist_missing", contract_type=state["contract_type"])
            return {"checklist_findings": [], "errors": [f"checklist:{state['contract_type']}"]}
        parsed = await self._load_parsed(state)
        runner = ChecklistRunner(
            self.deps.llm,
            self.deps.prompts,
            embedder=self.deps.embedder,
            version=self.deps.version("checklist_item"),
        )
        result = await runner.run(
            checklist,
            ClauseIndex(parsed.blocks, parsed.clauses),
            stance=state.get("stance", "neutral"),
        )
        if not result.findings and result.errors:
            raise AppError(LLM_UNAVAILABLE, "清单审查失败：模型不可用")
        return {
            "checklist_version": checklist.version,
            "checklist_findings": _dump(result.findings),
            "errors": result.errors,
        }

    async def select_for_agent(self, state: State) -> dict[str, Any]:
        """需深审项：问题类结论中风险高、或需法律依据、或缺失且关键；上限 ``agent_max_items``。"""
        checklist = await self._load_checklist(state)
        if checklist is None:
            return {"agent_queue": []}
        items = {i.id: i for i in checklist.items}
        picked: list[tuple[int, int, str]] = []
        for pos, f in enumerate(_findings(state.get("checklist_findings", []))):
            item = items.get(f.checklist_item_id or "")
            if item is None or f.verdict not in ("risk", "missing"):
                continue
            if (
                f.risk_level == "high"
                or item.needs_law
                or (f.verdict == "missing" and item.critical)
            ):
                picked.append((RISK_ORDER[f.risk_level], pos, item.id))
        picked.sort()
        return {"agent_queue": [item_id for _, _, item_id in picked[: self.deps.agent_max_items]]}

    async def agent_review(self, state: State) -> dict[str, Any]:
        """逐项深审（并发 2）；工具调用记录写入状态供出处校验。"""
        checklist = await self._load_checklist(state)
        parsed = await self._load_parsed(state)
        if checklist is None:
            return {}
        items: dict[str, ChecklistItemSpec] = {i.id: i for i in checklist.items}
        prior = {f.checklist_item_id: f for f in _findings(state.get("checklist_findings", []))}
        index = ClauseIndex(parsed.blocks, parsed.clauses)
        agent = ReviewAgent(
            self.deps.llm,
            self.deps.prompts,
            self.deps.law,
            version=self.deps.version("agent_system"),
            max_tool_calls=self.deps.agent_max_steps,
        )
        semaphore = asyncio.Semaphore(AGENT_CONCURRENCY)

        async def one(item_id: str) -> Any:
            async with semaphore:
                return await agent.review(
                    items[item_id],
                    index,
                    contract_type=state["contract_type"],
                    stance=state.get("stance", "neutral"),
                    prior=prior.get(item_id),
                )

        runs = await asyncio.gather(*(one(i) for i in state.get("agent_queue", []) if i in items))
        calls: list[ToolCallRecord] = [c for r in runs for c in r.tool_calls]
        return {
            "agent_findings": _dump([r.finding for r in runs if r.finding is not None]),
            "tool_calls": [c.model_dump(mode="json") for c in calls],
            "errors": [r.error for r in runs if r.error],
        }

    async def verify_citations(self, state: State) -> dict[str, Any]:
        """原文引用与法规引用校验。"""
        parsed = await self._load_parsed(state)
        findings = _findings(
            [
                *state.get("rule_findings", []),
                *state.get("checklist_findings", []),
                *state.get("agent_findings", []),
            ]
        )
        calls = [ToolCallRecord.model_validate(c) for c in state.get("tool_calls", [])]
        seen = {a.key for c in calls for a in c.articles}
        result = verify_citations(findings, ContractText(parsed.blocks, parsed.clauses), seen)
        _log.info(
            "citations_verified",
            total=len(findings),
            dropped=result.dropped,
            fuzzy_fixed=result.fuzzy_fixed,
            law_removed=result.law_removed,
        )
        return {"verified_findings": _dump(result.findings), "citation_dropped": result.dropped}

    async def aggregate(self, state: State) -> dict[str, Any]:
        """去重、排序、统计，最终意见写库（整体替换，续跑幂等）。"""
        parsed = await self._load_parsed(state)
        text = ContractText(parsed.blocks, parsed.clauses)
        result = aggregate(
            _findings(state.get("verified_findings", [])),
            text.order,
            citation_dropped=state.get("citation_dropped", 0),
        )
        blocks = {b.block_id: b for b in parsed.blocks}
        final = [
            f.model_copy(update={"locator": locator(f, text, blocks)}) for f in result.findings
        ]
        await self.deps.store.replace_findings(
            UUID(state["tenant_id"]), UUID(state["task_id"]), final
        )
        return {"final_count": len(final), "final_findings": _dump(final), "stats": result.stats}

    async def export(self, state: State) -> dict[str, Any]:
        """批注版 docx（docx 来源在原文上批注，pdf 来源按块重新生成）+ 汇总 JSON。"""
        contract = await self._load_contract(state)
        parsed = await self._load_parsed(state)
        findings = _findings(state.get("final_findings", []))
        if contract.file_type == "docx":
            original = await self.deps.files.get(contract.file_key)
            data, report = annotate_docx(original, parsed.blocks, parsed.clauses, findings)
        else:
            data, report = build_annotated_docx(parsed.blocks, parsed.clauses, findings)
        tenant, task = state["tenant_id"], state["task_id"]
        docx_key = review_key(tenant, task, "annotated.docx")
        summary_key = review_key(tenant, task, "summary.json")
        await self.deps.files.put(docx_key, data, DOCX_CONTENT_TYPE)
        summary = {
            "task_id": task,
            "contract_type": state.get("contract_type"),
            "stats": state.get("stats", {}),
            "findings": _dump(findings),
        }
        await self.deps.files.put(
            summary_key, json.dumps(summary, ensure_ascii=False).encode(), "application/json"
        )
        await self.deps.store.save_artifacts(UUID(tenant), UUID(task), docx_key, summary_key)
        _log.info(
            "export_done",
            findings=report.findings,
            exact=report.exact,
            paragraph=report.paragraph,
            fallback=report.fallback,
        )
        return {"annotated_key": docx_key}
