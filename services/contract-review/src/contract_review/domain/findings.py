"""审查意见（技术设计 §3，契约 Finding）。规则、清单、Agent 三个来源共用。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

FindingSource = Literal["rule", "checklist", "agent"]
Verdict = Literal["risk", "missing", "ok", "na"]
RiskLevel = Literal["high", "medium", "low"]
CitationStatus = Literal["verified", "fuzzy_fixed", "law_unverified"]
RISK_ORDER: dict[str | None, int] = {"high": 0, "medium": 1, "low": 2, None: 3}


class LawRef(BaseModel):
    """法规引用（只能来自法规检索工具的返回，CR-17 校验）。"""

    law_id: str
    article_no: str
    title: str
    validity: str


class Finding(BaseModel):
    """一条审查意见。``quote`` 必须是原文逐字片段（出处校验见 CR-17）。"""

    source: FindingSource
    checklist_item_id: str | None = None
    verdict: Verdict
    risk_level: RiskLevel | None = None
    title: str
    clause_ids: list[str] = Field(default_factory=list)
    quote: str | None = None
    locator: dict[str, Any] | None = None
    reason: str
    suggestion: str | None = None
    law_refs: list[LawRef] = Field(default_factory=list)
    citation_status: CitationStatus = "verified"
