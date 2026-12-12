"""生成评测用虚构合同（CR-07 / CR-09）。

读取 ``evals/contract-review/corpus/{templates,cases}.yaml``，输出到 ``evals/contract-review/``：
- ``files/<case_id>.docx|pdf``：docx 用 python-docx 生成；pdf 由 LibreOffice 转换；扫描件 pdf
  先用 pdftoppm 栅格化再合成（需要本机有 soffice、pdftoppm、pdfunite）。
- ``files/<case_id>.parsed.json``：MinerU content_list 格式。docx 来源加入 MinerU 式噪声
  （长段落拆分、全半角标点混用、空格丢失）以检验对齐；pdf 来源加入页眉页脚、页码，
  其中一部分不标类型，以检验 normalize 的启发式去除。
- ``segmentation.jsonl``（条款边界金标准，由生成器按结构直接给出，不依赖切分实现）、
  ``classify.jsonl``、``findings.jsonl``（AI 起草，``reviewed: false``；已人工审核
  ``reviewed: true`` 的记录重新生成时原样保留）。

用法：``uv run python scripts/make_eval_contracts.py [--only case_id ...] [--no-pdf]``
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from contract_review.infra import docx_content
from docx import Document
from docx.document import Document as DocxDocument
from docx.shared import Pt

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "evals" / "contract-review"
CORPUS = EVAL_DIR / "corpus"
FILES = EVAL_DIR / "files"
CN_DIGITS = "零一二三四五六七八九"
NUMBERING = (
    "article_cn",  # 第一条 标题；款不编号
    "article_cn_paren",  # 第一条 标题；（一）（二）
    "article_arabic",  # 第1条 标题；1）2）
    "arabic_dot",  # 1. 标题；1.1 1.2
    "cn_dun",  # 一、标题；（一）（二）
    "chapter_article",  # 第一章 …；第一条（全文连续编号）；款不编号
)
CHAPTERS = ("一般约定", "履行与责任", "其他事项")


def cn_number(n: int) -> str:
    """1 至 99 的中文小写数字（条款编号用）。"""
    if n < 10:
        return CN_DIGITS[n]
    tens, ones = divmod(n, 10)
    head = "" if tens == 1 else CN_DIGITS[tens]
    return f"{head}十{CN_DIGITS[ones] if ones else ''}"


def cn_amount(value: int) -> str:
    """整数元 → 中文大写金额（如 1280000 → 壹佰贰拾捌万元整）。"""
    digits = "零壹贰叁肆伍陆柒捌玖"
    units = ["", "拾", "佰", "仟"]

    def four(n: int) -> str:
        out, zero = "", False
        for i in range(3, -1, -1):
            d = n // 10**i % 10
            if d == 0:
                zero = bool(out)
            else:
                out += ("零" if zero else "") + digits[d] + units[i]
                zero = False
        return out

    if value == 0:
        return "零元整"
    yi, rest = divmod(value, 10**8)
    wan, ge = divmod(rest, 10**4)
    parts = ""
    if yi:
        parts += four(yi) + "亿"
    if wan:
        parts += ("零" if yi and wan < 1000 else "") + four(wan) + "万"
    elif yi and ge:
        parts += "零"
    if ge:
        parts += ("零" if (yi or wan) and ge < 1000 else "") + four(ge)
    return parts + "元整"


@dataclass
class Para:
    """生成的一个段落（或表格）及其所属条款。"""

    text: str
    style: str = "Normal"
    table: list[list[str]] | None = None
    owners: list[str] = field(default_factory=list)  # 由外到内：ch-1、c-3、c-3-2


def _fill(text: str, params: dict[str, Any]) -> str:
    return text.format(**params)


def build_case(
    case: dict[str, Any], tpl: dict[str, Any], defaults: dict[str, Any]
) -> tuple[list[Para], list[dict[str, Any]]]:
    """按模板与样例配置生成段落序列和 findings 金标准。"""
    params = {**defaults, **(case.get("params") or {})}
    params["amount_cn"] = cn_amount(int(params["amount_num"]))
    params["amount_cn_wrong"] = cn_amount(int(params["amount_num"]) + int(params["amount_delta"]))
    params["amount_num"] = f"{int(params['amount_num']):,}"
    style = case["numbering"]
    risks: dict[str, str] = case.get("risks") or {}
    paras: list[Para] = [Para(tpl["title"], "Title", owners=["c-0"])]
    paras += [Para(_fill(t, params), owners=["c-0"]) for t in tpl["preamble"]]
    gold: list[dict[str, Any]] = []

    articles: list[tuple[dict[str, Any], list[str], Any, dict[str, Any] | None]] = []
    for art in tpl["articles"]:
        body, table = art["paras"], art.get("table")
        variant = risks.get(art["key"])
        if variant:
            v = art["variants"][variant]
            risk_gold: dict[str, Any] = dict(v["gold"])
            if v.get("paras") is None:
                gold.append(
                    {
                        **{k: risk_gold[k] for k in ("checklist_item_id", "verdict", "risk_level")},
                        "clause_ids": [],
                        "note": risk_gold["note"],
                    }
                )
                continue
            body = v["paras"]
            table = v.get("table", table)
            articles.append((art, body, table, risk_gold))
        else:
            articles.append((art, body, table, None))

    chapter_of = _chapters(len(articles)) if style == "chapter_article" else None
    for i, (art, body, table, g) in enumerate(articles, start=1):
        owners_base: list[str] = []
        if chapter_of is not None:
            k = chapter_of[i - 1]
            owners_base = [f"ch-{k}"]
            if i == 1 or chapter_of[i - 2] != k:
                paras.append(Para(f"第{cn_number(k)}章 {CHAPTERS[k - 1]}", owners=owners_base))
        cid = f"c-{i}"
        paras.append(Para(_heading(style, i, art["title"]), owners=[*owners_base, cid]))
        for j, text in enumerate(body, start=1):
            paras.append(
                Para(
                    _sub(style, i, j, _fill(text, params)), owners=[*owners_base, cid, f"{cid}-{j}"]
                )
            )
        if table:
            rows = [[_fill(c, params) for c in row] for row in table]
            paras.append(Para("", table=rows, owners=list(paras[-1].owners)))
        if g is not None:
            gold.append(
                {
                    **{k: g[k] for k in ("checklist_item_id", "verdict", "risk_level")},
                    "clause_ids": [f"{cid}-{g['para']}"],
                    "note": g["note"],
                }
            )
    paras.append(Para(""))  # 签署区前空行（空段落不产生 Block）
    paras += [Para(_fill(t, params), owners=["c-sign"]) for t in tpl["signature"]]
    return paras, gold


def _chapters(n: int) -> list[int]:
    first = min(2, n)
    last = min(2, max(n - first, 0))
    return [1] * first + [2] * (n - first - last) + [3] * last


def _heading(style: str, i: int, title: str) -> str:
    return {
        "article_cn": f"第{cn_number(i)}条 {title}",
        "article_cn_paren": f"第{cn_number(i)}条 {title}",
        "chapter_article": f"第{cn_number(i)}条 {title}",
        "article_arabic": f"第{i}条 {title}",
        "arabic_dot": f"{i}. {title}",
        "cn_dun": f"{cn_number(i)}、{title}",
    }[style]


def _sub(style: str, i: int, j: int, text: str) -> str:
    if style in ("article_cn", "chapter_article"):
        return text
    if style in ("article_cn_paren", "cn_dun"):
        return f"（{cn_number(j)}）{text}"
    if style == "article_arabic":
        return f"{j}）{text}"
    return f"{i}.{j} {text}"


def render_docx(paras: list[Para], header: str, footer: str) -> DocxDocument:
    """段落序列 → docx。"""
    doc = Document()
    doc.styles["Normal"].font.size = Pt(11)
    for p in paras:
        if p.table is not None:
            table = doc.add_table(rows=len(p.table), cols=len(p.table[0]))
            table.style = "Table Grid"
            for r, row in enumerate(p.table):
                for c, val in enumerate(row):
                    table.cell(r, c).text = val
            continue
        doc.add_paragraph(p.text, style=p.style)
    doc.sections[0].header.paragraphs[0].text = header
    doc.sections[0].footer.paragraphs[0].text = footer
    doc.core_properties.author = "评测样例生成器"
    return doc


def gold_boundaries(paras: list[Para]) -> list[dict[str, str]]:
    """按段落所属条款计算每个条款的起止 Block（与 Block 编号规则一致：空段落不计，表格计一块）。"""
    spans: dict[str, list[str]] = {}
    n = 0
    for p in paras:
        if p.table is None and not p.text.strip():
            continue
        n += 1
        bid = f"b-{n:04d}"
        for owner in p.owners:
            spans.setdefault(owner, []).append(bid)
    return [
        {"clause_id": cid, "start_block_id": ids[0], "end_block_id": ids[-1]}
        for cid, ids in spans.items()
    ]


def noisy_docx_content(items: list[dict[str, Any]], rng: random.Random) -> list[dict[str, Any]]:
    """模拟 MinerU 对 docx 的识别差异：拆分长段落、标点全半角互换、丢空格。"""
    out: list[dict[str, Any]] = []
    for item in items:
        if item["type"] != "text":
            out.append(item)
            continue
        text = item["text"]
        if rng.random() < 0.3:
            text = text.replace("，", ",").replace("：", ":").replace("（", "(").replace("）", ")")
        if rng.random() < 0.3:
            text = text.replace(" ", "")
        cut = text.find("，", 18)
        if len(text) > 40 and cut > 0 and rng.random() < 0.5 and "text_level" not in item:
            out.append({**item, "text": text[: cut + 1]})
            out.append({**item, "text": text[cut + 1 :]})
            continue
        out.append({**item, "text": text})
    return out


def pdf_content(items: list[dict[str, Any]], untyped_furniture: bool) -> list[dict[str, Any]]:
    """pdf 来源的 content_list：每页页眉页脚 + 页码；``untyped_furniture`` 时不标类型。"""
    out = []
    for item in items:
        if untyped_furniture and item["type"] in ("header", "footer", "page_number"):
            out.append({**item, "type": "text"})
        else:
            out.append(item)
    for item in out:  # pdf 来源有 bbox（单位：点，A4 页面）
        item["bbox"] = [72.0, 72.0, 523.0, 90.0]
    return out


def _soffice_pdf(docx: Path, out_dir: Path) -> Path:
    subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(docx)],
        check=True,
        capture_output=True,
        timeout=180,
    )
    return out_dir / f"{docx.stem}.pdf"


def _scan_pdf(pdf: Path, target: Path) -> None:
    """模拟扫描件：栅格化每页再合成 pdf（没有文本层）。"""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        subprocess.run(
            ["pdftoppm", "-r", "60", "-gray", "-png", str(pdf), str(t / "p")], check=True
        )
        pages = []
        for png in sorted(t.glob("p-*.png")):
            subprocess.run(
                ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(t), str(png)],
                check=True,
                capture_output=True,
                timeout=180,
            )
            pages.append(png.with_suffix(".pdf"))
        subprocess.run(["pdfunite", *map(str, pages), str(target)], check=True)


def generate(only: set[str] | None, with_pdf: bool) -> list[dict[str, Any]]:
    """生成全部样例，返回样例元数据。"""
    templates = yaml.safe_load((CORPUS / "templates.yaml").read_text(encoding="utf-8"))
    spec = yaml.safe_load((CORPUS / "cases.yaml").read_text(encoding="utf-8"))
    FILES.mkdir(parents=True, exist_ok=True)
    results = []
    for case in spec["cases"]:
        case_id = case["case_id"]
        if case["numbering"] not in NUMBERING:
            raise ValueError(f"{case_id}：未知编号体系 {case['numbering']}")
        tpl = templates[case["type"]]
        paras, gold = build_case(case, tpl, spec["defaults"])
        params = {**spec["defaults"], **(case.get("params") or {})}
        doc = render_docx(paras, f"{tpl['title']}  编号 {params['contract_no']}", str(params["a"]))
        fmt = case["format"]
        meta = {"case": case, "gold": gold, "boundaries": gold_boundaries(paras)}
        results.append(meta)
        if only and case_id not in only:
            continue
        rng = random.Random(case_id)  # noqa: S311  测试数据噪声，非安全用途
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / f"{case_id}.docx"
            doc.save(str(src))
            if fmt == "docx":
                shutil.copy(src, FILES / f"{case_id}.docx")
                items = noisy_docx_content(docx_content.docx_to_content_list(src.read_bytes()), rng)
            else:
                old = docx_content.PARAGRAPHS_PER_PAGE
                docx_content.PARAGRAPHS_PER_PAGE = 12  # pdf 约 12 段一页，形成多页页眉页脚
                try:
                    raw = docx_content.docx_to_content_list(src.read_bytes())
                finally:
                    docx_content.PARAGRAPHS_PER_PAGE = old
                items = pdf_content(raw, untyped_furniture=(fmt == "scan"))
                if with_pdf:
                    pdf = _soffice_pdf(src, Path(tmp))
                    if fmt == "scan":
                        _scan_pdf(pdf, FILES / f"{case_id}.pdf")
                    else:
                        shutil.copy(pdf, FILES / f"{case_id}.pdf")
        (FILES / f"{case_id}.parsed.json").write_text(
            json.dumps(items, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    return results


def _reviewed_findings() -> dict[str, dict[str, Any]]:
    """已有 findings.jsonl 中人工审核过（``reviewed: true``）的记录，重新生成时原样保留。"""
    path = EVAL_DIR / "findings.jsonl"
    if not path.is_file():
        return {}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {r["case_id"]: r for r in rows if r.get("reviewed") is True}


def write_datasets(results: list[dict[str, Any]]) -> None:
    """写出 segmentation / classify / findings 三个数据集（人工审核过的 findings 不覆盖）。"""
    seg, cls, fnd = [], [], []
    reviewed = _reviewed_findings()
    for meta in results:
        case = meta["case"]
        ext = "docx" if case["format"] == "docx" else "pdf"
        file = f"files/{case['case_id']}.{ext}"
        tags = [case["type"], ext] + (["scanned"] if case["format"] == "scan" else [])
        base = {"case_id": case["case_id"], "file": file}
        seg.append(
            {**base, "numbering": case["numbering"], "tags": tags, "boundaries": meta["boundaries"]}
        )
        cls.append({**base, "contract_type": case["type"], "tags": tags})
        if case["case_id"] in reviewed:
            fnd.append(reviewed[case["case_id"]])
        elif meta["gold"]:
            fnd.append(
                {
                    **base,
                    "contract_type": case["type"],
                    "stance": case["stance"],
                    "tags": tags,
                    "reviewed": False,
                    "gold": meta["gold"],
                }
            )
    for name, rows in (("segmentation", seg), ("classify", cls), ("findings", fnd)):
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        (EVAL_DIR / f"{name}.jsonl").write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*", help="只重新生成这些样例的文件（数据集总是全量写出）")
    parser.add_argument("--no-pdf", action="store_true", help="不调用 LibreOffice 生成 pdf 文件")
    args = parser.parse_args(argv)
    results = generate(set(args.only) if args.only else None, with_pdf=not args.no_pdf)
    write_datasets(results)
    total = sum(len(m["gold"]) for m in results)
    print(f"生成 {len(results)} 份样例，findings 金标准 {total} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
