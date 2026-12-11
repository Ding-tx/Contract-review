"""合同上传、列表、详情。"""

from typing import Annotated
from uuid import UUID

from adp_core.errors import NOT_IMPLEMENTED, AppError
from adp_core.fastapi import Envelope
from fastapi import APIRouter, File, Form, Path, Query, UploadFile

from contract_review.api.roles import StaffDep
from contract_review.api.schemas import ContractOut, ContractPage, ContractType, Stance

router = APIRouter(prefix="/api/v1/contracts", tags=["contracts"])


@router.post("", response_model=Envelope[ContractOut], summary="上传合同")
async def upload_contract(
    principal: StaffDep,
    file: Annotated[UploadFile, File(description="docx 或 pdf")],
    title: Annotated[str | None, Form()] = None,
    contract_type: Annotated[ContractType | None, Form()] = None,
    stance: Annotated[Stance, Form()] = "neutral",
) -> Envelope[ContractOut]:
    """上传合同（CR-04 实现）。"""
    raise AppError(NOT_IMPLEMENTED)


@router.get("", response_model=Envelope[ContractPage], summary="合同列表")
async def list_contracts(
    principal: StaffDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
) -> Envelope[ContractPage]:
    """合同列表。"""
    raise AppError(NOT_IMPLEMENTED)


@router.get("/{contract_id}", response_model=Envelope[ContractOut], summary="合同详情")
async def get_contract(
    principal: StaffDep, contract_id: Annotated[UUID, Path()]
) -> Envelope[ContractOut]:
    """合同详情。"""
    raise AppError(NOT_IMPLEMENTED)
