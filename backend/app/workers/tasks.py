"""Background worker tasks: escalation tick, outbox processor, and orphan GC."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import is_postgres
from app.core.storage import delete_blob
from app.models import (
    Attachment,
    OutboxEvent,
    ResponsibilityModule,
    SystemSetting,
    Ticket,
    TicketAssignmentLog,
    User,
)
from app.modules.domains.service import get_settings_row
from app.modules.tickets.service import emit_event

ROUND_SCOPED_EVENTS = {
    "ticket_assigned",
    "ticket_escalated",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


async def _pick_escalation_owner(
    db: AsyncSession,
    settings: SystemSetting,
    exclude_ids: set[str],
) -> User | None:
    for uid in (settings.escalation_owner_id, settings.escalation_backup_id):
        if uid in exclude_ids:
            continue
        user = await db.get(User, uid)
        if user and user.is_active:
            return user
    return None


async def run_escalation_tick(
    db: AsyncSession,
    *,
    now: datetime | None = None,
) -> dict:
    """Scan overdue ``pending_accept`` tickets and apply review #2 escalation matrix."""
    ref_now = now or utcnow()
    settings = await get_settings_row(db)
    stmt = select(Ticket).where(
        Ticket.status == "pending_accept",
        Ticket.due_at.is_not(None),
        Ticket.due_at <= ref_now,
    )
    if is_postgres(db):
        stmt = stmt.with_for_update(skip_locked=True)
    overdue_tickets = (await db.execute(stmt)).scalars().all()

    escalated: list[dict] = []
    reminded: list[str] = []

    for ticket in overdue_tickets:
        prev_handler = ticket.handler_id

        # Case 1: admin_triage (AI degraded fallback) -> highlight reminder, do not loop
        if ticket.receiver_role == "admin_triage":
            ticket.due_at = None
            ticket.next_action = "manual_reassign_only"
            ticket.last_activity_at = ref_now
            ticket.version += 1
            await emit_event(
                db,
                ticket=ticket,
                event_type="admin_triage_overdue",
                recipient_id=ticket.handler_id,
                title=f"[超时提醒] {ticket.id} 仍待管理员手工分派",
                body=ticket.title,
            )
            db.add(
                TicketAssignmentLog(
                    ticket_id=ticket.id,
                    round_no=ticket.round_no,
                    action="overdue_reminded",
                    to_user_id=ticket.handler_id,
                    receiver_role="admin_triage",
                    detail="AI 降级手工分派工单已超时，保持待管理员分派并突出提醒",
                    created_at=ref_now,
                )
            )
            reminded.append(ticket.id)
            continue

        # Case 2: escalation_final -> keep owner, emit single reminder, stop looping
        if ticket.receiver_role == "escalation_final":
            ticket.due_at = None
            ticket.next_action = "manual_reassign_only"
            ticket.last_activity_at = ref_now
            ticket.version += 1
            await emit_event(
                db,
                ticket=ticket,
                event_type="escalation_overdue_final",
                recipient_id=ticket.handler_id,
                title=f"[最终超时提醒] {ticket.id} 等待手工协调改派",
                body=ticket.title,
            )
            db.add(
                TicketAssignmentLog(
                    ticket_id=ticket.id,
                    round_no=ticket.round_no,
                    action="overdue_reminded",
                    to_user_id=ticket.handler_id,
                    receiver_role="escalation_final",
                    detail="已到达最终负责人，保持当前责任归属并突出提醒，不重复升级",
                    created_at=ref_now,
                )
            )
            reminded.append(ticket.id)
            continue

        # Case 3: primary -> backup -> escalation_owner
        target: User | None = None
        new_role = "escalation_final"
        new_next_action = "manual_reassign_only"
        reason = ""

        if ticket.receiver_role == "primary" and ticket.module_id:
            mod = await db.get(ResponsibilityModule, ticket.module_id)
            if mod and mod.backup_id not in {ticket.handler_id, ticket.author_id}:
                backup_u = await db.get(User, mod.backup_id)
                if backup_u and backup_u.is_active:
                    target = backup_u
                    new_role = "backup"
                    new_next_action = "escalate_owner"
                    reason = f"第一责任人超时未接单，自动升级至模块备份 {backup_u.name}"

        # If backup unavailable OR already in backup/duty stage -> escalate to owner (or substitute)
        if target is None:
            owner_u = await _pick_escalation_owner(
                db, settings, exclude_ids={ticket.handler_id, ticket.author_id}
            )
            if owner_u is not None:
                target = owner_u
                new_role = "escalation_final"
                new_next_action = "manual_reassign_only"
                reason = f"{ticket.receiver_role} 阶段超时未接单，自动升级至最终负责人 {owner_u.name}"

        if target is None:
            # No distinct candidate left; keep current owner and highlight remind
            ticket.due_at = None
            ticket.next_action = "manual_reassign_only"
            ticket.receiver_role = "escalation_final"
            ticket.version += 1
            await emit_event(
                db,
                ticket=ticket,
                event_type="escalation_overdue_final",
                recipient_id=ticket.handler_id,
                title=f"[超时提醒] {ticket.id} 无可替代升级人，请协调处理",
                body=ticket.title,
            )
            reminded.append(ticket.id)
            continue

        ticket.handler_id = target.id
        ticket.receiver_role = new_role
        ticket.next_action = new_next_action
        ticket.round_no += 1
        ticket.version += 1
        ticket.assigned_at = ref_now
        ticket.due_at = ref_now + timedelta(minutes=settings.escalate_minutes)
        ticket.last_activity_at = ref_now

        db.add(
            TicketAssignmentLog(
                ticket_id=ticket.id,
                round_no=ticket.round_no,
                action="escalated",
                from_user_id=prev_handler,
                to_user_id=target.id,
                receiver_role=new_role,
                detail=reason,
                created_at=ref_now,
            )
        )
        await emit_event(
            db,
            ticket=ticket,
            event_type="ticket_escalated",
            recipient_id=target.id,
            title=f"[升级分派] {ticket.id} 已转给你处理",
            body=reason,
        )
        # Review #07: also notify duty officer when different from escalation recipient
        if ticket.duty_user_id and ticket.duty_user_id != target.id:
            await emit_event(
                db,
                ticket=ticket,
                event_type="ticket_escalated_duty_notice",
                recipient_id=ticket.duty_user_id,
                title=f"[升级提醒] {ticket.id} 已升级给 {target.name}",
                body=reason,
            )
        escalated.append(
            {
                "ticket_id": ticket.id,
                "from_user_id": prev_handler,
                "to_user_id": target.id,
                "receiver_role": new_role,
                "round_no": ticket.round_no,
            }
        )

    await db.commit()
    return {"escalated": escalated, "reminded": reminded}


