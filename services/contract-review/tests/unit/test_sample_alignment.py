"""CR-07 完成标准：3 份样例 docx 的 Block → paragraph_idx 对齐成功率 ≥ 95%，页眉页脚被去除。"""

import json
from pathlib import Path

import pytest
from contract_review.domain.parsing.locator import MIN_ALIGN_RATE, build_docx_blocks
from contract_review.domain.parsing.normalize import normalize
from contract_review.infra.docx_content import read_paragraphs

FILES = Path(__file__).resolve().parents[4] / "evals" / "contract-review" / "files"
DOCX_SAMPLES = ["purchase-001", "nda-001", "sales-amount-mismatch"]
PDF_SAMPLES = ["lease-scan-003", "sales-003", "labor_outsourcing-002", "other-003"]


def _items(case_id: str) -> list[dict[str, object]]:
    data: list[dict[str, object]] = json.loads(
        (FILES / f"{case_id}.parsed.json").read_text(encoding="utf-8")
    )
    return data


def _gold_block_count(case_id: str) -> int:
    for line in (FILES.parent / "segmentation.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["case_id"] == case_id:
            return max(int(b["end_block_id"][2:]) for b in row["boundaries"])
    raise AssertionError(case_id)


def _furniture(items: list[dict[str, object]]) -> set[str]:
    return {
        str(i["text"])
        for i in items
        if i["type"] in ("header", "footer", "page_number")
        or ("页" in str(i.get("text", "")) and "共" in str(i.get("text", "")))
    }


@pytest.mark.parametrize("case_id", DOCX_SAMPLES)
def test_sample_docx_alignment_rate(case_id: str) -> None:
    paragraphs = read_paragraphs((FILES / f"{case_id}.docx").read_bytes())
    items = _items(case_id)
    blocks, report = build_docx_blocks(paragraphs, items)
    assert report.total > 10
    assert report.rate >= MIN_ALIGN_RATE, report
    assert report.used_mineru
    texts = {p.index: p.text.strip() for p in paragraphs}
    for b in blocks:
        if b.type != "table":
            assert b.source_ref.paragraph_idx is not None
            assert texts[b.source_ref.paragraph_idx] == b.text
    assert any(b.type == "table" for b in blocks) == (case_id == "purchase-001")
    assert not ({b.text for b in blocks} & _furniture(items))
    assert len(blocks) == _gold_block_count(case_id)  # 与生成器的块序列一一对应


@pytest.mark.parametrize("case_id", PDF_SAMPLES)
def test_sample_pdf_furniture_removed(case_id: str) -> None:
    items = _items(case_id)
    blocks = normalize(items)
    assert len({i["page_idx"] for i in items}) >= 2
    assert not ({b.text for b in blocks} & _furniture(items))
    assert all(b.source_ref.page is not None and b.bbox is not None for b in blocks)
    assert len(blocks) == _gold_block_count(case_id)  # 页眉页脚、页码全部去除，正文一块不少
