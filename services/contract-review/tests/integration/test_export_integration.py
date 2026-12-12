"""CR-20：批注版 docx 能被 LibreOffice headless 打开并转成 PDF（兼容性，技术设计 §4）。"""

from collections.abc import Awaitable, Callable

import pytest
from contract_review import evals
from contract_review.domain.export.docx_annotator import annotate_docx, build_annotated_docx
from contract_review.domain.findings import Finding
from contract_review.infra.fake_parser import default_fixture_dir

pytestmark = pytest.mark.integration


def _finding(clause_id: str, quote: str) -> Finding:
    return Finding(source="checklist", checklist_item_id="X-001", verdict="risk",
                   risk_level="high", title="测试意见", clause_ids=[clause_id], quote=quote,
                   reason="理由", suggestion="建议")  # fmt: skip


async def test_docx_source_converts_with_libreoffice(
    docx_to_pdf: Callable[[bytes], Awaitable[bytes]],
) -> None:
    case = {"case_id": "purchase-001", "file": "files/purchase-001.docx"}
    s = evals.structured_case(case)
    files = default_fixture_dir()
    assert files is not None
    original = (files / "purchase-001.docx").read_bytes()
    findings = [_finding("c-3-1", "支付合同总价的100%"), _finding("c-6", "违约金")]
    out, report = annotate_docx(original, s.blocks, s.segmentation.clauses, findings)
    assert report.exact == 2
    assert (await docx_to_pdf(out)).startswith(b"%PDF")


async def test_pdf_source_converts_with_libreoffice(
    docx_to_pdf: Callable[[bytes], Awaitable[bytes]],
) -> None:
    s = evals.structured_case({"case_id": "lease-scan-003", "file": "files/lease-scan-003.pdf"})
    clause = s.segmentation.clauses[1]
    out, _ = build_annotated_docx(
        s.blocks, s.segmentation.clauses, [_finding(clause.clause_id, "")]
    )
    assert (await docx_to_pdf(out)).startswith(b"%PDF")
