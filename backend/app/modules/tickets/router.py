"""Tickets API router with visibility enforcement (#03), pagination (#10), and AI handoff (#11)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user, require_admin
from app.models import Ticket, User
from app.modules.tickets import service

router = APIRouter(prefix="/api", tags=["tickets"])


class CreateTicketRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=4000)
    content: str | None = Field(default=None, max_length=4000)
    module_id: str | None = None
    client_request_id: str | None = None
    attachment_ids: list[str] = Field(default_factory=list)
    ask_ai: bool = True


class VersionRequest(BaseModel):
    expected_version: int | None = None


class HandoffRequest(BaseModel):
    note: str = ""
    attachment_ids: list[str] = Field(default_factory=list)
    expected_version: int | None = None


class PostMessageRequest(BaseModel):
    content: str = ""
    is_human_answer: bool = False
    attachment_ids: list[str] = Field(default_factory=list)
    expected_version: int | None = None


class ReopenRequest(BaseModel):
    note: str = ""
    attachment_ids: list[str] = Field(default_factory=list)
    expected_version: int | None = None


class AssignRequest(BaseModel):
    module_id: str | None = None
    handler_id: str | None = None
    note: str = ""
    expected_version: int | None = None


class BatchAssignItem(BaseModel):
    ticket_id: str
    expected_version: int | None = None


class BatchAssignRequest(BaseModel):
    ticket_ids: list[str] = Field(default_factory=list)
    items: list[BatchAssignItem] = Field(default_factory=list)
    module_id: str | None = None
    handler_id: str | None = None
    note: str = ""


class HelperRequest(BaseModel):
    user_id: str


class CreateTransferRequest(BaseModel):
    to_user_id: str
    note: str = ""
    expected_version: int | None = None


@router.get("/tickets")
async def list_tickets(
    ticket_status: str | None = Query(default=None, alias="status"),
    module_id: str | None = Query(default=None),
    routing_source: str | None = Query(default=None),
    triage_only: bool = Query(default=False),
    include_details: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    viewer: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    stmt = select(Ticket).order_by(Ticket.created_at.desc(), Ticket.id.desc())
    if ticket_status:
        stmt = stmt.where(Ticket.status == ticket_status)
    if module_id:
        stmt = stmt.where(Ticket.module_id == module_id)
    if routing_source:
        stmt = stmt.where(Ticket.routing_source == routing_source)
    if triage_only:
        stmt = stmt.where(
            Ticket.module_id.is_(None),
            Ticket.status == "pending_accept",
        )
    rows = (await db.execute(stmt)).scalars().all()
    visible = await service.serialize_tickets_batch(
        db,
        rows,
        viewer=viewer,
        include_details=include_details,
        enforce_visibility=True,
    )
    total = len(visible)
    return {
        "items": visible[offset : offset + limit],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/tickets", status_code=status.HTTP_201_CREATED)
async def create_ticket(
    payload: CreateTicketRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    data, created = await service.create_ticket(
        db,
        author=user,
        title=payload.title,
        content=payload.content,
        module_id=payload.module_id,
        client_request_id=idempotency_key or payload.client_request_id,
        attachment_ids=payload.attachment_ids,
        ask_ai=payload.ask_ai,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return data


@router.get("/tickets/{ticket_id}")
async def get_ticket(
    ticket_id: str,
    viewer: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    ticket = await db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    if not await service.can_view_ticket(db, viewer, ticket):
        raise HTTPException(status_code=403, detail="无权查看该原始会话")
    return await service.serialize_ticket(db, ticket, viewer=viewer, include_details=True)


@router.post("/tickets/{ticket_id}/handoff")
async def handoff_ticket(
    ticket_id: str,
    payload: HandoffRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.handoff_ai_ticket(
        db,
        ticket_id,
        actor=user,
        note=payload.note if payload else "",
        attachment_ids=payload.attachment_ids if payload else [],
        expected_version=payload.expected_version if payload else None,
    )


@router.post("/tickets/{ticket_id}/accept")
async def accept_ticket(
    ticket_id: str,
    payload: VersionRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.accept_ticket(
        db,
        ticket_id,
        actor=user,
        expected_version=payload.expected_version if payload else None,
    )


@router.post("/tickets/{ticket_id}/messages")
async def post_message(
    ticket_id: str,
    payload: PostMessageRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.post_message(
        db,
        ticket_id,
        actor=user,
        content=payload.content,
        is_human_answer=payload.is_human_answer,
        attachment_ids=payload.attachment_ids,
        expected_version=payload.expected_version,
    )


@router.post("/tickets/{ticket_id}/resolve")
async def resolve_ticket(
    ticket_id: str,
    payload: VersionRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.resolve_ticket(
        db,
        ticket_id,
        actor=user,
        expected_version=payload.expected_version if payload else None,
    )


@router.post("/tickets/{ticket_id}/reopen")
async def reopen_ticket(
    ticket_id: str,
    payload: ReopenRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.reopen_ticket(
        db,
        ticket_id,
        actor=user,
        note=payload.note if payload else "",
        attachment_ids=payload.attachment_ids if payload else [],
        expected_version=payload.expected_version if payload else None,
    )


@router.post("/tickets/{ticket_id}/assign")
async def assign_ticket(
    ticket_id: str,
    payload: AssignRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.assign_ticket(
        db,
        ticket_id,
        actor=user,
        module_id=payload.module_id,
        target_user_ref=payload.handler_id,
        note=payload.note,
        expected_version=payload.expected_version,
    )


@router.post("/admin/tickets/batch-assign")
async def admin_batch_assign(
    payload: BatchAssignRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not payload.ticket_ids and not payload.items:
        raise HTTPException(status_code=400, detail="请提供 ticket_ids 或 items")
    return await service.batch_assign_tickets(
        db,
        admin=admin,
        ticket_ids=payload.ticket_ids,
        items=[it.model_dump() for it in payload.items] if payload.items else None,
        module_id=payload.module_id,
        target_user_ref=payload.handler_id,
        note=payload.note,
    )


@router.post("/tickets/{ticket_id}/handoff-backup")
async def handoff_backup(
    ticket_id: str,
    payload: VersionRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.handoff_to_backup(
        db,
        ticket_id,
        actor=user,
        expected_version=payload.expected_version if payload else None,
    )


@router.post("/tickets/{ticket_id}/helpers")
async def add_helper(
    ticket_id: str,
    payload: HelperRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.add_helper(
        db,
        ticket_id,
        actor=user,
        helper_ref=payload.user_id,
    )


@router.post("/tickets/{ticket_id}/transfers")
async def create_transfer(
    ticket_id: str,
    payload: CreateTransferRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.create_transfer(
        db,
        ticket_id,
        actor=user,
        target_user_ref=payload.to_user_id,
        note=payload.note,
        expected_version=payload.expected_version,
    )


@router.post("/tickets/{ticket_id}/transfers/{transfer_id}/accept")
async def accept_transfer(
    ticket_id: str,
    transfer_id: str,
    payload: VersionRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.act_on_transfer(
        db,
        ticket_id,
        transfer_id,
        action="accept",
        actor=user,
        expected_version=payload.expected_version if payload else None,
    )


@router.post("/tickets/{ticket_id}/transfers/{transfer_id}/reject")
async def reject_transfer(
    ticket_id: str,
    transfer_id: str,
    payload: VersionRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.act_on_transfer(
        db,
        ticket_id,
        transfer_id,
        action="reject",
        actor=user,
        expected_version=payload.expected_version if payload else None,
    )


@router.post("/tickets/{ticket_id}/transfers/{transfer_id}/cancel")
async def cancel_transfer(
    ticket_id: str,
    transfer_id: str,
    payload: VersionRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.act_on_transfer(
        db,
        ticket_id,
        transfer_id,
        action="cancel",
        actor=user,
        expected_version=payload.expected_version if payload else None,
    )
