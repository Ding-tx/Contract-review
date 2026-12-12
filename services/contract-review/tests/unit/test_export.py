"""CR-20：批注版 Word（跨 run 拆分、整段 / 标题兜底、pdf 来源重建、汇总表）与下载用例。"""

import io
import uuid
from dataclasses import replace
from typing import Any

import pytest
from adp_core.errors import AppError
from adp_core.storage import InMemoryStorage
from contract_review import evals
from contract_review.domain.export.docx_annotator import (
    LAW_PENDING,
    SUMMARY_TITLE,
    annotate_docx,
    build_annotated_docx,
    comment_lines,
)
from contract_review.domain.findings import Finding, LawRef
from contract_review.domain.models import Actor, AuditEvent, ReviewTask
from contract_review.domain.parsing.pipeline import structure
from contract_review.domain.results import Feedback, ResultService, StoredFinding
from contract_review.infra.docx_content import docx_to_content_list, read_paragraphs
from docx import Document
from docx.oxml.ns import qn

W_RANGE_START, W_RANGE_END = qn("w:commentRangeStart"), qn("w:commentRangeEnd")


def _doc_with_split_runs() -> bytes:
    doc = Document()
    doc.add_paragraph("采购合同", style="Title")
    doc.add_paragraph("第一条 违约责任")
    p = doc.add_paragraph()
    p.add_run("甲方逾期付款的，")
    bold = p.add_run("每逾期一日按逾期金额的千分之五")
    bold.bold = True
    p.add_run("向乙方支付违约金。")
    doc.add_paragraph("第二条 争议解决")
    doc.add_paragraph("争议提交甲方所在地法院诉讼解决。")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _structured(data: bytes) -> Any:
    return structure(docx_to_content_list(data), read_paragraphs(data))


def _f(**kw: Any) -> Finding:
    base: dict[str, Any] = {
        "source": "checklist",
        "checklist_item_id": "PUR-007",
        "verdict": "risk",
        "risk_level": "high",
        "title": "违约责任对等性",
        "clause_ids": ["c-1"],
        "reason": "不对等",
        "suggestion": "改为对等",
    }
    return Finding(**{**base, **kw})


def _commented_text(paragraph: Any) -> str:
    """段落中 commentRangeStart 与 commentRangeEnd 之间的文字。"""
    inside, parts = False, []
    for child in paragraph._p:
        if child.tag == W_RANGE_START:
            inside = True
        elif child.tag == W_RANGE_END:
            inside = False
        elif inside and child.tag == qn("w:r"):
            parts.append("".join(t.text or "" for t in child.iter(qn("w:t"))))
    return "".join(parts)


def test_quote_across_runs_is_split_exactly() -> None:
    data = _doc_with_split_runs()
    s = _structured(data)
    quote = "付款的，每逾期一日"
    out, report = annotate_docx(data, s.blocks, s.segmentation.clauses, [_f(quote=quote)])
    doc = Document(io.BytesIO(out))
    para = doc.paragraphs[2]
    assert para.text == "甲方逾期付款的，每逾期一日按逾期金额的千分之五向乙方支付违约金。"
    assert _commented_text(para) == quote
    bold = [r.text for r in para.runs if r.bold]
    assert "".join(bold) == "每逾期一日按逾期金额的千分之五"  # 拆分后格式保留
    assert report.exact == 1
    (comment,) = doc.comments
    assert comment.author == "合同初审助手"
    assert comment.text.splitlines()[0] == "【高风险】违约责任对等性"


def test_fallbacks_whole_paragraph_and_title() -> None:
    data = _doc_with_split_runs()
    s = _structured(data)
    findings = [
        _f(quote="原文里没有的句子", clause_ids=["c-2"]),
        _f(verdict="missing", clause_ids=[], quote=None, title="缺少验收条款"),
    ]
    out, report = annotate_docx(data, s.blocks, s.segmentation.clauses, findings)
    doc = Document(io.BytesIO(out))
    assert (report.exact, report.paragraph, report.fallback) == (0, 1, 1)
    assert _commented_text(doc.paragraphs[3]).startswith("第二条")
    assert _commented_text(doc.paragraphs[0]) == "采购合同"
    assert [c.text.splitlines()[0] for c in doc.comments][1] == "【高风险·缺失】缺少验收条款"


def test_summary_table_appended() -> None:
    data = _doc_with_split_runs()
    s = _structured(data)
    ref = LawRef(law_id="civil-code-2020", article_no="585",
                 title="《中华人民共和国民法典》第五百八十五条", validity="现行有效")  # fmt: skip
    findings = [_f(quote="千分之五", law_refs=[ref]), _f(risk_level="low", clause_ids=["c-2"])]
    out, _ = annotate_docx(data, s.blocks, s.segmentation.clauses, findings)
    doc = Document(io.BytesIO(out))
    assert SUMMARY_TITLE in [p.text for p in doc.paragraphs]
    table = doc.tables[-1]
    assert [c.text for c in table.rows[0].cells][:3] == ["序号", "风险等级", "问题"]
    assert len(table.rows) == 3
    assert table.rows[1].cells[3].text == "第一条"
    assert table.rows[1].cells[6].text == ref.title
    assert table.rows[2].cells[1].text == "低风险"