async def process_outbox_batch(
    db: AsyncSession,
    *,
    sender: Callable[[OutboxEvent], Awaitable[None]] | None = None,
    limit: int = 100,
) -> dict:
    """Deliver pending outbox events, skipping stale round reminders (review #3)."""
    stmt = (
        select(OutboxEvent)
        .where(OutboxEvent.status == "pending")
        .order_by(OutboxEvent.created_at, OutboxEvent.id)
        .limit(limit)
    )
    if is_postgres(db):
        stmt = stmt.with_for_update(skip_locked=True)
    events = (await db.execute(stmt)).scalars().all()

    sent_ids: list[str] = []
    skipped_ids: list[str] = []
    failed_ids: list[str] = []
    now = utcnow()

    for ev in events:
        ticket = await db.get(Ticket, ev.ticket_id)
        if ticket is None:
            ev.status = "skipped"
            ev.last_error = "工单已不存在"
            skipped_ids.append(ev.id)
            continue

        # Validate stale round before sending external reminder
        if ev.event_type in ROUND_SCOPED_EVENTS and (
            ticket.round_no != ev.round_no or ticket.status != "pending_accept"
        ):
            ev.status = "skipped"
            ev.last_error = f"轮次已过期（事件 r{ev.round_no}，当前 r{ticket.round_no}/{ticket.status}）"
            skipped_ids.append(ev.id)
            continue

        # Review #07: without a configured external sender, NEVER mark events as 'sent'
        if sender is None:
            continue

        ev.attempts += 1
        try:
            await sender(ev)
            ev.status = "sent"
            ev.sent_at = now
            sent_ids.append(ev.id)
        except Exception as exc:
            ev.last_error = str(exc)[:500]
            if ev.attempts >= 5:
                ev.status = "failed"
            failed_ids.append(ev.id)

    await db.commit()
    return {"sent": sent_ids, "skipped": skipped_ids, "failed": failed_ids}


async def cleanup_orphan_attachments(
    db: AsyncSession,
    *,
    now: datetime | None = None,
) -> dict:
    """Remove expired staging attachments that were never bound to a message."""
    ref_now = now or utcnow()
    rows = (
        await db.execute(
            select(Attachment).where(
                Attachment.message_id.is_(None),
                Attachment.expires_at <= ref_now,
            )
        )
    ).scalars().all()
    removed: list[str] = []
    for att in rows:
        delete_blob(att.storage_key)
        await db.delete(att)
        removed.append(att.id)
    await db.commit()
    return {"removed": removed, "count": len(removed)}
