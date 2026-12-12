"""清单驱动审查（技术设计 §3.4）。

1. 定位：每个清单项按 ``locate_hints`` 关键词给条打分（标题命中加权），
   可选叠加本合同条款向量相似度，取 top-3；
   一个都找不到时把"未找到相关条款"告诉模型，由模型判断缺失或不适用。
2. 批量：每次把 3 至 5 个清单项（默认 4）连同候选条款组成一个请求。
3. 输出：Pydantic 校验（Gateway 对不合 Schema 的输出回喂重试 1 次）；模型漏答的项单独再问一次。
4. 并发：``asyncio.Semaphore(4)``。
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from adp_core.errors import AppError
from adp_core.logging import get_logger
from pydantic import BaseModel, Field, model_validator

from contract_review.domain.checklists import ChecklistItemSpec, ChecklistSpec
from contract_review.domain.findings import Finding
from contract_review.domain.models import Stance
from contract_review.domain.ports import LLMClient, PromptRenderer
from contract_review.domain.review.clauses import ClauseIndex, ClauseUnit

_log = get_logger(__name__)
MODEL = "chat-main"
PROMPT = "checklist_item"
BATCH_SIZE = 4
MIN_BATCH, MAX_BATCH = 3, 5
TOP_K = 3
CONCURRENCY = 4
HINT_CAP = 3
TITLE_WEIGHT = 2.0
VECTOR_MIN = 0.5
UNIT_MAX_CHARS = 1500
STANCE_LABELS: dict[str, str] = {
    "party_a": "甲方",
    "party_b": "乙方",
    "neutral": "中立（不偏向任何一方）",
}


class Embedder(Protocol):
    """文本向量化（adp_llm.Gateway.embed 满足此接口）。"""

    async def embed(self, texts: list[str], model: str = "embed") -> list[list[float]]:
        """返回与 texts 等长的向量列表。"""
        ...


class ItemVerdict(BaseModel):
    """模型对一个清单项的结论（技术设计 §3.4 输出 Schema）。"""

    item_id: str
    verdict: Literal["risk", "ok", "missing", "na"]
    risk_level: Literal["high", "medium", "low"] | None = None
    clause_ids: list[str] = Field(default_factory=list)
    quote: str | None = None
    reason: str
    suggestion: str | None = None

    @model_validator(mode="after")
    def _level(self) -> ItemVerdict:
        if self.verdict in ("risk", "missing") and self.risk_level is None:
            raise ValueError("verdict 为 risk 或 missing 时必须给出 risk_level")
        if self.verdict in ("ok", "na"):
            self.risk_level = None
        return self


class BatchVerdicts(BaseModel):
    """一次请求的输出。"""

    results: list[ItemVerdict]


@dataclass
class ChecklistReviewResult:
    """清单审查结果；``errors`` 只记录清单项 ID 与错误码，不含合同内容。"""

    findings: list[Finding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    calls: int = 0


def _keyword_score(item: ChecklistItemSpec, unit: ClauseUnit) -> float:
    body = unit.text
    title = unit.title or ""
    score = 0.0
    for hint in item.locate_hints:
        score += min(body.count(hint), HINT_CAP)
        if hint in title:
            score += TITLE_WEIGHT
    return score


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


async def locate(
    items: Sequence[ChecklistItemSpec],
    index: ClauseIndex,
    *,
    embedder: Embedder | None = None,
    top_k: int = TOP_K,
) -> dict[str, list[ClauseUnit]]:
    """每个清单项的候选条（按相关度降序，最多 ``top_k`` 条）。"""
    units = index.units
    vectors: dict[str, list[float]] = {}
    item_vecs: dict[str, list[float]] = {}
    if embedder is not None and units:
        unit_emb = await embedder.embed([u.text[:UNIT_MAX_CHARS] for u in units])
        vectors = {u.clause_id: v for u, v in zip(units, unit_emb, strict=True)}
        queries = [f"{i.name}：{i.description}" for i in items]
        item_vecs = dict(zip([i.id for i in items], await embedder.embed(queries), strict=True))
    out: dict[str, list[ClauseUnit]] = {}
    for item in items:
        scored: list[tuple[float, int, ClauseUnit]] = []
        kw = [_keyword_score(item, u) for u in units]
        top_kw = max(kw, default=0.0) or 1.0
        for pos, (unit, k) in enumerate(zip(units, kw, strict=True)):
            score = k / top_kw
            if item.id in item_vecs:
                sim = _cosine(item_vecs[item.id], vectors[unit.clause_id])
                if k == 0 and sim < VECTOR_MIN:
                    continue
                score = 0.5 * score + 0.5 * sim
            elif k == 0:
                continue
            scored.append((score, -pos, unit))
        scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
        out[item.id] = [u for _, _, u in scored[:top_k]]
    return out


def make_batches(
    items: Sequence[ChecklistItemSpec], size: int = BATCH_SIZE
) -> list[list[ChecklistItemSpec]]:
    """按清单顺序每 ``size`` 项一批。

    末批不足 3 项时与前一批合并或均分，保证每批 3 至 5 项（总数 < 3 时只有一批）。
    """
    if not MIN_BATCH <= size <= MAX_BATCH:
        raise ValueError(f"批大小须在 {MIN_BATCH} 至 {MAX_BATCH} 之间")
    batches = [list(items[i : i + size]) for i in range(0, len(items), size)]
    if len(batches) > 1 and len(batches[-1]) < MIN_BATCH:
        merged = batches[-2] + batches[-1]
        half = (len(merged) + 1) // 2
        if len(merged) <= MAX_BATCH:
            batches[-2:] = [merged]
        else:
            batches[-2:] = [merged[:half], merged[half:]]
    return batches


def _unit_payload(unit: ClauseUnit) -> dict[str, object]:
    lines, used = [], 0
    for line in unit.lines:
        if used >= UNIT_MAX_CHARS:
            break
        text = line.text[: UNIT_MAX_CHARS - used]
        lines.append({"clause_id": line.clause_id, "text": text})
        used += len(text)
    return {"clause_id": unit.clause_id, "lines": lines}


class ChecklistRunner:
    """执行一份清单。"""

    def __init__(
        self,
        llm: LLMClient,
        prompts: PromptRenderer,
        *,
        embedder: Embedder | None = None,
        version: str = "v1",
        batch_size: int = BATCH_SIZE,
        concurrency: int = CONCURRENCY,
    ) -> None:
        """``embedder`` 为空时只用关键词定位。"""
        self.llm = llm
        self.prompts = prompts
        self.embedder = embedder
        self.version = version
        self.batch_size = batch_size
        self.semaphore = asyncio.Semaphore(concurrency)

    async def run(
        self,
        checklist: ChecklistSpec,
        index: ClauseIndex,
        *,
        stance: Stance = "neutral",
    ) -> ChecklistReviewResult:
        """逐批审查，返回 ``source="checklist"`` 的意见（含 ok / na 结论）。"""
        result = ChecklistReviewResult()
        candidates = await locate(checklist.items, index, embedder=self.embedder)
        batches = make_batches(checklist.items, self.batch_size)
        answers = await asyncio.gather(
            *(self._ask(b, candidates, checklist, stance, result) for b in batches)
        )
        got: dict[str, ItemVerdict] = {v.item_id: v for batch in answers for v in batch}
        missed = [i for i in checklist.items if i.id not in got]
        if missed:  # 漏答的项单独再问一次
            retry = await asyncio.gather(
                *(self._ask([i], candidates, checklist, stance, result) for i in missed)
            )
            got.update({v.item_id: v for batch in retry for v in batch})
        for item in checklist.items:
            verdict = got.get(item.id)
            if verdict is None:
                result.errors.append(f"{item.id}:no_answer")
                continue
            result.findings.append(self._finding(item, verdict, index))
        _log.info(
            "checklist_review_done",
            items=len(checklist.items),
            findings=len(result.findings),
            calls=result.calls,
            errors=len(result.errors),
        )
        return result

    async def _ask(
        self,
        batch: list[ChecklistItemSpec],
        candidates: dict[str, list[ClauseUnit]],
        checklist: ChecklistSpec,
        stance: Stance,
        result: ChecklistReviewResult,
    ) -> list[ItemVerdict]:
        units: dict[str, ClauseUnit] = {}
        for item in batch:
            for unit in candidates.get(item.id, []):
                units.setdefault(unit.clause_id, unit)
        prompt = self.prompts.render(
            PROMPT,
            self.version,
            contract_type=checklist.contract_type,
            stance=STANCE_LABELS[stance],
            items=[
                {
                    **item.model_dump(),
                    "candidates": [u.clause_id for u in candidates.get(item.id, [])],
                }
                for item in batch
            ],
            clauses=[_unit_payload(u) for u in units.values()],
        )
        ids = {i.id for i in batch}
        async with self.semaphore:
            result.calls += 1
            try:
                out = await self.llm.structured(
                    MODEL,
                    [{"role": "user", "content": prompt}],
                    BatchVerdicts,
                    name=f"{PROMPT}.{self.version}",
                )
            except AppError as exc:
                result.errors += [f"{i}:{exc.code}" for i in sorted(ids)]
                _log.warning("checklist_batch_failed", items=sorted(ids), code=exc.code)
                return []
        return [v for v in out.results if v.item_id in ids]

    @staticmethod
    def _finding(item: ChecklistItemSpec, v: ItemVerdict, index: ClauseIndex) -> Finding:
        clause_ids = [c for c in v.clause_ids if c in index.ids]
        if len(clause_ids) != len(v.clause_ids):
            _log.warning("checklist_unknown_clause_ids", item=item.id)
        return Finding(
            source="checklist",
            checklist_item_id=item.id,
            verdict=v.verdict,
            risk_level=v.risk_level,
            title=item.name,
            clause_ids=clause_ids,
            quote=v.quote or None,
            reason=v.reason,
            suggestion=v.suggestion or None,
        )
