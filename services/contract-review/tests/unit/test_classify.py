"""CR-10：合同类型识别（FakeLLM）。"""

from collections.abc import Callable
from typing import Any

import pytest
from adp_core.errors import AppError
from adp_llm import Gateway
from adp_llm.fake import FakeLLM
from contract_review.domain.classify import (
    CONFIDENCE_MIN,
    CONTRACT_TYPES,
    HEAD_CHARS,
    classify_contract,
    classify_input,
)
from contract_review.domain.parsing.models import Block, block_id
from contract_review.infra.llm import GatewayLLM, prompt_registry
from contract_review.settings import Settings
from pydantic import ValidationError


def _blocks(title: str, *paras: str) -> list[Block]:
    out = [Block(block_id=block_id(1), type="title", text=title)]
    out += [
        Block(block_id=block_id(i), type="paragraph", text=t) for i, t in enumerate(paras, start=2)
    ]
    return out


def _llm(
    make_settings: Callable[..., Settings], rules: list[dict[str, Any]]
) -> tuple[GatewayLLM, FakeLLM]:
    fake = FakeLLM(rules)
    return GatewayLLM(Gateway(make_settings(), backend=fake)), fake


BLOCKS = _blocks(
    "设备采购合同", "甲方（买方）：示例甲公司", "第一条 标的", "甲方向乙方采购服务器 10 台。"
)


def test_contract_types_match_prd() -> None:
    assert len(CONTRACT_TYPES) == 8
    assert CONTRACT_TYPES[-1] == "other"


async def test_model_classification(make_settings: Callable[..., Settings]) -> None:
    llm, fake = _llm(
        make_settings,
        [
            {
                "match": {"model": "chat-fast", "contains": ["设备采购合同"]},
                "response": {"content": {"contract_type": "purchase", "confidence": 0.93}},
            }
        ],
    )
    result = await classify_contract(llm, prompt_registry(), BLOCKS)
    assert (result.contract_type, result.source) == ("purchase", "model")
    assert result.confidence == pytest.approx(0.93)
    call = fake.calls[-1]
    assert call.model == "chat-fast"
    assert call.response_format is not None  # guided decoding 的 JSON Schema
    prompt = call.messages[-1]["content"]
    assert "合同标题：设备采购合同" in prompt
    assert "甲方向乙方采购服务器" in prompt
    for code in CONTRACT_TYPES:
        assert f"- {code}：" in prompt


async def test_low_confidence_falls_back_to_other(make_settings: Callable[..., Settings]) -> None:
    llm, _ = _llm(
        make_settings,
        [{"match": {}, "response": {"content": {"contract_type": "lease", "confidence": 0.4}}}],
    )
    result = await classify_contract(llm, prompt_registry(), BLOCKS)
    assert result.contract_type == "other"
    assert result.source == "low_confidence"
    assert result.model_type == "lease"
    assert result.confidence < CONFIDENCE_MIN


async def test_threshold_is_inclusive(make_settings: Callable[..., Settings]) -> None:
    llm, _ = _llm(
        make_settings,
        [{"match": {}, "response": {"content": {"contract_type": "nda", "confidence": 0.6}}}],
    )
    assert (await classify_contract(llm, prompt_registry(), BLOCKS)).contract_type == "nda"


async def test_user_type_skips_model(make_settings: Callable[..., Settings]) -> None:
    llm, fake = _llm(make_settings, [])
    result = await classify_contract(llm, prompt_registry(), BLOCKS, user_type="sales")
    assert (result.contract_type, result.source, result.confidence) == ("sales", "user", 1.0)
    assert fake.calls == []


async def test_unknown_user_type_rejected(make_settings: Callable[..., Settings]) -> None:
    llm, _ = _llm(make_settings, [])
    with pytest.raises(ValidationError):
        await classify_contract(llm, prompt_registry(), BLOCKS, user_type="insurance")


async def test_invalid_output_retried_then_20002(make_settings: Callable[..., Settings]) -> None:
    llm, fake = _llm(
        make_settings,
        [{"match": {}, "response": {"content": {"contract_type": "insurance", "confidence": 0.9}}}],
    )
    with pytest.raises(AppError) as exc:
        await classify_contract(llm, prompt_registry(), BLOCKS)
    assert exc.value.code == 20002
    assert len(fake.calls) == 2  # 回喂错误重试 1 次


async def test_invalid_output_recovers_on_retry(make_settings: Callable[..., Settings]) -> None:
    llm, fake = _llm(
        make_settings,
        [
            {
                "match": {"contains": ["输出不符合"]},
                "response": {"content": {"contract_type": "lease", "confidence": 0.8}},
            },
            {"match": {}, "response": {"content": "这是一份租赁合同"}},
        ],
    )
    result = await classify_contract(llm, prompt_registry(), BLOCKS)
    assert result.contract_type == "lease"
    assert len(fake.calls) == 2


def test_classify_input_limits_length() -> None:
    blocks = _blocks("长合同", "甲" * 2000, "乙" * 2000, "丙" * 10)
    title, head = classify_input(blocks)
    assert title == "长合同"
    assert len(head.replace("\n", "")) == HEAD_CHARS
    assert "丙" not in head


def test_classify_input_without_title() -> None:
    blocks = [Block(block_id=block_id(1), type="paragraph", text="第一条 标的")]
    assert classify_input(blocks) == ("", "第一条 标的")


def test_prompt_versions_from_settings(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(prompt_versions={"classify": "v1"})
    assert settings.prompt_version("classify") == "v1"
    assert settings.prompt_version("checklist_item") == "v1"
    assert prompt_registry().versions("classify") == ["v1"]
