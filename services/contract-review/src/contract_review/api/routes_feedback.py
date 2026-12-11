"""意见反馈。"""

from typing import Annotated
from uuid import UUID

from adp_core.errors import NOT_IMPLEMENTED, AppError
from adp_core.fastapi import Envelope
from fastapi import APIRouter, Path

from contract_review.api.roles import StaffDep
from contract_review.api.schemas import FeedbackRequest

router = APIRouter(prefix="/api/v1/findings", tags=["findings"])


@router.post(
    "/{finding_id}/feedback", response_model=Envelope[dict[str, object]], summary="对意见反馈"
)
async def post_feedback(
    principal: StaffDep, finding_id: Annotated[UUID, Path()], body: FeedbackRequest
) -> Envelope[dict[str, object]]:
    """反馈（CR-21 实现）。"""
    raise AppError(NOT_IMPLEMENTED)
