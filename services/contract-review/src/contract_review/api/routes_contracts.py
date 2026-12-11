"""合同上传、列表、详情。"""

from datetime import UTC, datetime
from typing import Annotated, Any, cast
from uuid import UUID

from adp_core.errors import NOT_IMPLEMENTED, AppError
from adp_core.fastapi import Envelope, ErrorEnvelope, ok
from fastapi import APIRouter, File, Form, Path, Query, Request, UploadFile

from contract_review.api.deps import ContractServiceDep, actor_of
from contract_review.api.roles import StaffDep
from contract_review.api.schemas import ContractOut, ContractPage, ContractType, Stance
from contract_review.domain.models import Contract

router = APIRouter(prefix="/api/v1/contracts", tags=["contracts"])


def contract_out(contract: Contract) -> ContractOut:
    """领域实体 → 响应。"""
    return ContractOut(
        id=str(contract.id),
        title=contract.title,
        file_type=contract.file_type,
        page_count=contract.page_count,
        contract_type=cast(ContractType | None, contract.contract_type),
        stance=contract.stance,
        latest_task_id=str(contract.latest_task_id) if contract.latest_task_id else None,
        created_at=contract.created_at or datetime.now(UTC),
    )


@router.post(
    "",
    response_model=Envelope[ContractOut],
    summary="上传合同",
    responses={400: {"model": ErrorEnvelope}, 413: {"model": ErrorEnvelope}},
)
async def upload_contract(
    principal: StaffDep,
    request: Request,
    service: ContractServiceDep,
    file: Annotated[UploadFile, File(description="docx 或 pdf")],
    title: Annotated[str | None, Form(max_length=200)] = None,
    contract_type: Annotated[ContractType | None, Form()] = None,
    stance: Annotated[Stance, Form()] = "neutral",
) -> dict[str, Any]:
    """上传合同；同租户同文件返回已有合同（同一 contract_id）。"""
    limit = service.max_bytes
    data = await file.read(limit + 1)  # 多读 1 字节即可判断超限，不把超大文件整个读进内存
    contract = await service.upload(
        actor_of(principal, request),
        file.filename or "",
        data,
        title=title,
        contract_type=contract_type,
        stance=stance,
    )
    return ok(contract_out(contract).model_dump(mode="json"))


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
