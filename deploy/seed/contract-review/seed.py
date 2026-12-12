"""``make seed S=contract-review``：导入审查清单到默认租户并激活（幂等）。"""

from __future__ import annotations

from pathlib import Path

from contract_review.seed import seed_checklists
from contract_review.settings import Settings

CHECKLISTS = Path(__file__).resolve().parent / "checklists"


async def main() -> int:
    """入口（scripts/seed.py 调用）。"""
    count = await seed_checklists(Settings(), CHECKLISTS)
    print(f"已导入 {count} 份审查清单")
    return 0
