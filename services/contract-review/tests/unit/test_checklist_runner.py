"""CR-12：清单驱动审查（FakeLLM 覆盖 risk / ok / missing / na 四种结论）。"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from adp_llm import Gateway
from adp_llm.fake import FakeLLM
from contract_review.domain.checklists import ChecklistItemSpec, ChecklistSpec, parse_checklist
from contract_review.domain.parsing.models import Block, block_id
from contract_review.domain.parsing.segmenter import segment
from contract_review.domain.review.checklist_runner import (
    BatchVerdicts,
    ChecklistRunner,
    ItemVerdict,
    locate,
    make_batches,
)
from contract_review.domain.review.clauses import ClauseIndex
from contract_review.infra.llm import GatewayLLM, prompt_registry
from contract_review.settings import Settings
from pydantic import ValidationError

LINES = [
    "<title>采购合同",
    "甲方（买方）：示例甲公司",
    "第一条 合同价款",
    "总价为人民币100,000元。",
    "第二条 付款方式",
    "甲方于合同签订后三日内支付全部价款。",
    "第三条 违约责任",
    "甲方逾期付款的，每日按应付金额千分之五支付违约金。",
    "乙方逾期交货的，每日按货值万分之三支付违约金。",
    "第四条 争议解决",
    "争议可提交仲裁，也可向甲方所在地法院起诉。",
    "<sig>甲方（盖章）：",
]


def _index() -> ClauseIndex:
    blocks = []
    for n, line in enumerate(LINES, start=1):
        kind, text = "paragraph", line
        if line.startswith("<sig>"):
            kind, text = "signature", line[5:]
        elif line.startswith("<title>"):
            kind, text = "title", line[7:]
        blocks.append(Block(block_id=block_id(n), type=kind, text=text))
    return ClauseIndex(blocks, segment(blocks).clauses)


def _item(item_id: str, name: str, hints: list[str]) -> ChecklistItemSpec:
    return ChecklistItemSpec(id=item_id, name=name, description=name, locate_hints=hints)


SEED_PURCHASE = (
    Path(__file__).resolve().parents[4] / "deploy/seed/contract-review/checklists/purchase.yaml"
).read_bytes()
ITEMS = [
    _item("PUR-005", "付款节点", ["付款", "支付"]),
    _item("PUR-007", "违约责任对等性", ["违约", "违约金"]),
    _item("PUR-012", "质量标准与验收", ["验收", "质量"]),
    _item("PUR-015", "争议解决", ["争议", "仲裁", "法院"]),
    _item("PUR-020", "知识产权担保", ["知识产权"]),
]
CHECKLIST = ChecklistSpec(contract_type="purchase", version="t", items=ITEMS)

VERDICTS: dict[str, dict[str, Any]] = {
    "PUR-005": {"verdict": "risk", "risk_level": "high", "clause_ids": ["c-2-1"],
                "quote": "甲方于合同签订后三日内支付全部价款", "reason": "全额预付",
                "suggestion": "改为分期"},
    "PUR-007": {"verdict": "risk", "risk_level": "medium", "clause_ids": ["c-3-1", "c-3-2", "c-99"],
                "quote": "每日按应付金额千分之五", "reason": "不对等", "suggestion": "对等约定"},
    "PUR-012": {"verdict": "missing", "risk_level": "high", "clause_ids": [], "quote": None,
                "reason": "未约定验收", "suggestion": "补充验收条款"},
    "PUR-015": {"verdict": "ok", "risk_level": "low", "clause_ids": ["c-4-1"], "quote": None,
                "reason": "已约定", "suggestion": None},
    "PUR-020": {"verdict": "na", "risk_level": None, "clause_ids": [], "quote": None,
                "reason": "标的不含软件", "suggestion": None},
}  # fmt: skip


def _content(ids: list[str]) -> dict[str, Any]:
    return {"results": [{"item_id": i, **VERDICTS[i]} for i in ids]}


def _runner(
    make_settings: Callable[..., Settings], rules: list[dict[str, Any]], **kwargs: Any
) -> tuple[ChecklistRunner, FakeLLM]:
    fake = FakeLLM(rules)
    llm = GatewayLLM(Gateway(make_settings(), backend=fake))
    return ChecklistRunner(llm, prompt_registry(), **kwargs), fake


async def test_locate_keyword_top3() -> None:
    found = await locate(ITEMS, _index())
    assert found["PUR-007"][0].clause_id == "c-3"
    assert [u.clause_id for u in found["PUR-015"]] == ["c-4"]
    assert found["PUR-012"] == []
    assert all(len(v) <= 3 for v in found.values())


class FakeEmbedder:
    async def embed(self, texts: list[str], model: str = "embed") -> list[list[float]]:
        return [[1.0, 0.0] if "知识产权" in t or "争议" in t else [0.0, 1.0] for t in texts]


async def test_locate_with_vectors_adds_semantic_candidates() -> None:
    found = await locate(ITEMS, _index(), embedder=FakeEmbedder())
    # 知识产权项没有关键词命中，向量相似度把"争议解决"条带进候选
    assert [u.clause_id for u in found["PUR-020"]] == ["c-4"]


@pytest.mark.parametrize(
    ("n", "size", "expected"),
    [(5, 4, [5]), (8, 4, [4, 4]), (9, 4, [4, 5]), (10, 4, [4, 3, 3]), (30, 4, [4] * 6 + [3, 3]),
     (2, 4, [2]), (12, 3, [3, 3, 3, 3]), (11, 5, [5, 3, 3])],
)  # fmt: skip
def test_make_batches_sizes(n: int, size: int, expected: list[int]) -> None:
    items = [_item(f"PUR-{i:03d}", "x", ["x"]) for i in range(n)]
    batches = make_batches(items, size)
    assert [len(b) for b in batches] == expected
    assert [i.id for b in batches for i in b] == [i.id for i in items]


def test_make_batches_rejects_bad_size() -> None:
    with pytest.raises(ValueError, match="批大小"):
        make_batches(ITEMS, 6)


def test_item_verdict_requires_level_for_risk() -> None:
    with pytest.raises(ValidationError):
        ItemVerdict(item_id="X-001", verdict="risk", reason="r")
    ok = ItemVerdict(item_id="X-001", verdict="ok", risk_level="high", reason="r")
    assert ok.risk_level is None


async def test_runner_four_verdicts(make_settings: Callable[..., Settings]) -> None:
    rules = [{"match": {}, "response": {"content": _content(list(VERDICTS))}}]
    runner, fake = _runner(make_settings, rules, batch_size=3)
    result = await runner.run(CHECKLIST, _index(), stance="party_a")
    assert result.errors == []
    assert result.calls == len(fake.calls) == 1  # 5 项按 3 分批时末批不足 3 项，合并为一批 5 项
    by_id = {f.checklist_item_id: f for f in result.findings}
    assert [f.checklist_item_id for f in result.findings] == [i.id for i in ITEMS]
    assert {f.verdict for f in result.findings} == {"risk", "ok", "missing", "na"}
    assert all(f.source == "checklist" for f in result.findings)
    assert (by_id["PUR-005"].risk_level, by_id["PUR-005"].clause_ids) == ("high", ["c-2-1"])
    assert by_id["PUR-007"].clause_ids == ["c-3-1", "c-3-2"]  # 不存在的 c-99 被过滤
    assert by_id["PUR-015"].risk_level is None  # ok 结论不带等级
    assert by_id["PUR-012"].title == "质量标准与验收"
    prompt = fake.calls[0].messages[-1]["content"]
    assert "站在甲方的立场" in prompt
    assert "[c-3-1] 甲方逾期付款的" in prompt
    assert "候选条款：未找到相关条款" in prompt  # PUR-012
    assert fake.calls[0].model == "chat-main"
    assert fake.calls[0].response_format is not None
    schema = json.dumps(fake.calls[0].response_format, ensure_ascii=False)
    assert "verdict" in schema


async def test_runner_batches_of_3_to_5(make_settings: Callable[..., Settings]) -> None:
    items = [_item(f"PUR-{i:03d}", f"项{i}", ["付款"]) for i in range(1, 12)]
    answers = {"results": [{"item_id": i.id, "verdict": "ok", "reason": "r"} for i in items]}
    runner, fake = _runner(make_settings, [{"match": {}, "response": {"content": answers}}])
    result = await runner.run(
        ChecklistSpec(contract_type="purchase", version="t", items=items), _index()
    )
    assert len(result.findings) == 11
    sizes = [call.messages[-1]["content"].count("\n### PUR-") for call in fake.calls]
    assert sorted(sizes) == [3, 4, 4]
    assert all(3 <= s <= 5 for s in sizes)


async def test_runner_retries_missed_item_alone(make_settings: Callable[..., Settings]) -> None:
    rules = [
        {"match": {"contains": ["### PUR-005", "### PUR-007"]},
         "response": {"content": _content(["PUR-005", "PUR-007"])}},
        {"match": {"contains": ["### PUR-012"]}, "response": {"content": _content(["PUR-012"])}},
    ]  # fmt: skip
    checklist = ChecklistSpec(contract_type="purchase", version="t", items=ITEMS[:3])
    runner, fake = _runner(make_settings, rules)
    result = await runner.run(checklist, _index())
    assert [f.checklist_item_id for f in result.findings] == ["PUR-005", "PUR-007", "PUR-012"]
    assert len(fake.calls) == 2


async def test_runner_ignores_unknown_item_ids(make_settings: Callable[..., Settings]) -> None:
    content = _content(["PUR-005"])
    content["results"].append({"item_id": "PUR-999", "verdict": "ok", "reason": "x"})
    checklist = ChecklistSpec(contract_type="purchase", version="t", items=ITEMS[:1])
    runner, _ = _runner(make_settings, [{"match": {}, "response": {"content": content}}])
    result = await runner.run(checklist, _index())
    assert [f.checklist_item_id for f in result.findings] == ["PUR-005"]


async def test_runner_invalid_output_records_error(make_settings: Callable[..., Settings]) -> None:
    bad = {"results": [{"item_id": "PUR-005", "verdict": "risk", "reason": "缺等级"}]}
    checklist = ChecklistSpec(contract_type="purchase", version="t", items=ITEMS[:1])
    runner, fake = _runner(make_settings, [{"match": {}, "response": {"content": bad}}])
    result = await runner.run(checklist, _index())
    assert result.findings == []
    assert result.errors == ["PUR-005:20002", "PUR-005:20002", "PUR-005:no_answer"]
    assert len(fake.calls) == 4  # 批量 2 次（含重试）+ 单项补问 2 次


async def test_runner_uses_seed_checklist(make_settings: Callable[..., Settings]) -> None:
    spec = parse_checklist(SEED_PURCHASE)
    answers = {"results": [{"item_id": i.id, "verdict": "ok", "reason": "r"} for i in spec.items]}
    runner, fake = _runner(make_settings, [{"match": {}, "response": {"content": answers}}])
    result = await runner.run(spec, _index())
    assert len(result.findings) == len(spec.items)
    assert len(fake.calls) == 2


def test_batch_schema_roundtrip() -> None:
    out = BatchVerdicts.model_validate(_content(list(VERDICTS)))
    assert len(out.results) == 5
