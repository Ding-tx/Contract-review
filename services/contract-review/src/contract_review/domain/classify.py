"""合同类型识别（技术设计 §3.2 classify 节点，PRD F3）。

- 用户上传时已指定类型：直接采用，不调用模型。
- 否则取标题 + 正文前 3000 字，用 chat-fast 按 classify Prompt
  输出 ``{contract_type, confidence}``。
- 置信度 < 0.6 归为 ``other``（使用通用清单）。
"""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel, Field

from contract_review.domain.models import ContractType
from contract_review.domain.parsing.models import Block
from contract_review.domain.ports import LLMClient, PromptRenderer

MODEL = "chat-fast"
PROMPT = "classify"
HEAD_CHARS = 3000
CONFIDENCE_MIN = 0.6
CONTRACT_TYPES: tuple[str, ...] = get_args(ContractType)
TYPE_LABELS: dict[str, str] = {
    "purchase": "采购合同（我方购买货物或设备）",
    "sales": "销售合同（我方出售货物）",
    "tech_service": "技术服务 / 技术开发 / 软件服务合同",
    "lease": "租赁合同（房屋、场地、设备租赁）",
    "labor_outsourcing": "劳务外包 / 人力外包合同",
    "nda": "保密协议",
    "loan_guarantee": "借款合同、保证合同、担保合同",
    "other": "以上都不是",
}
ClassifySource = Literal["user", "model", "low_confidence"]


class ClassifyOutput(BaseModel):
    """模型输出（guided decoding 的 JSON Schema）。"""

    contract_type: ContractType
    confidence: float = Field(ge=0.0, le=1.0)


class Classification(BaseModel):
    """识别结果。``source=low_confidence`` 表示模型给出的类型置信度不足、已归为 other。"""

    contract_type: ContractType
    confidence: float
    source: ClassifySource
    model_type: ContractType | None = None


def classify_input(blocks: list[Block], limit: int = HEAD_CHARS) -> tuple[str, str]:
    """标题 + 正文前 ``limit`` 字（不含页眉页脚，表格按文本计）。"""
    title = next((b.text for b in blocks if b.type == "title"), "")
    head, used = [], 0
    for b in blocks:
        if used >= limit:
            break
        text = b.text[: limit - used]
        head.append(text)
        used += len(text)
    return title, "\n".join(head)


async def classify_contract(
    llm: LLMClient,
    prompts: PromptRenderer,
    blocks: list[Block],
    *,
    user_type: str | None = None,
    version: str = "v1",
) -> Classification:
    """识别合同类型。"""
    if user_type is not None:
        # 未知类型由 pydantic 抛 ValidationError（API 层已按契约枚举校验过）
        return Classification.model_validate(
            {"contract_type": user_type, "confidence": 1.0, "source": "user"}
        )
    title, head = classify_input(blocks)
    messages = [
        {
            "role": "user",
            "content": prompts.render(PROMPT, version, title=title, head=head, types=TYPE_LABELS),
        }
    ]
    out = await llm.structured(MODEL, messages, ClassifyOutput, name=f"{PROMPT}.{version}")
    if out.confidence < CONFIDENCE_MIN and out.contract_type != "other":
        return Classification(
            contract_type="other",
            confidence=out.confidence,
            source="low_confidence",
            model_type=out.contract_type,
        )
    return Classification(
        contract_type=out.contract_type, confidence=out.confidence, source="model"
    )