def test_comment_lines_law_pending() -> None:
    lines = comment_lines(_f(citation_status="law_unverified"))
    assert lines == ["【高风险】违约责任对等性", "理由：不对等", "建议：改为对等",
                     f"依据：{LAW_PENDING}"]  # fmt: skip


def test_pdf_source_builds_new_docx() -> None:
    case = {"case_id": "sales-003", "file": "files/sales-003.pdf"}
    s = evals.structured_case(case)
    body = [b for b in s.blocks if b.type == "paragraph"]
    target = body[3]
    clause = next(c for c in _iter(s.segmentation.clauses) if target.block_id in c.block_ids)
    quote = target.text[2:12]
    findings = [_f(clause_ids=[clause.clause_id], quote=quote)]
    out, report = build_annotated_docx(s.blocks, s.segmentation.clauses, findings)
    doc = Document(io.BytesIO(out))
    assert report.exact == 1
    texts = [p.text for p in doc.paragraphs]
    assert target.text in texts and SUMMARY_TITLE in texts
    assert not any(b.text in texts for b in s.blocks if b.type in ("header", "footer") and b.text)
    assert len(doc.comments) == 1


def _iter(clauses: list[Any]) -> list[Any]:
    out = []
    for c in clauses:
        out.append(c)
        out += _iter(c.children)
    return out


# ---------- 下载用例 ----------

TENANT = uuid.uuid4()
ACTOR = Actor(user_id=uuid.uuid4(), tenant_id=TENANT)


class Tasks:
    def __init__(self, task: ReviewTask) -> None:
        self.task = task

    async def add(self, task: ReviewTask) -> ReviewTask:
        raise NotImplementedError

    async def get(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> ReviewTask | None:
        ok = (tenant_id, task_id) == (self.task.tenant_id, self.task.id)
        return self.task if ok else None

    async def fail(self, task_id: uuid.UUID, error_code: int, error_message: str) -> None:
        raise NotImplementedError

    async def cancel(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> bool:
        raise NotImplementedError


class Results:
    def __init__(self, key: str | None) -> None:
        self.key = key

    async def annotated_key(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> str | None:
        return self.key

    async def list_findings(
        self, tenant_id: uuid.UUID, task_id: uuid.UUID, risk_level: str | None = None
    ) -> list[StoredFinding]:
        return []

    async def finding_exists(self, tenant_id: uuid.UUID, finding_id: uuid.UUID) -> bool:
        return False

    async def add_feedback(self, tenant_id: uuid.UUID, feedback: Feedback) -> None:
        return None


class Recorder:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def record(self, event: AuditEvent) -> None:
        self.events.append(event)

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass


def _task(status: str) -> ReviewTask:
    return ReviewTask(id=uuid.uuid4(), tenant_id=TENANT, contract_id=uuid.uuid4(),
                      created_by=uuid.uuid4(), status=status)  # type: ignore[arg-type]  # fmt: skip


async def _service(task: ReviewTask, key: str | None) -> tuple[ResultService, Recorder]:
    storage = InMemoryStorage()
    await storage.put("k/annotated.docx", b"DOCX")
    rec = Recorder()
    return ResultService(Tasks(task), Results(key), storage, rec, rec), rec


async def test_download_succeeded_task() -> None:
    task = _task("succeeded")
    svc, rec = await _service(task, "k/annotated.docx")
    file = await svc.download_annotated(ACTOR, task.id)
    assert file.data == b"DOCX" and file.filename.endswith(".docx")
    assert [e.action for e in rec.events] == ["download_annotated"]


@pytest.mark.parametrize(("status", "key"), [("reviewing", "k/annotated.docx"),
                                             ("failed", None), ("succeeded", None)])  # fmt: skip
async def test_download_not_ready_is_30006(status: str, key: str | None) -> None:
    task = _task(status)
    svc, _ = await _service(task, key)
    with pytest.raises(AppError) as exc:
        await svc.download_annotated(ACTOR, task.id)
    assert exc.value.code == 30006


async def test_download_other_tenant_is_404() -> None:
    task = _task("succeeded")
    svc, _ = await _service(replace(task, tenant_id=uuid.uuid4()), "k/annotated.docx")
    with pytest.raises(AppError) as exc:
        await svc.download_annotated(ACTOR, task.id)
    assert exc.value.code == 10004
