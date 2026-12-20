"""Ticket lifecycle, atomic routing, transfers, escalation, and fallback triage service."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import is_postgres, lock_users_in_order
from app.models import (
    AIGeneration,
    Attachment,
    KnowledgeDoc,
    Notification,
    OutboxEvent,
    PointLedger,
    ResponsibilityModule,
    SystemSetting,
    Ticket,
    TicketAssignmentLog,
    TicketHelper,
    TicketMessage,
    TicketTransfer,
    User,
    new_id,
)
from app.modules.ai import service as ai_service
from app.modules.domains.service import get_settings_row, resolve_user_ref


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def _next_ticket_id(db: AsyncSession) -> str:
    if is_postgres(db):
        val = (await db.execute(text("SELECT nextval('ticket_id_seq')"))).scalar_one()
        return f"Q{int(val)}"
    ids = (await db.execute(select(Ticket.id))).scalars().all()
    nums = [int(m.group(1)) for tid in ids if (m := re.fullmatch(r"Q(\d+)", tid))]
    return f"Q{(max(nums) if nums else 1020) + 1}"


async def _next_doc_id(db: AsyncSession) -> str:
    if is_postgres(db):
        val = (await db.execute(text("SELECT nextval('doc_id_seq')"))).scalar_one()
        return f"D{int(val)}"
    ids = (await db.execute(select(KnowledgeDoc.id))).scalars().all()
    nums = [int(m.group(1)) for did in ids if (m := re.fullmatch(r"D(\d+)", did))]
    return f"D{(max(nums) if nums else 120) + 1}"


async def _get_ticket_for_update(db: AsyncSession, ticket_id: str) -> Ticket | None:
    if is_postgres(db):
        stmt = select(Ticket).where(Ticket.id == ticket_id).with_for_update()
        return (await db.execute(stmt)).scalar_one_or_none()
    return await db.get(Ticket, ticket_id)


async def emit_event(
    db: AsyncSession,
    *,
    ticket: Ticket,
    event_type: str,
    recipient_id: str,
    title: str,
    body: str,
    payload: dict | None = None,
) -> None:
    """Write both an in-app Notification and a transactional OutboxEvent atomically.

    Deduped on ``(ticket_id, round_no, event_type, recipient_id)`` (review #3).
    """
    existing_ntf = (
        await db.execute(
            select(Notification.id).where(
                Notification.ticket_id == ticket.id,
                Notification.round_no == ticket.round_no,
                Notification.event_type == event_type,
                Notification.recipient_id == recipient_id,
            )
        )
    ).first()
    if existing_ntf is None:
        db.add(
            Notification(
                ticket_id=ticket.id,
                round_no=ticket.round_no,
                event_type=event_type,
                recipient_id=recipient_id,
                title=title,
                body=body,
            )
        )

    existing_obx = (
        await db.execute(
            select(OutboxEvent.id).where(
                OutboxEvent.ticket_id == ticket.id,
                OutboxEvent.round_no == ticket.round_no,
                OutboxEvent.event_type == event_type,
                OutboxEvent.recipient_id == recipient_id,
            )
        )
    ).first()
    if existing_obx is None:
        db.add(
            OutboxEvent(
                ticket_id=ticket.id,
                round_no=ticket.round_no,
                event_type=event_type,
                recipient_id=recipient_id,
                payload_json=json.dumps(
                    {
                        "ticket_id": ticket.id,
                        "round_no": ticket.round_no,
                        "event_type": event_type,
                        "title": title,
                        "body": body,
                        **(payload or {}),
                    },
                    ensure_ascii=False,
                ),
                status="pending",
            )
        )


def _check_expected_version(ticket: Ticket, expected_version: int | None) -> None:
    if expected_version is not None and ticket.version != expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"工单版本已变更（期望 v{expected_version}，当前 v{ticket.version}），请刷新后重试",
        )


async def _active_load(db: AsyncSession, user_id: str) -> int:
    stmt = select(func.count(Ticket.id)).where(
        Ticket.handler_id == user_id,
        Ticket.status.in_(("pending_accept", "in_progress")),
    )
    return int((await db.execute(stmt)).scalar_one() or 0)


async def _pick_fallback_user(
    db: AsyncSession,
    settings: SystemSetting,
    *,
    exclude_ids: set[str],
) -> User:
    ordered_candidates = [
        settings.duty_user_id,
        settings.escalation_owner_id,
        settings.escalation_backup_id,
    ]
    users = await lock_users_in_order(db, ordered_candidates)
    user_map = {u.id: u for u in users}
    for uid in ordered_candidates:
        u = user_map.get(uid)
        if u and u.is_active and u.id not in exclude_ids:
            return u
    # Absolute safety net: pick any active admin/staff not excluded
    fallback = (
        await db.execute(
            select(User)
            .where(User.is_active.is_(True), User.is_user_only.is_(False))
            .order_by(User.is_admin.desc(), User.id)
        )
    ).scalars().all()
    for u in fallback:
        if u.id not in exclude_ids:
            return u
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="没有可用的接单处理人",
    )


async def _pick_module_handler(
    db: AsyncSession,
    mod: ResponsibilityModule,
    settings: SystemSetting,
    *,
    author_id: str,
) -> tuple[User, str, str, str]:
    """Select handler for a module under ordered user-row lock.

    Returns ``(handler_user, receiver_role, next_action, reason_detail)``.
    """
    candidates = [
        mod.owner_id,
        mod.backup_id,
        settings.duty_user_id,
        settings.escalation_owner_id,
        settings.escalation_backup_id,
    ]
    locked = await lock_users_in_order(db, candidates)
    umap = {u.id: u for u in locked}

    primary = umap.get(mod.owner_id)
    backup = umap.get(mod.backup_id)

    primary_ok = primary is not None and primary.is_active and primary.id != author_id
    backup_ok = backup is not None and backup.is_active and backup.id != author_id

    if primary_ok and primary is not None:
        p_load = await _active_load(db, primary.id)
        if p_load < settings.overload_threshold:
            return primary, "primary", "escalate_backup", f"按责任田派给主责 {primary.name}（在手 {p_load} 单）"
        if backup_ok and backup is not None:
            b_load = await _active_load(db, backup.id)
            return (
                backup,
                "backup",
                "escalate_owner",
                f"主责 {primary.name} 在手 {p_load} 单达阈值 {settings.overload_threshold}，直派备份 {backup.name}（在手 {b_load} 单）",
            )
        return primary, "primary", "escalate_owner", f"主责 {primary.name} 负载较高但备份不可用，仍派给主责"

    if backup_ok and backup is not None:
        return backup, "backup", "escalate_owner", f"主责不可用或为提问者，直派备份 {backup.name}"

    fb = await _pick_fallback_user(db, settings, exclude_ids={author_id})
    role = "escalation_final" if fb.id in {settings.escalation_owner_id, settings.escalation_backup_id} else "duty"
    nxt = "manual_reassign_only" if role == "escalation_final" else "escalate_owner"
    return fb, role, nxt, f"模块主备均不可用，兜底派给 {fb.name}"


async def _bind_attachments(
    db: AsyncSession,
    *,
    attachment_ids: list[str],
    uploader_id: str,
    ticket_id: str,
    message_id: str,
    now: datetime,
) -> list[Attachment]:
    cfg = get_settings()
    if len(attachment_ids) > cfg.max_attachments_per_message:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"每条消息最多附带 {cfg.max_attachments_per_message} 张截图",
        )
    bound: list[Attachment] = []
    seen: set[str] = set()
    for att_id in attachment_ids:
        if att_id in seen:
            continue
        seen.add(att_id)
        att = await db.get(Attachment, att_id)
        if att is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"附件不存在：{att_id}",
            )
        if att.uploader_id != uploader_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="不能绑定他人上传的暂存截图",
            )
        if att.message_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="截图已绑定到其他消息，请重新上传",
            )
        exp = _as_utc(att.expires_at)
        if exp is not None and exp < now:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="暂存截图已过期，请重新上传",
            )
        att.ticket_id = ticket_id
        att.message_id = message_id
        bound.append(att)
    return bound


async def _cancel_pending_transfers(
    db: AsyncSession,
    ticket_id: str,
    now: datetime,
) -> int:
    rows = (
        await db.execute(
            select(TicketTransfer).where(
                TicketTransfer.ticket_id == ticket_id,
                TicketTransfer.status == "pending",
            )
        )
    ).scalars().all()
    for trf in rows:
        trf.status = "cancelled"
        trf.resolved_at = now
    return len(rows)


async def _compute_next_station_label(
    db: AsyncSession,
    ticket: Ticket,
    settings: SystemSetting,
    users: dict[str, User],
) -> str | None:
    if ticket.status != "pending_accept":
        return None
    if ticket.receiver_role == "primary" and ticket.module_id:
        mod = await db.get(ResponsibilityModule, ticket.module_id)
        if mod and mod.backup_id != ticket.author_id:
            bu = users.get(mod.backup_id)
            if bu and bu.is_active:
                return f"备份：{bu.name}"
    if ticket.receiver_role in {"primary", "backup", "duty"}:
        owner = users.get(settings.escalation_owner_id)
        if owner and owner.id != ticket.handler_id:
            return f"团队负责人：{owner.name}"
    if ticket.receiver_role == "admin_triage":
        return "待管理员手工分派（不自动轮转）"
    return "最终负责人（仅突出提醒与手工协调）"


async def serialize_ticket(
    db: AsyncSession,
    ticket: Ticket,
    *,
    viewer: User | None = None,
    include_details: bool = True,
) -> dict:
    settings = await get_settings_row(db)
    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    mod = await db.get(ResponsibilityModule, ticket.module_id) if ticket.module_id else None
    now = utcnow()
    due_at = _as_utc(ticket.due_at)
    is_overdue_waiting = bool(
        ticket.status == "pending_accept" and due_at is not None and due_at <= now
    )

    helper_rows = (
        await db.execute(
            select(TicketHelper).where(TicketHelper.ticket_id == ticket.id)
        )
    ).scalars().all()
    helper_ids = [h.user_id for h in helper_rows]

    pending_transfer = (
        await db.execute(
            select(TicketTransfer).where(
                TicketTransfer.ticket_id == ticket.id,
                TicketTransfer.status == "pending",
            )
        )
    ).scalar_one_or_none()

    next_station = await _compute_next_station_label(db, ticket, settings, users)

    data: dict = {
        "id": ticket.id,
        "client_request_id": ticket.client_request_id,
        "module_id": ticket.module_id,
        "module_title": mod.title if mod else None,
        "title": ticket.title,
        "author_id": ticket.author_id,
        "author_name": users[ticket.author_id].name if ticket.author_id in users else ticket.author_id,
        "handler_id": ticket.handler_id,
        "handler_name": users[ticket.handler_id].name if ticket.handler_id in users else ticket.handler_id,
        "duty_user_id": ticket.duty_user_id,
        "duty_user_name": users[ticket.duty_user_id].name if ticket.duty_user_id in users else ticket.duty_user_id,
        "status": ticket.status,
        "receiver_role": ticket.receiver_role,
        "routing_source": ticket.routing_source,
        "next_action": ticket.next_action,
        "next_station": next_station,
        "ai_status": ticket.ai_status,
        "round_no": ticket.round_no,
        "version": ticket.version,
        "assigned_at": _as_utc(ticket.assigned_at).isoformat() if ticket.assigned_at else None,
        "due_at": due_at.isoformat() if due_at else None,
        "is_overdue_waiting": is_overdue_waiting,
        "resolved_at": _as_utc(ticket.resolved_at).isoformat() if ticket.resolved_at else None,
        "created_at": _as_utc(ticket.created_at).isoformat() if ticket.created_at else None,
        "helpers": [
            {"id": uid, "name": users[uid].name if uid in users else uid}
            for uid in helper_ids
        ],
        "pending_transfer": (
            {
                "id": pending_transfer.id,
                "from_user_id": pending_transfer.from_user_id,
                "from_user_name": users[pending_transfer.from_user_id].name
                if pending_transfer.from_user_id in users
                else pending_transfer.from_user_id,
                "to_user_id": pending_transfer.to_user_id,
                "to_user_name": users[pending_transfer.to_user_id].name
                if pending_transfer.to_user_id in users
                else pending_transfer.to_user_id,
                "note": pending_transfer.note,
                "status": pending_transfer.status,
            }
            if pending_transfer
            else None
        ),
    }

    if include_details:
        msgs = (
            await db.execute(
                select(TicketMessage)
                .where(TicketMessage.ticket_id == ticket.id)
                .order_by(TicketMessage.created_at, TicketMessage.id)
            )
        ).scalars().all()
        atts = (
            await db.execute(
                select(Attachment).where(Attachment.ticket_id == ticket.id)
            )
        ).scalars().all()
        atts_by_msg: dict[str, list[dict]] = {}
        # Check attachment visibility per Policy ①
        can_see_atts = False
        if viewer is None:
            can_see_atts = True
        elif viewer.is_admin or viewer.id in {ticket.author_id, ticket.handler_id, ticket.duty_user_id}:
            can_see_atts = True
        elif viewer.id in helper_ids:
            can_see_atts = True
        elif mod and viewer.id in {mod.owner_id, mod.backup_id}:
            can_see_atts = True
        elif pending_transfer and viewer.id == pending_transfer.to_user_id:
            can_see_atts = True

        if can_see_atts:
            for a in atts:
                if a.message_id:
                    atts_by_msg.setdefault(a.message_id, []).append(
                        {
                            "id": a.id,
                            "filename": a.filename,
                            "content_type": a.content_type,
                            "size_bytes": a.size_bytes,
                            "url": f"/api/attachments/{a.id}",
                        }
                    )

        data["messages"] = [
            {
                "id": m.id,
                "author_id": m.author_id,
                "author_name": (
                    "AI 助手"
                    if m.is_ai
                    else (users[m.author_id].name if m.author_id in users else m.author_id)
                ),
                "content": m.content,
                "is_human_answer": m.is_human_answer,
                "is_ai": m.is_ai,
                "attachments": atts_by_msg.get(m.id, []),
                "created_at": _as_utc(m.created_at).isoformat() if m.created_at else None,
            }
            for m in msgs
        ]

        logs = (
            await db.execute(
                select(TicketAssignmentLog)
                .where(TicketAssignmentLog.ticket_id == ticket.id)
                .order_by(TicketAssignmentLog.created_at, TicketAssignmentLog.id)
            )
        ).scalars().all()
        data["logs"] = [
            {
                "id": lg.id,
                "round_no": lg.round_no,
                "action": lg.action,
                "actor_name": users[lg.actor_id].name if lg.actor_id in users else None,
                "from_name": users[lg.from_user_id].name if lg.from_user_id in users else None,
                "to_name": users[lg.to_user_id].name if lg.to_user_id in users else None,
                "receiver_role": lg.receiver_role,
                "detail": lg.detail,
                "created_at": _as_utc(lg.created_at).isoformat() if lg.created_at else None,
            }
            for lg in logs
        ]

        draft = (
            await db.execute(
                select(KnowledgeDoc).where(KnowledgeDoc.source_ticket_id == ticket.id)
            )
        ).scalar_one_or_none()
        data["qa_draft_id"] = draft.id if draft else None

        ai_gens = (
            await db.execute(
                select(AIGeneration)
                .where(AIGeneration.ticket_id == ticket.id)
                .order_by(AIGeneration.created_at.desc())
            )
        ).scalars().all()
        data["ai_generations"] = [
            {
                "id": g.id,
                "status": g.status,
                "predicted_module_id": g.predicted_module_id,
                "confidence": g.confidence,
                "citations": json.loads(g.citations_json or "[]"),
                "error_message": g.error_message,
            }
            for g in ai_gens
        ]
    return data


async def create_ticket(
    db: AsyncSession,
    *,
    author: User,
    title: str,
    content: str | None = None,
    module_id: str | None = None,
    client_request_id: str | None = None,
    attachment_ids: list[str] | None = None,
    ask_ai: bool = True,
) -> tuple[dict, bool]:
    """Create a ticket idempotently with AI routing, load splitting, and outage fallback.

    Returns ``(serialized_ticket, created_flag)``.
    """
    author_id = author.id
    req_id = (client_request_id or new_id("req_")).strip()
    existing = (
        await db.execute(
            select(Ticket).where(
                Ticket.author_id == author_id,
                Ticket.client_request_id == req_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return await serialize_ticket(db, existing, viewer=author), False

    cleaned_title = title.strip()
    if not cleaned_title:
        raise HTTPException(status_code=400, detail="问题标题不能为空")
    body_text = (content or cleaned_title).strip()

    settings = await get_settings_row(db)
    now = utcnow()
    due_at = now + timedelta(minutes=settings.escalate_minutes)

    resolved_module_id: str | None = None
    routing_source = "ai_classified"
    ai_status = "none"
    ai_result: ai_service.AIClassifyResult | None = None
    ai_error: str | None = None

    if module_id:
        mod = await db.get(ResponsibilityModule, module_id)
        if mod is None:
            raise HTTPException(status_code=404, detail=f"责任田模块不存在：{module_id}")
        resolved_module_id = mod.id
        routing_source = "user_selected"
        ai_status = "skipped"
    elif ask_ai:
        if settings.ai_degrade_mode == "force_manual":
            routing_source = "fallback_manual"
            ai_status = "degraded"
            ai_error = "管理员已开启强制手工分派模式"
        elif ai_service.circuit_breaker.is_open():
            routing_source = "fallback_manual"
            ai_status = "degraded"
            ai_error = "AI 模型熔断中（60s 自动恢复窗口），0 秒降级为待管理员手工分派"
        else:
            try:
                ai_result = await ai_service.classify_and_answer(db, f"{cleaned_title}\n{body_text}")
                ai_status = "completed"
                if ai_result.module_id:
                    resolved_module_id = ai_result.module_id
                    routing_source = "ai_classified"
                else:
                    routing_source = "unknown_duty"
            except ai_service.AIModelUnavailableError as exc:
                routing_source = "fallback_manual"
                ai_status = "degraded"
                ai_error = f"AI 模型调用失败：{exc}"
    else:
        routing_source = "unknown_duty"
        ai_status = "skipped"

    # Decide handler based on routing result
    if routing_source == "fallback_manual":
        handler = await _pick_fallback_user(db, settings, exclude_ids={author.id})
        # Prefer escalation_owner (admin) for admin triage
        esc_owner = await db.get(User, settings.escalation_owner_id)
        if esc_owner and esc_owner.is_active and esc_owner.id != author.id:
            handler = esc_owner
        receiver_role = "admin_triage"
        next_action = "manual_reassign_only"
        route_detail = f"AI 降级：{ai_error or '模型不可用'}，已 0 秒进入待管理员手工分派队列"
    elif resolved_module_id is not None:
        mod = await db.get(ResponsibilityModule, resolved_module_id)
        assert mod is not None
        handler, receiver_role, next_action, route_detail = await _pick_module_handler(
            db, mod, settings, author_id=author.id
        )
    else:
        duty = await db.get(User, settings.duty_user_id)
        if duty and duty.is_active and duty.id != author.id:
            handler = duty
            receiver_role = "duty"
            next_action = "escalate_owner"
            route_detail = f"模块未知，派给当前值班人 {duty.name}"
        else:
            handler = await _pick_fallback_user(db, settings, exclude_ids={author.id})
            receiver_role = "escalation_final"
            next_action = "manual_reassign_only"
            route_detail = f"模块未知且值班人不可用，派给 {handler.name}"

    ticket_id = await _next_ticket_id(db)
    ticket = Ticket(
        id=ticket_id,
        client_request_id=req_id,
        module_id=resolved_module_id,
        title=cleaned_title,
        author_id=author.id,
        handler_id=handler.id,
        duty_user_id=settings.duty_user_id,
        status="pending_accept",
        receiver_role=receiver_role,
        routing_source=routing_source,
        next_action=next_action,
        ai_status=ai_status,
        round_no=1,
        version=1,
        assigned_at=now,
        due_at=due_at,
        last_activity_at=now,
        created_at=now,
    )
    db.add(ticket)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        existing = (
            await db.execute(
                select(Ticket).where(
                    Ticket.author_id == author_id,
                    Ticket.client_request_id == req_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            viewer_fresh = await db.get(User, author_id)
            return await serialize_ticket(db, existing, viewer=viewer_fresh), False
        raise

    first_msg = TicketMessage(
        ticket_id=ticket.id,
        author_id=author.id,
        content=body_text,
        is_human_answer=False,
        is_ai=False,
        created_at=now,
    )
    db.add(first_msg)
    await db.flush()

    if attachment_ids:
        await _bind_attachments(
            db,
            attachment_ids=attachment_ids,
            uploader_id=author.id,
            ticket_id=ticket.id,
            message_id=first_msg.id,
            now=now,
        )

    if ai_result is not None or ai_error is not None:
        ai_gen = AIGeneration(
            ticket_id=ticket.id,
            status="completed" if ai_result is not None else "failed",
            predicted_module_id=ai_result.module_id if ai_result else None,
            confidence=ai_result.confidence if ai_result else "none",
            answer_text=ai_result.answer_text if ai_result else None,
            citations_json=json.dumps(ai_result.citations if ai_result else [], ensure_ascii=False),
            error_message=ai_error,
            completed_at=now,
        )
        db.add(ai_gen)
        await db.flush()
        if ai_result and ai_result.answer_text:
            db.add(
                TicketMessage(
                    ticket_id=ticket.id,
                    author_id=None,
                    content=ai_result.answer_text,
                    is_human_answer=False,
                    is_ai=True,
                    ai_generation_id=ai_gen.id,
                    created_at=now,
                )
            )

    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=1,
            action="created",
            actor_id=author.id,
            to_user_id=handler.id,
            receiver_role=receiver_role,
            detail=route_detail,
            created_at=now,
        )
    )

    event_type = "admin_triage_required" if routing_source == "fallback_manual" else "ticket_assigned"
    await emit_event(
        db,
        ticket=ticket,
        event_type=event_type,
        recipient_id=handler.id,
        title=f"新工单 {ticket.id}：{ticket.title[:40]}",
        body=route_detail,
    )
    if routing_source == "fallback_manual" and settings.duty_user_id != handler.id:
        await emit_event(
            db,
            ticket=ticket,
            event_type="admin_triage_duty_notice",
            recipient_id=settings.duty_user_id,
            title=f"[AI 降级] {ticket.id} 待管理员手工分派",
            body=route_detail,
        )

    await db.commit()
    return await serialize_ticket(db, ticket, viewer=author), True


async def accept_ticket(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    expected_version: int | None = None,
) -> dict:
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)
    if ticket.status != "pending_accept":
        raise HTTPException(status_code=409, detail=f"当前状态 ({ticket.status}) 不可接单")
    if actor.id == ticket.author_id:
        raise HTTPException(status_code=403, detail="提问者不能接自己的工单")
    if actor.id != ticket.handler_id:
        raise HTTPException(status_code=403, detail="仅当前被分派人可以接单")

    now = utcnow()
    ticket.status = "in_progress"
    ticket.due_at = None
    ticket.next_action = "none"
    ticket.last_activity_at = now
    ticket.version += 1

    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=ticket.round_no,
            action="accepted",
            actor_id=actor.id,
            to_user_id=actor.id,
            receiver_role=ticket.receiver_role,
            detail=f"{actor.name} 已接单处理",
            created_at=now,
        )
    )
    await emit_event(
        db,
        ticket=ticket,
        event_type="ticket_accepted",
        recipient_id=ticket.author_id,
        title=f"{ticket.id} 已由 {actor.name} 接单",
        body=ticket.title,
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def post_message(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    content: str,
    is_human_answer: bool = False,
    attachment_ids: list[str] | None = None,
    expected_version: int | None = None,
) -> dict:
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)

    text = content.strip()
    if not text:
        raise HTTPException(status_code=400, detail="消息内容不能为空")

    helper_ids = {
        h.user_id
        for h in (
            await db.execute(select(TicketHelper).where(TicketHelper.ticket_id == ticket.id))
        ).scalars().all()
    }
    now = utcnow()
    points_awarded = 0

    if is_human_answer:
        if actor.id == ticket.author_id:
            raise HTTPException(status_code=403, detail="提问者不能提交正式答复")
        if actor.id != ticket.handler_id and actor.id not in helper_ids:
            raise HTTPException(status_code=403, detail="仅当前处理人或已受邀协查人可提交正式答复")
        if ticket.status != "in_progress":
            raise HTTPException(
                status_code=409,
                detail=f"仅处理中 (in_progress) 状态允许正式答复，当前状态：{ticket.status}",
            )

        cancelled = await _cancel_pending_transfers(db, ticket.id, now)

        existing_pts = (
            await db.execute(
                select(PointLedger.id).where(
                    PointLedger.ref_type == "answer",
                    PointLedger.ref_id == ticket.id,
                    PointLedger.user_id == actor.id,
                )
            )
        ).first()
        if existing_pts is None:
            db.add(
                PointLedger(
                    user_id=actor.id,
                    ref_type="answer",
                    ref_id=ticket.id,
                    score=1,
                    reason=f"正式回答工单 {ticket.id}",
                    created_at=now,
                )
            )
            points_awarded = 1

        ticket.status = "pending_confirm"
        ticket.due_at = None
        ticket.last_activity_at = now
        ticket.version += 1

        detail = f"{actor.name} 提交正式答复"
        if points_awarded:
            detail += "（+1 积分）"
        if cancelled:
            detail += f"，同步取消 {cancelled} 条待处理交接"
        db.add(
            TicketAssignmentLog(
                ticket_id=ticket.id,
                round_no=ticket.round_no,
                action="answered",
                actor_id=actor.id,
                detail=detail,
                created_at=now,
            )
        )
        await emit_event(
            db,
            ticket=ticket,
            event_type=f"ticket_answered_v{ticket.version}",
            recipient_id=ticket.author_id,
            title=f"{ticket.id} 收到来自 {actor.name} 的正式答复",
            body=text[:120],
        )
    else:
        # Regular follow-up comment: check participant/coordinator permission
        mod = await db.get(ResponsibilityModule, ticket.module_id) if ticket.module_id else None
        allowed = (
            actor.is_admin
            or actor.id in {ticket.author_id, ticket.handler_id, ticket.duty_user_id}
            or actor.id in helper_ids
            or (mod is not None and actor.id in {mod.owner_id, mod.backup_id})
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="无权向该工单发送消息")
        ticket.last_activity_at = now

    msg = TicketMessage(
        ticket_id=ticket.id,
        author_id=actor.id,
        content=text,
        is_human_answer=is_human_answer,
        is_ai=False,
        created_at=now,
    )
    db.add(msg)
    await db.flush()

    if attachment_ids:
        await _bind_attachments(
            db,
            attachment_ids=attachment_ids,
            uploader_id=actor.id,
            ticket_id=ticket.id,
            message_id=msg.id,
            now=now,
        )

    await db.commit()
    detail_data = await serialize_ticket(db, ticket, viewer=actor)
    detail_data["points_awarded"] = points_awarded
    return detail_data


async def resolve_ticket(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    expected_version: int | None = None,
) -> dict:
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)
    if actor.id != ticket.author_id:
        raise HTTPException(status_code=403, detail="仅提问者可以确认解决")
    if ticket.status != "pending_confirm":
        raise HTTPException(
            status_code=409,
            detail=f"当前状态 ({ticket.status}) 不可确认解决，需先收到正式答复",
        )

    now = utcnow()
    ticket.status = "resolved"
    ticket.resolved_at = now
    ticket.last_activity_at = now
    ticket.version += 1

    # Auto-create at most one sanitized QA draft WITHOUT any attachment references!
    existing_draft = (
        await db.execute(
            select(KnowledgeDoc).where(KnowledgeDoc.source_ticket_id == ticket.id)
        )
    ).scalar_one_or_none()
    if existing_draft is None:
        answers = (
            await db.execute(
                select(TicketMessage)
                .where(
                    TicketMessage.ticket_id == ticket.id,
                    TicketMessage.is_human_answer.is_(True),
                )
                .order_by(TicketMessage.created_at)
            )
        ).scalars().all()
        qa_body = "\n\n---\n\n".join(a.content for a in answers) if answers else ""
        qa_author_id = (answers[0].author_id if answers and answers[0].author_id else ticket.handler_id)
        doc_id = await _next_doc_id(db)
        db.add(
            KnowledgeDoc(
                id=doc_id,
                module_id=ticket.module_id,
                doc_type="qa",
                title=ticket.title,
                title_key=ticket.title.strip().lower(),
                body=qa_body,
                wiki_url=None,
                wiki_key=None,
                tags_json="[]",
                author_id=qa_author_id,
                is_published=False,
                doc_version=1,
                source_ticket_id=ticket.id,
                source_acl_json='{"scope": "public"}',
                permission_version=1,
                created_at=now,
                updated_at=now,
            )
        )

    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=ticket.round_no,
            action="resolved",
            actor_id=actor.id,
            detail="提问者确认已解决，已生成脱敏问答草稿（不含原图）",
            created_at=now,
        )
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def reopen_ticket(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    note: str = "",
    expected_version: int | None = None,
) -> dict:
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)
    if actor.id != ticket.author_id:
        raise HTTPException(status_code=403, detail="仅提问者可以反馈未解决")
    if ticket.status != "pending_confirm":
        raise HTTPException(status_code=409, detail=f"当前状态 ({ticket.status}) 不可重新打开")

    now = utcnow()
    ticket.status = "in_progress"
    ticket.last_activity_at = now
    ticket.version += 1

    if note.strip():
        db.add(
            TicketMessage(
                ticket_id=ticket.id,
                author_id=actor.id,
                content=note.strip(),
                is_human_answer=False,
                created_at=now,
            )
        )
    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=ticket.round_no,
            action="reopened",
            actor_id=actor.id,
            detail=f"提问者反馈仍未解决，回到处理中：{note.strip()[:80]}",
            created_at=now,
        )
    )
    await emit_event(
        db,
        ticket=ticket,
        event_type=f"ticket_reopened_v{ticket.version}",
        recipient_id=ticket.handler_id,
        title=f"{ticket.id} 提问者反馈仍未解决",
        body=note.strip() or ticket.title,
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def assign_ticket(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    module_id: str | None = None,
    target_user_ref: str | None = None,
    note: str = "",
    expected_version: int | None = None,
) -> dict:
    """Explicit assign/reassign: resets status to ``pending_accept`` and restarts timer."""
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)
    if ticket.status == "resolved":
        raise HTTPException(status_code=409, detail="已解决工单不可改派")

    allowed = actor.is_admin or actor.id in {ticket.duty_user_id, ticket.handler_id}
    if not allowed:
        raise HTTPException(status_code=403, detail="仅管理员、值班人或当前处理人可指定责任田/改派")

    settings = await get_settings_row(db)
    now = utcnow()
    mod: ResponsibilityModule | None = None
    if module_id is not None:
        mod = await db.get(ResponsibilityModule, module_id)
        if mod is None:
            raise HTTPException(status_code=404, detail=f"责任田模块不存在：{module_id}")
        ticket.module_id = mod.id
    elif ticket.module_id:
        mod = await db.get(ResponsibilityModule, ticket.module_id)

    if target_user_ref:
        target = await resolve_user_ref(db, target_user_ref)
        if target.id == ticket.author_id:
            raise HTTPException(status_code=400, detail="不能把工单派给提问者本人")
        if mod and target.id == mod.owner_id:
            role, nxt = "primary", "escalate_backup"
        elif mod and target.id == mod.backup_id:
            role, nxt = "backup", "escalate_owner"
        elif target.id == settings.escalation_owner_id:
            role, nxt = "escalation_final", "manual_reassign_only"
        else:
            role, nxt = "duty", "escalate_owner"
        detail = f"{actor.name} 改派给 {target.name}" + (f"：{note.strip()}" if note.strip() else "")
    elif mod is not None:
        target, role, nxt, detail = await _pick_module_handler(
            db, mod, settings, author_id=ticket.author_id
        )
        detail = f"{actor.name} 指定模块 {mod.id} → {detail}"
    else:
        raise HTTPException(status_code=400, detail="请至少提供 module_id 或 handler_id")

    await _cancel_pending_transfers(db, ticket.id, now)
    prev_handler = ticket.handler_id
    ticket.handler_id = target.id
    ticket.status = "pending_accept"
    ticket.receiver_role = role
    ticket.next_action = nxt
    ticket.routing_source = "admin_assigned" if actor.is_admin else ticket.routing_source
    ticket.round_no += 1
    ticket.version += 1
    ticket.assigned_at = now
    ticket.due_at = now + timedelta(minutes=settings.escalate_minutes)
    ticket.last_activity_at = now

    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=ticket.round_no,
            action="assigned",
            actor_id=actor.id,
            from_user_id=prev_handler,
            to_user_id=target.id,
            receiver_role=role,
            detail=detail,
            created_at=now,
        )
    )
    await emit_event(
        db,
        ticket=ticket,
        event_type="ticket_assigned",
        recipient_id=target.id,
        title=f"工单 {ticket.id} 已分派给你",
        body=detail,
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def batch_assign_tickets(
    db: AsyncSession,
    *,
    admin: User,
    ticket_ids: list[str],
    module_id: str | None = None,
    target_user_ref: str | None = None,
    note: str = "",
) -> dict:
    updated: list[dict] = []
    skipped: list[dict] = []
    for tid in ticket_ids:
        try:
            res = await assign_ticket(
                db,
                tid,
                actor=admin,
                module_id=module_id,
                target_user_ref=target_user_ref,
                note=note or "管理员批量手工分派",
            )
            updated.append({"id": tid, "handler_id": res["handler_id"], "module_id": res["module_id"]})
        except HTTPException as exc:
            skipped.append({"id": tid, "reason": exc.detail})
    return {"updated": updated, "skipped": skipped}


async def handoff_to_backup(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    expected_version: int | None = None,
) -> dict:
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)
    if ticket.status not in {"pending_accept", "in_progress"}:
        raise HTTPException(status_code=409, detail="当前状态不可交给备份")
    if not (actor.is_admin or actor.id in {ticket.handler_id, ticket.duty_user_id}):
        raise HTTPException(status_code=403, detail="无权将此工单交给备份")
    if not ticket.module_id:
        raise HTTPException(status_code=400, detail="未知模块没有预设备份负责人")

    mod = await db.get(ResponsibilityModule, ticket.module_id)
    if mod is None:
        raise HTTPException(status_code=404, detail="责任田模块不存在")
    backup = await db.get(User, mod.backup_id)
    if backup is None or not backup.is_active:
        raise HTTPException(status_code=409, detail="模块备份负责人不可用")
    if backup.id == ticket.author_id:
        raise HTTPException(status_code=409, detail="备份负责人是提问者本人，不能转交")
    if backup.id == ticket.handler_id:
        raise HTTPException(status_code=409, detail="当前处理人已是备份负责人")

    settings = await get_settings_row(db)
    now = utcnow()
    await _cancel_pending_transfers(db, ticket.id, now)
    prev_handler = ticket.handler_id
    ticket.handler_id = backup.id
    ticket.status = "pending_accept"
    ticket.receiver_role = "backup"
    ticket.next_action = "escalate_owner"
    ticket.round_no += 1
    ticket.version += 1
    ticket.assigned_at = now
    ticket.due_at = now + timedelta(minutes=settings.escalate_minutes)
    ticket.last_activity_at = now

    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=ticket.round_no,
            action="handoff_backup",
            actor_id=actor.id,
            from_user_id=prev_handler,
            to_user_id=backup.id,
            receiver_role="backup",
            detail=f"{actor.name} 将工单交给模块备份 {backup.name}",
            created_at=now,
        )
    )
    await emit_event(
        db,
        ticket=ticket,
        event_type="ticket_assigned",
        recipient_id=backup.id,
        title=f"工单 {ticket.id} 已转交给备份负责人",
        body=ticket.title,
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def add_helper(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    helper_ref: str,
) -> dict:
    ticket = await db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    if ticket.status == "resolved":
        raise HTTPException(status_code=409, detail="已解决工单不可邀请协查")
    if not (actor.is_admin or actor.id in {ticket.handler_id, ticket.duty_user_id}):
        raise HTTPException(status_code=403, detail="仅当前处理人、值班人或管理员可邀请协查")

    helper = await resolve_user_ref(db, helper_ref)
    if helper.id == ticket.author_id:
        raise HTTPException(status_code=400, detail="不能邀请提问者本人作为协查")
    if helper.id == ticket.handler_id:
        raise HTTPException(status_code=400, detail="该成员已是当前处理人")

    existing = (
        await db.execute(
            select(TicketHelper).where(
                TicketHelper.ticket_id == ticket.id,
                TicketHelper.user_id == helper.id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            TicketHelper(
                ticket_id=ticket.id,
                user_id=helper.id,
                invited_by_id=actor.id,
            )
        )
        db.add(
            TicketAssignmentLog(
                ticket_id=ticket.id,
                round_no=ticket.round_no,
                action="helper_invited",
                actor_id=actor.id,
                to_user_id=helper.id,
                detail=f"{actor.name} 邀请 {helper.name} 协查",
                created_at=utcnow(),
            )
        )
        await emit_event(
            db,
            ticket=ticket,
            event_type=f"helper_invited_{helper.id}",
            recipient_id=helper.id,
            title=f"你被邀请协查工单 {ticket.id}",
            body=ticket.title,
        )
        await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def create_transfer(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    target_user_ref: str,
    note: str = "",
    expected_version: int | None = None,
) -> dict:
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)
    if ticket.status != "in_progress":
        raise HTTPException(status_code=409, detail="仅处理中 (in_progress) 工单支持发起交接")
    if not (actor.is_admin or actor.id in {ticket.handler_id, ticket.duty_user_id}):
        raise HTTPException(status_code=403, detail="无权发起交接")

    target = await resolve_user_ref(db, target_user_ref)
    if target.id == ticket.author_id:
        raise HTTPException(status_code=400, detail="不能交接给提问者本人")
    if target.id == ticket.handler_id:
        raise HTTPException(status_code=400, detail="不能交接给当前处理人自己")

    active_existing = (
        await db.execute(
            select(TicketTransfer).where(
                TicketTransfer.ticket_id == ticket.id,
                TicketTransfer.status == "pending",
            )
        )
    ).scalar_one_or_none()
    if active_existing is not None:
        raise HTTPException(status_code=409, detail="当前已存在待处理的交接请求，请先撤回或等待对方处理")

    now = utcnow()
    trf = TicketTransfer(
        ticket_id=ticket.id,
        from_user_id=ticket.handler_id,
        to_user_id=target.id,
        note=note.strip(),
        status="pending",
        created_at=now,
    )
    db.add(trf)
    ticket.version += 1
    ticket.last_activity_at = now
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="交接请求并发冲突，请刷新重试") from exc

    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=ticket.round_no,
            action="transfer_requested",
            actor_id=actor.id,
            from_user_id=ticket.handler_id,
            to_user_id=target.id,
            detail=f"{actor.name} 发起交接 ({trf.id}) → {target.name}",
            created_at=now,
        )
    )
    await emit_event(
        db,
        ticket=ticket,
        event_type=f"transfer_req_{trf.id}",
        recipient_id=target.id,
        title=f"工单 {ticket.id} 交接请求待确认",
        body=note.strip() or ticket.title,
        payload={"transfer_id": trf.id},
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def act_on_transfer(
    db: AsyncSession,
    ticket_id: str,
    transfer_id: str,
    *,
    action: str,  # accept | reject | cancel
    actor: User,
    expected_version: int | None = None,
) -> dict:
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)

    trf = await db.get(TicketTransfer, transfer_id)
    if trf is None or trf.ticket_id != ticket.id:
        raise HTTPException(status_code=404, detail="交接请求不存在")
    if trf.status != "pending":
        raise HTTPException(
            status_code=409,
            detail=f"该交接请求已失效（状态：{trf.status}），无法执行 {action}",
        )

    now = utcnow()
    if action == "accept":
        if actor.id != trf.to_user_id:
            raise HTTPException(status_code=403, detail="仅交接目标人可以确认接手")
        if ticket.status != "in_progress":
            raise HTTPException(status_code=409, detail="工单状态已变化，无法接受交接")
        trf.status = "accepted"
        trf.resolved_at = now
        prev_handler = ticket.handler_id
        ticket.handler_id = trf.to_user_id
        ticket.round_no += 1
        ticket.version += 1
        ticket.due_at = None
        ticket.last_activity_at = now
        db.add(
            TicketAssignmentLog(
                ticket_id=ticket.id,
                round_no=ticket.round_no,
                action="transfer_accepted",
                actor_id=actor.id,
                from_user_id=prev_handler,
                to_user_id=actor.id,
                detail=f"{actor.name} 确认接手交接 ({trf.id})",
                created_at=now,
            )
        )
        await emit_event(
            db,
            ticket=ticket,
            event_type=f"transfer_accepted_{trf.id}",
            recipient_id=prev_handler,
            title=f"{ticket.id} 已由 {actor.name} 接手",
            body=ticket.title,
        )
    elif action == "reject":
        if actor.id != trf.to_user_id:
            raise HTTPException(status_code=403, detail="仅交接目标人可以拒绝交接")
        trf.status = "rejected"
        trf.resolved_at = now
        ticket.version += 1
        ticket.last_activity_at = now
        db.add(
            TicketAssignmentLog(
                ticket_id=ticket.id,
                round_no=ticket.round_no,
                action="transfer_rejected",
                actor_id=actor.id,
                from_user_id=trf.from_user_id,
                to_user_id=actor.id,
                detail=f"{actor.name} 拒绝交接 ({trf.id})",
                created_at=now,
            )
        )
    elif action == "cancel":
        allowed = actor.is_admin or actor.id in {trf.from_user_id, ticket.handler_id, ticket.duty_user_id}
        if not allowed:
            raise HTTPException(status_code=403, detail="无权撤回此交接请求")
        trf.status = "cancelled"
        trf.resolved_at = now
        ticket.version += 1
        ticket.last_activity_at = now
        db.add(
            TicketAssignmentLog(
                ticket_id=ticket.id,
                round_no=ticket.round_no,
                action="transfer_cancelled",
                actor_id=actor.id,
                from_user_id=trf.from_user_id,
                to_user_id=trf.to_user_id,
                detail=f"{actor.name} 撤回交接 ({trf.id})",
                created_at=now,
            )
        )
    else:
        raise HTTPException(status_code=400, detail=f"不支持的操作：{action}")

    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)
