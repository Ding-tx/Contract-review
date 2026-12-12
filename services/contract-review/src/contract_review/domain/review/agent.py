"""单点审查 Agent（技术设计 §3.5）。

对 ``select_for_agent`` 选出的清单项做深审：模型每一步输出一个 JSON（``AgentStep``），
要么调用一个工具，要么 ``finish`` 给出结论。自建循环而不用原生 tool calling，
好处是每步都走 Gateway 的 JSON Schema 校验（vLLM guided decoding），与清单审查一致。

- 工具：``search_law`` / ``get_article``（MCP: mcp-law-search）、``get_clause`` /
  ``search_contract``（本合同）、``get_standard_clause``（客户标准条款，未配置时返回未找到）。
- 最多 ``MAX_TOOL_CALLS`` 次工具调用；用完后要求模型直接给出当前最佳结论。
- 每次工具调用记入 ``AgentRun.tool_calls``（workflow 存入状态），出处校验（CR-17）
  只承认在记录里出现过的法条。
- 模型调用失败时返回 ``finding=None`` 与错误码，workflow 保留清单审查的原结论。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from adp_core.errors import AppError
from adp_core.logging import get_logger
from pydantic import BaseModel, Field, model_validator

from contract_review.domain.checklists import ChecklistItemSpec
from contract_review.domain.findings import Finding, LawRef
from contract_review.domain.models import Stance
from contract_review.domain.ports import LawToolError, LawTools, LLMClient, Message, PromptRenderer
from contract_review.domain.review.checklist_runner import STANCE_LABELS, locate
from contract_review.domain.review.clauses import ClauseIndex, ClauseUnit

_log = get_logger(__name__)
MODEL = "chat-main"
PROMPT = "agent_system"
MAX_TOOL_CALLS = 6
SEARCH_TOP_K = 5
SNIPPET_CHARS = 300
ARTICLE_CHARS = 1500
CLAUSE_CHARS = 1500
CONTRACT_HITS = 3
UNVERIFIED = "未核验"
_PUNCT = re.compile(r"[\W_]+")  # 标点与空白（汉字属于 \w）


class AgentLawRef(BaseModel):
    """模型给出的法规引用；标题与效力以工具记录为准。"""

    law_id: str
    article_no: str
    title: str | None = None


class AgentConclusion(BaseModel):
    """结论（清单审查输出 Schema + law_refs）。"""

    verdict: Literal["risk", "ok", "missing", "na"]
    risk_level: Literal["high", "medium", "low"] | None = None
    clause_ids: list[str] = Field(default_factory=list)
    quote: str | None = None
    reason: str
    suggestion: str | None = None
    law_refs: list[AgentLawRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _level(self) -> AgentConclusion:
        if self.verdict in ("risk", "missing") and self.risk_level is None:
            raise ValueError("verdict 为 risk 或 missing 时必须给出 risk_level")
        if self.verdict in ("ok", "na"):
            self.risk_level = None
        return self


class AgentStep(BaseModel):
    """模型的一步：调用一个工具，或 ``finish`` 并给出 ``conclusion``。"""

    thought: str = ""
    action: Literal[
        "search_law",
        "get_article",
        "get_clause",
        "search_contract",
        "get_standard_clause",
        "finish",
    ]
    args: dict[str, Any] = Field(default_factory=dict)
    conclusion: AgentConclusion | None = None

    @model_validator(mode="after")
    def _finish(self) -> AgentStep:
        if self.action == "finish" and self.conclusion is None:
            raise ValueError("action 为 finish 时必须给出 conclusion")
        return self


class SeenArticle(BaseModel):
    """工具返回过的法条（出处校验的依据）。"""

    law_id: str
    article_no: str
    law_name: str = ""
    article_label: str = ""
    validity: str = ""

    @property
    def key(self) -> tuple[str, str]:
        """(law_id, article_no)。"""
        return (self.law_id, self.article_no)

    @property
    def title(self) -> str:
        """如"《中华人民共和国民法典》第五百八十五条"。"""
        return f"《{self.law_name}》{self.article_label}" if self.law_name else self.article_no


class ToolCallRecord(BaseModel):
    """一次工具调用记录（存入 workflow 状态，可 JSON 序列化）。"""

    step: int
    tool: str
    args: dict[str, Any]
    ok: bool
    error: str | None = None
    articles: list[SeenArticle] = Field(default_factory=list)


@dataclass
class AgentRun:
    """一个清单项的深审结果。"""

    item_id: str
    finding: Finding | None
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    llm_calls: int = 0
    exhausted: bool = False
    error: str | None = None

    @property
    def seen_articles(self) -> dict[tuple[str, str], SeenArticle]:
        """本次深审中工具返回过的全部法条。"""
        return {a.key: a for call in self.tool_calls for a in call.articles}


def _bigrams(text: str) -> set[str]:
    chars = _PUNCT.sub("", text)
    return {chars[i : i + 2] for i in range(len(chars) - 1)} or ({chars} if chars else set())


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "……"


def _seen(item: Mapping[str, Any]) -> SeenArticle:
    return SeenArticle(
        law_id=str(item.get("law_id", "")),
        article_no=str(item.get("article_no", "")),
        law_name=str(item.get("law_name", "")),
        article_label=str(item.get("article_label", "")),
        validity=str(item.get("validity", "")),
    )


class _Tools:
    """本次深审可用的工具；返回 (给模型看的结果, 记录的法条)。"""

    def __init__(
        self,
        law: LawTools,
        index: ClauseIndex,
        standard_clauses: Mapping[str, str],
    ) -> None:
        self.law = law
        self.index = index
        self.standard_clauses = standard_clauses

    async def run(self, tool: str, args: dict[str, Any]) -> tuple[Any, list[SeenArticle]]:
        if tool == "search_law":
            query = str(args.get("query", "")).strip()
            if not query:
                raise ValueError("search_law 需要 query")
            hits = await self.law.search_law(query, SEARCH_TOP_K)
            seen = [_seen(h) for h in hits]
            shown = [
                {
                    "law_id": h.get("law_id"),
                    "law_name": h.get("law_name"),
                    "article_no": h.get("article_no"),
                    "article_label": h.get("article_label"),
                    "validity": h.get("validity"),
                    "content": _clip(str(h.get("content", "")), SNIPPET_CHARS),
                }
                for h in hits
            ]
            return {"results": shown}, seen
        if tool == "get_article":
            law_id, article_no = str(args.get("law_id", "")), str(args.get("article_no", ""))
            if not law_id or not article_no:
                raise ValueError("get_article 需要 law_id 与 article_no")
            art = await self.law.get_article(law_id, article_no)
            if not art.get("found"):
                return {"found": False}, []
            seen = [_seen({**art, "law_id": law_id, "article_no": article_no})]
            return {**art, "content": _clip(str(art.get("content", "")), ARTICLE_CHARS)}, seen
        if tool == "get_clause":
            return self._clause(str(args.get("clause_id", ""))), []
        if tool == "search_contract":
            return self._search_contract(str(args.get("query", ""))), []
        if tool == "get_standard_clause":
            text = self.standard_clauses.get(str(args.get("item_id", "")))
            return ({"found": True, "text": text} if text else {"found": False}), []
        raise ValueError(f"未知工具：{tool}")

    def _clause(self, clause_id: str) -> dict[str, Any]:
        unit = self.index.unit(clause_id)
        if unit is not None:
            return {"found": True, "clause_id": clause_id, "text": _clip(unit.text, CLAUSE_CHARS)}
        lines = [
            line.text for u in self.index.units for line in u.lines if line.clause_id == clause_id
        ]
        if not lines:
            return {"found": False}
        return {
            "found": True,
            "clause_id": clause_id,
            "text": _clip("\n".join(lines), CLAUSE_CHARS),
        }

    def _search_contract(self, query: str) -> dict[str, Any]:
        grams = _bigrams(query)
        if not grams:
            raise ValueError("search_contract 需要 query")
        scored = []
        for pos, unit in enumerate(self.index.units):
            hit = len(grams & _bigrams(unit.text))
            if hit:
                scored.append((hit, -pos, unit))
        scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
        return {
            "results": [
                {"clause_id": u.clause_id, "title": u.title, "text": _clip(u.text, SNIPPET_CHARS)}
                for _, _, u in scored[:CONTRACT_HITS]
            ]
        }


def _clauses_payload(units: list[ClauseUnit]) -> list[dict[str, Any]]:
    out = []
    for unit in units:
        lines, used = [], 0
        for line in unit.lines:
            if used >= CLAUSE_CHARS:
                break
            text = line.text[: CLAUSE_CHARS - used]
            lines.append({"clause_id": line.clause_id, "text": text})
            used += len(text)
        out.append({"clause_id": unit.clause_id, "lines": lines})
    return out


class ReviewAgent:
    """单点审查 Agent。每个清单项独立运行，互不共享工具记录。"""

    def __init__(
        self,
        llm: LLMClient,
        prompts: PromptRenderer,
        law: LawTools,
        *,
        version: str = "v1",
        max_tool_calls: int = MAX_TOOL_CALLS,
        standard_clauses: Mapping[str, str] | None = None,
    ) -> None:
        """``standard_clauses``：清单项 ID → 客户标准条款文本（未配置时工具返回未找到）。"""
        self.llm = llm
        self.prompts = prompts
        self.law = law
        self.version = version
        self.max_tool_calls = max_tool_calls
        self.standard_clauses = standard_clauses or {}

    async def review(
        self,
        item: ChecklistItemSpec,
        index: ClauseIndex,
        *,
        contract_type: str,
        stance: Stance = "neutral",
        prior: Finding | None = None,
    ) -> AgentRun:
        """深审一个清单项；``prior`` 为清单审查的初步结论。"""
        run = AgentRun(item_id=item.id, finding=None)
        units = [u for cid in (prior.clause_ids if prior else []) if (u := index.unit(cid))]
        if not units:
            units = (await locate([item], index))[item.id]
        system = self.prompts.render(
            PROMPT,
            self.version,
            contract_type=contract_type,
            stance=STANCE_LABELS[stance],
            item=item.model_dump(),
            prior=prior.model_dump(include={"verdict", "risk_level", "reason"}) if prior else None,
            clauses=_clauses_payload(units),
            max_tool_calls=self.max_tool_calls,
        )
        messages: list[Message] = [
            {"role": "system", "content": system},
            {"role": "user", "content": f"请开始深审清单项 {item.id}。"},
        ]
        tools = _Tools(self.law, index, self.standard_clauses)
        try:
            conclusion = await self._loop(run, messages, tools)
        except AppError as exc:
            run.error = f"{item.id}:{exc.code}"
            _log.warning("agent_review_failed", item=item.id, code=exc.code)
            return run
        run.finding = self._finding(item, conclusion, index, run)
        _log.info(
            "agent_review_done",
            item=item.id,
            tools=[c.tool for c in run.tool_calls],
            llm_calls=run.llm_calls,
            exhausted=run.exhausted,
        )
        return run

    async def _loop(self, run: AgentRun, messages: list[Message], tools: _Tools) -> AgentConclusion:
        name = f"{PROMPT}.{self.version}"
        while len(run.tool_calls) < self.max_tool_calls:
            run.llm_calls += 1
            step = await self.llm.structured(MODEL, messages, AgentStep, name=name)
            if step.action == "finish" and step.conclusion is not None:
                return step.conclusion
            messages.append(
                {"role": "assistant", "content": step.model_dump_json(exclude={"conclusion"})}
            )
            messages.append({"role": "user", "content": await self._call(run, step, tools)})
        run.exhausted = True
        messages.append(
            {
                "role": "user",
                "content": (
                    f"工具调用次数已用完（{self.max_tool_calls} 次）。"
                    "请根据已获得的信息直接给出当前最佳结论，只输出结论 JSON。"
                ),
            }
        )
        run.llm_calls += 1
        return await self.llm.structured(MODEL, messages, AgentConclusion, name=name)

    @staticmethod
    async def _call(run: AgentRun, step: AgentStep, tools: _Tools) -> str:
        record = ToolCallRecord(
            step=len(run.tool_calls) + 1, tool=step.action, args=step.args, ok=True
        )
        run.tool_calls.append(record)
        try:
            result, record.articles = await tools.run(step.action, step.args)
        except LawToolError:
            record.ok, record.error = False, "unavailable"
            result = {"error": "法规检索工具暂时不可用，请基于已有信息判断，不要编造法条。"}
        except ValueError as exc:
            record.ok, record.error = False, "bad_args"
            result = {"error": str(exc)}
        payload = json.dumps(result, ensure_ascii=False)
        return f"工具结果（{step.action}，第 {record.step} 次）：\n{payload}"

    @staticmethod
    def _finding(
        item: ChecklistItemSpec, c: AgentConclusion, index: ClauseIndex, run: AgentRun
    ) -> Finding:
        seen = run.seen_articles
        refs: list[LawRef] = []
        for ref in c.law_refs:
            art = seen.get((ref.law_id, ref.article_no))
            if art is not None:
                refs.append(
                    LawRef(
                        law_id=art.law_id,
                        article_no=art.article_no,
                        title=art.title,
                        validity=art.validity,
                    )
                )
            else:  # 不在工具记录中，交给出处校验（CR-17）移除并标注
                refs.append(
                    LawRef(
                        law_id=ref.law_id,
                        article_no=ref.article_no,
                        title=ref.title or ref.article_no,
                        validity=UNVERIFIED,
                    )
                )
        return Finding(
            source="agent",
            checklist_item_id=item.id,
            verdict=c.verdict,
            risk_level=c.risk_level,
            title=item.name,
            clause_ids=[cid for cid in c.clause_ids if cid in index.ids],
            quote=c.quote or None,
            reason=c.reason,
            suggestion=c.suggestion or None,
            law_refs=refs,
        )
