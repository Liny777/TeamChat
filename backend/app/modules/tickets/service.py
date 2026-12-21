"""Ticket lifecycle, visibility RBAC, bulk serialization, AI-answered Option A, and batch assign."""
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
        val = (await db.execute(text("SELECT nextval('team_work_ticket_id_seq')"))).scalar_one()
        return f"Q{int(val)}"
    ids = (await db.execute(select(Ticket.id))).scalars().all()
    nums = [int(m.group(1)) for tid in ids if (m := re.fullmatch(r"Q(\d+)", tid))]
    return f"Q{(max(nums) if nums else 1020) + 1}"


async def _next_doc_id(db: AsyncSession) -> str:
    if is_postgres(db):
        val = (await db.execute(text("SELECT nextval('team_work_doc_id_seq')"))).scalar_one()
        return f"D{int(val)}"
    ids = (await db.execute(select(KnowledgeDoc.id))).scalars().all()
    nums = [int(m.group(1)) for did in ids if (m := re.fullmatch(r"D(\d+)", did))]
    return f"D{(max(nums) if nums else 120) + 1}"


async def _next_seq_no(db: AsyncSession, ticket_id: str) -> int:
    res = await db.execute(
        select(func.max(TicketMessage.seq_no)).where(TicketMessage.ticket_id == ticket_id)
    )
    return int(res.scalar_one() or 0) + 1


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
    recipient_id: str | None,
    title: str,
    body: str,
    payload: dict | None = None,
) -> None:
    """Write both an in-app Notification and a transactional OutboxEvent atomically."""
    if not recipient_id:
        return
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


def _derive_title(raw_title: str, raw_content: str | None) -> tuple[str, str]:
    """Ensure title fits <= 300 chars while preserving full content (review #09)."""
    title_in = (raw_title or "").strip()
    content_in = (raw_content if raw_content is not None else title_in).strip()
    if not title_in and not content_in:
        raise HTTPException(status_code=400, detail="问题内容不能为空")
    body = content_in or title_in
    if not title_in:
        title_in = body
    first_line = title_in.splitlines()[0].strip() or title_in
    if len(first_line) > 120:
        short_title = first_line[:119] + "…"
    else:
        short_title = first_line
    return short_title, body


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

    Review #04 fix: only route to backup when ``p_load >= overload_threshold``
    AND ``b_load < p_load`` so backups never accumulate unbounded load (e.g. 3:10).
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
            if b_load < p_load:
                return (
                    backup,
                    "backup",
                    "escalate_owner",
                    f"主责 {primary.name} 在手 {p_load} 单达阈值 {settings.overload_threshold} 且备份更空闲（{b_load} 单），直派备份 {backup.name}",
                )
            return (
                primary,
                "primary",
                "escalate_backup",
                f"主责 {primary.name}（{p_load} 单）与备份 {backup.name}（{b_load} 单）均较高，仍派给主责保持均衡",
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
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"附件不存在：{att_id}")
        if att.uploader_id != uploader_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="不能绑定他人上传的暂存截图")
        if att.message_id is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="截图已绑定到其他消息，请重新上传")
        exp = _as_utc(att.expires_at)
        if exp is not None and exp < now:
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="暂存截图已过期，请重新上传")
        att.ticket_id = ticket_id
        att.message_id = message_id
        bound.append(att)
    return bound


async def _cancel_pending_transfers(db: AsyncSession, ticket_id: str, now: datetime) -> int:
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


def _ticket_visible_to(
    user: User,
    ticket: Ticket,
    *,
    helper_ids: set[str],
    mod: ResponsibilityModule | None,
    pending_transfer: TicketTransfer | None,
) -> bool:
    """Unified authorization predicate for raw tickets/messages (review #03)."""
    if user.is_admin:
        return True
    if user.id in {ticket.author_id, ticket.handler_id, ticket.duty_user_id}:
        return True
    if user.id in helper_ids:
        return True
    if mod is not None and user.id in {mod.owner_id, mod.backup_id}:
        return True
    if pending_transfer is not None and user.id == pending_transfer.to_user_id:
        return True
    return False


async def can_view_ticket(db: AsyncSession, user: User, ticket: Ticket) -> bool:
    if user.is_admin or user.id in {ticket.author_id, ticket.handler_id, ticket.duty_user_id}:
        return True
    helper_hit = (
        await db.execute(
            select(TicketHelper.id).where(
                TicketHelper.ticket_id == ticket.id,
                TicketHelper.user_id == user.id,
            )
        )
    ).first()
    if helper_hit is not None:
        return True
    if ticket.module_id:
        mod = await db.get(ResponsibilityModule, ticket.module_id)
        if mod and user.id in {mod.owner_id, mod.backup_id}:
            return True
    trf_hit = (
        await db.execute(
            select(TicketTransfer.id).where(
                TicketTransfer.ticket_id == ticket.id,
                TicketTransfer.status == "pending",
                TicketTransfer.to_user_id == user.id,
            )
        )
    ).first()
    return trf_hit is not None


def _compute_next_station_label(
    ticket: Ticket,
    mod: ResponsibilityModule | None,
    settings: SystemSetting,
    users: dict[str, User],
) -> str | None:
    if ticket.status != "pending_accept":
        return None
    if ticket.receiver_role == "primary" and mod and mod.backup_id != ticket.author_id:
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


async def serialize_tickets_batch(
    db: AsyncSession,
    tickets: list[Ticket],
    *,
    viewer: User | None = None,
    include_details: bool = False,
    enforce_visibility: bool = False,
) -> list[dict]:
    """Bulk serializer avoiding N+1 queries (review #10)."""
    if not tickets:
        return []

    tids = [t.id for t in tickets]
    settings = await get_settings_row(db)
    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    mod_ids = sorted({t.module_id for t in tickets if t.module_id})
    mods: dict[str, ResponsibilityModule] = {}
    if mod_ids:
        mods = {
            m.id: m
            for m in (
                await db.execute(select(ResponsibilityModule).where(ResponsibilityModule.id.in_(mod_ids)))
            ).scalars().all()
        }

    helpers_by_tid: dict[str, list[str]] = {}
    for h in (await db.execute(select(TicketHelper).where(TicketHelper.ticket_id.in_(tids)))).scalars().all():
        helpers_by_tid.setdefault(h.ticket_id, []).append(h.user_id)

    trf_by_tid: dict[str, TicketTransfer] = {}
    for trf in (
        await db.execute(
            select(TicketTransfer).where(
                TicketTransfer.ticket_id.in_(tids),
                TicketTransfer.status == "pending",
            )
        )
    ).scalars().all():
        trf_by_tid[trf.ticket_id] = trf

    draft_by_tid: dict[str, str] = {}
    for d in (
        await db.execute(
            select(KnowledgeDoc.id, KnowledgeDoc.source_ticket_id).where(
                KnowledgeDoc.source_ticket_id.in_(tids)
            )
        )
    ).all():
        if d[1]:
            draft_by_tid[d[1]] = d[0]

    msgs_by_tid: dict[str, list[TicketMessage]] = {}
    atts_by_msg: dict[str, list[Attachment]] = {}
    logs_by_tid: dict[str, list[TicketAssignmentLog]] = {}
    aig_by_tid: dict[str, list[AIGeneration]] = {}

    if include_details:
        for m in (
            await db.execute(
                select(TicketMessage)
                .where(TicketMessage.ticket_id.in_(tids))
                .order_by(TicketMessage.seq_no, TicketMessage.created_at, TicketMessage.id)
            )
        ).scalars().all():
            msgs_by_tid.setdefault(m.ticket_id, []).append(m)

        for a in (await db.execute(select(Attachment).where(Attachment.ticket_id.in_(tids)))).scalars().all():
            if a.message_id:
                atts_by_msg.setdefault(a.message_id, []).append(a)

        for lg in (
            await db.execute(
                select(TicketAssignmentLog)
                .where(TicketAssignmentLog.ticket_id.in_(tids))
                .order_by(TicketAssignmentLog.created_at, TicketAssignmentLog.id)
            )
        ).scalars().all():
            logs_by_tid.setdefault(lg.ticket_id, []).append(lg)

        for g in (
            await db.execute(
                select(AIGeneration)
                .where(AIGeneration.ticket_id.in_(tids))
                .order_by(AIGeneration.created_at.desc())
            )
        ).scalars().all():
            aig_by_tid.setdefault(g.ticket_id, []).append(g)

    now = utcnow()
    results: list[dict] = []
    for ticket in tickets:
        mod = mods.get(ticket.module_id) if ticket.module_id else None
        helper_ids = helpers_by_tid.get(ticket.id, [])
        helper_set = set(helper_ids)
        pending_transfer = trf_by_tid.get(ticket.id)

        if enforce_visibility and viewer is not None:
            if not _ticket_visible_to(
                viewer, ticket, helper_ids=helper_set, mod=mod, pending_transfer=pending_transfer
            ):
                continue

        due_at = _as_utc(ticket.due_at)
        is_overdue_waiting = bool(
            ticket.status == "pending_accept" and due_at is not None and due_at <= now
        )
        item: dict = {
            "id": ticket.id,
            "client_request_id": ticket.client_request_id,
            "module_id": ticket.module_id,
            "module_title": mod.title if mod else None,
            "title": ticket.title,
            "author_id": ticket.author_id,
            "author_name": users[ticket.author_id].name if ticket.author_id in users else ticket.author_id,
            "handler_id": ticket.handler_id,
            "handler_name": (
                users[ticket.handler_id].name
                if ticket.handler_id and ticket.handler_id in users
                else ticket.handler_id
            ),
            "duty_user_id": ticket.duty_user_id,
            "duty_user_name": users[ticket.duty_user_id].name if ticket.duty_user_id in users else ticket.duty_user_id,
            "status": ticket.status,
            "receiver_role": ticket.receiver_role,
            "routing_source": ticket.routing_source,
            "next_action": ticket.next_action,
            "next_station": _compute_next_station_label(ticket, mod, settings, users),
            "ai_status": ticket.ai_status,
            "round_no": ticket.round_no,
            "version": ticket.version,
            "assigned_at": _as_utc(ticket.assigned_at).isoformat() if ticket.assigned_at else None,
            "due_at": due_at.isoformat() if due_at else None,
            "is_overdue_waiting": is_overdue_waiting,
            "resolved_at": _as_utc(ticket.resolved_at).isoformat() if ticket.resolved_at else None,
            "created_at": _as_utc(ticket.created_at).isoformat() if ticket.created_at else None,
            "last_activity_at": _as_utc(ticket.last_activity_at).isoformat() if ticket.last_activity_at else None,
            "qa_draft_id": draft_by_tid.get(ticket.id),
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
            can_see_atts = (
                True
                if viewer is None
                else _ticket_visible_to(
                    viewer, ticket, helper_ids=helper_set, mod=mod, pending_transfer=pending_transfer
                )
            )
            item["messages"] = [
                {
                    "id": m.id,
                    "seq_no": m.seq_no,
                    "author_id": m.author_id,
                    "author_name": (
                        "AI 助手"
                        if m.is_ai
                        else (users[m.author_id].name if m.author_id in users else m.author_id)
                    ),
                    "content": m.content,
                    "is_human_answer": m.is_human_answer,
                    "is_ai": m.is_ai,
                    "attachments": (
                        [
                            {
                                "id": a.id,
                                "filename": a.filename,
                                "content_type": a.content_type,
                                "size_bytes": a.size_bytes,
                                "url": f"/api/attachments/{a.id}",
                            }
                            for a in atts_by_msg.get(m.id, [])
                        ]
                        if can_see_atts
                        else []
                    ),
                    "created_at": _as_utc(m.created_at).isoformat() if m.created_at else None,
                }
                for m in msgs_by_tid.get(ticket.id, [])
            ]
            item["logs"] = [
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
                for lg in logs_by_tid.get(ticket.id, [])
            ]
            item["ai_generations"] = [
                {
                    "id": g.id,
                    "status": g.status,
                    "predicted_module_id": g.predicted_module_id,
                    "confidence": g.confidence,
                    "citations": json.loads(g.citations_json or "[]"),
                    "error_message": g.error_message,
                }
                for g in aig_by_tid.get(ticket.id, [])
            ]

        results.append(item)
    return results


async def serialize_ticket(
    db: AsyncSession,
    ticket: Ticket,
    *,
    viewer: User | None = None,
    include_details: bool = True,
) -> dict:
    rows = await serialize_tickets_batch(
        db, [ticket], viewer=viewer, include_details=include_details, enforce_visibility=False
    )
    return rows[0]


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
    """Create a ticket idempotently with decoupled classification, AI search, and dispatch.

    - Review #09: preserves full content while deriving concise <=120 char title.
    - Review #11 (Option A): AI hit stays in ``ai_answered`` without premature human dispatch.
      Module classification runs even when ``ask_ai=False``; AI search runs even when ``module_id`` is preset.
    - Review #12: missing auto-classified module gracefully routes to duty/admin without 500.
    - Review #15: assigns monotonic ``seq_no`` (1 = prompt, 2 = AI reply).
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

    short_title, body_text = _derive_title(title, content)
    settings = await get_settings_row(db)
    now = utcnow()

    resolved_module_id: str | None = None
    routing_source = "ai_classified"
    ai_status = "none"
    ai_result: ai_service.AIClassifyResult | None = None
    ai_error: str | None = None
    degraded = False

    if module_id:
        mod_check = await db.get(ResponsibilityModule, module_id)
        if mod_check is None:
            raise HTTPException(status_code=400, detail=f"所选责任田模块不存在：{module_id}")
        resolved_module_id = mod_check.id
        routing_source = "user_selected"

    # Decoupled AI classification & knowledge search (review #11)
    if settings.ai_degrade_mode == "force_manual" and resolved_module_id is None:
        degraded = True
        routing_source = "fallback_manual"
        ai_status = "degraded"
        ai_error = "管理员已开启强制手工分派模式"
    elif ai_service.circuit_breaker.is_open() and resolved_module_id is None:
        degraded = True
        routing_source = "fallback_manual"
        ai_status = "degraded"
        ai_error = "AI 模型熔断中（60s 自动恢复窗口），0 秒降级为待管理员手工分派"
    else:
        if ask_ai:
            try:
                ai_result = await ai_service.classify_and_answer(
                    db,
                    f"{short_title}\n{body_text}",
                    preset_module_id=resolved_module_id,
                )
                ai_status = "completed"
                if resolved_module_id is None:
                    if ai_result.module_id:
                        resolved_module_id = ai_result.module_id
                        routing_source = "ai_classified"
                    else:
                        routing_source = "unknown_duty"
            except ai_service.AIModelUnavailableError as exc:
                degraded = resolved_module_id is None
                ai_status = "degraded"
                ai_error = f"AI 模型调用失败：{exc}"
                if resolved_module_id is None:
                    routing_source = "fallback_manual"
        else:
            # Manual mode: still classify module if user didn't pick one!
            ai_status = "skipped"
            if resolved_module_id is None:
                try:
                    predicted = await ai_service.classify_module(db, f"{short_title}\n{body_text}")
                    if predicted:
                        resolved_module_id = predicted
                        routing_source = "ai_classified"
                    else:
                        routing_source = "unknown_duty"
                except ai_service.AIModelUnavailableError as exc:
                    degraded = True
                    routing_source = "fallback_manual"
                    ai_status = "degraded"
                    ai_error = f"AI 分类失败：{exc}"

    # Verify resolved_module_id exists in DB (defensive guard for review #12)
    resolved_mod: ResponsibilityModule | None = None
    if resolved_module_id is not None:
        resolved_mod = await db.get(ResponsibilityModule, resolved_module_id)
        if resolved_mod is None:
            resolved_module_id = None
            routing_source = "unknown_duty"

    # Decide initial status & dispatch (Option A: AI hit stays in ai_answered!)
    ai_hit = bool(ask_ai and ai_result is not None and ai_result.answer_text)
    if ai_hit:
        ticket_status = "ai_answered"
        handler_id: str | None = None
        receiver_role = "none"
        next_action = "user_confirm_or_handoff"
        due_at: datetime | None = None
        route_detail = "AI 已命中已发布知识，暂未派发人工；用户确认未解决可随时转人工"
    elif degraded or routing_source == "fallback_manual":
        handler = await _pick_fallback_user(db, settings, exclude_ids={author_id})
        esc_owner = await db.get(User, settings.escalation_owner_id)
        if esc_owner and esc_owner.is_active and esc_owner.id != author_id:
            handler = esc_owner
        ticket_status = "pending_accept"
        handler_id = handler.id
        receiver_role = "admin_triage"
        next_action = "manual_reassign_only"
        due_at = now + timedelta(minutes=settings.escalate_minutes)
        route_detail = f"AI 降级：{ai_error or '模型不可用'}，已 0 秒进入待管理员手工分派队列"
    elif resolved_mod is not None:
        handler, receiver_role, next_action, route_detail = await _pick_module_handler(
            db, resolved_mod, settings, author_id=author_id
        )
        ticket_status = "pending_accept"
        handler_id = handler.id
        due_at = now + timedelta(minutes=settings.escalate_minutes)
    else:
        duty = await db.get(User, settings.duty_user_id)
        if duty and duty.is_active and duty.id != author_id:
            ticket_status = "pending_accept"
            handler_id = duty.id
            receiver_role = "duty"
            next_action = "escalate_owner"
            route_detail = f"模块未知，派给当前值班人 {duty.name}"
        else:
            handler = await _pick_fallback_user(db, settings, exclude_ids={author_id})
            ticket_status = "pending_accept"
            handler_id = handler.id
            receiver_role = "escalation_final"
            next_action = "manual_reassign_only"
            route_detail = f"模块未知且值班人不可用，派给 {handler.name}"
        due_at = now + timedelta(minutes=settings.escalate_minutes)

    ticket_id = await _next_ticket_id(db)
    ticket = Ticket(
        id=ticket_id,
        client_request_id=req_id,
        module_id=resolved_module_id,
        title=short_title,
        author_id=author_id,
        handler_id=handler_id,
        duty_user_id=settings.duty_user_id,
        status=ticket_status,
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
        seq_no=1,
        author_id=author_id,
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
            uploader_id=author_id,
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
                    seq_no=2,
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
            action="ai_answered" if ai_hit else "created",
            actor_id=author_id,
            to_user_id=handler_id,
            receiver_role=receiver_role,
            detail=route_detail,
            created_at=now,
        )
    )

    if not ai_hit and handler_id:
        event_type = "admin_triage_required" if routing_source == "fallback_manual" else "ticket_assigned"
        await emit_event(
            db,
            ticket=ticket,
            event_type=event_type,
            recipient_id=handler_id,
            title=f"新工单 {ticket.id}：{ticket.title[:40]}",
            body=route_detail,
        )
        if routing_source == "fallback_manual" and settings.duty_user_id != handler_id:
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


async def handoff_ai_ticket(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    note: str = "",
    attachment_ids: list[str] | None = None,
    expected_version: int | None = None,
) -> dict:
    """User escalates an ``ai_answered`` ticket to human support (review #11 Option A)."""
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)
    if actor.id != ticket.author_id and not actor.is_admin:
        raise HTTPException(status_code=403, detail="仅提问者本人可发起转人工")
    if ticket.status != "ai_answered":
        raise HTTPException(status_code=409, detail=f"当前状态 ({ticket.status}) 不可发起 AI 转人工")

    settings = await get_settings_row(db)
    now = utcnow()
    mod = await db.get(ResponsibilityModule, ticket.module_id) if ticket.module_id else None
    if mod is not None:
        handler, receiver_role, next_action, route_detail = await _pick_module_handler(
            db, mod, settings, author_id=ticket.author_id
        )
    else:
        handler = await _pick_fallback_user(db, settings, exclude_ids={ticket.author_id})
        receiver_role = "duty" if handler.id == settings.duty_user_id else "escalation_final"
        next_action = "escalate_owner" if receiver_role == "duty" else "manual_reassign_only"
        route_detail = f"AI 未解决转人工，模块未知派给 {handler.name}"

    ticket.handler_id = handler.id
    ticket.status = "pending_accept"
    ticket.receiver_role = receiver_role
    ticket.next_action = next_action
    ticket.assigned_at = now
    ticket.due_at = now + timedelta(minutes=settings.escalate_minutes)
    ticket.last_activity_at = now
    ticket.version += 1

    if note.strip() or attachment_ids:
        seq = await _next_seq_no(db, ticket.id)
        msg = TicketMessage(
            ticket_id=ticket.id,
            seq_no=seq,
            author_id=actor.id,
            content=note.strip() or "补充截图，请人工同事协助排查。",
            is_human_answer=False,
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

    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=ticket.round_no,
            action="handoff_human",
            actor_id=actor.id,
            to_user_id=handler.id,
            receiver_role=receiver_role,
            detail=f"用户转人工：{route_detail}",
            created_at=now,
        )
    )
    await emit_event(
        db,
        ticket=ticket,
        event_type="ticket_assigned",
        recipient_id=handler.id,
        title=f"新工单 {ticket.id}：{ticket.title[:40]}",
        body=route_detail,
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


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

    text_val = content.strip()
    if not text_val and not attachment_ids:
        raise HTTPException(status_code=400, detail="消息内容不能为空")
    text_val = text_val or "补充截图"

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
            body=text_val[:120],
        )
    else:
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

        # Review #06: author follow-up in pending_confirm atomically reopens to in_progress & notifies handler!
        if actor.id == ticket.author_id and ticket.status == "pending_confirm":
            ticket.status = "in_progress"
            ticket.version += 1
            db.add(
                TicketAssignmentLog(
                    ticket_id=ticket.id,
                    round_no=ticket.round_no,
                    action="reopened",
                    actor_id=actor.id,
                    detail=f"提问者追问反馈未解决，回到处理中：{text_val[:80]}",
                    created_at=now,
                )
            )
            await emit_event(
                db,
                ticket=ticket,
                event_type=f"ticket_reopened_v{ticket.version}",
                recipient_id=ticket.handler_id,
                title=f"{ticket.id} 提问者追问反馈仍未解决",
                body=text_val[:120],
            )
        elif actor.id == ticket.author_id and ticket.handler_id:
            await emit_event(
                db,
                ticket=ticket,
                event_type=f"ticket_followup_{new_id()}",
                recipient_id=ticket.handler_id,
                title=f"{ticket.id} 提问者补充新信息",
                body=text_val[:120],
            )

    seq = await _next_seq_no(db, ticket.id)
    msg = TicketMessage(
        ticket_id=ticket.id,
        seq_no=seq,
        author_id=actor.id,
        content=text_val,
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
    if ticket.status not in {"pending_confirm", "ai_answered"}:
        raise HTTPException(
            status_code=409,
            detail=f"当前状态 ({ticket.status}) 不可确认解决，需先收到 AI 或正式人工答复",
        )

    now = utcnow()
    was_ai_answered = ticket.status == "ai_answered"
    ticket.status = "resolved"
    ticket.resolved_at = now
    ticket.last_activity_at = now
    ticket.version += 1

    # Only generate a QA draft for human-answered tickets (never copy screenshots)
    if not was_ai_answered:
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
                    .order_by(TicketMessage.seq_no, TicketMessage.created_at)
                )
            ).scalars().all()
            qa_body = "\n\n---\n\n".join(a.content for a in answers) if answers else ""
            qa_author_id = (
                answers[0].author_id
                if answers and answers[0].author_id
                else (ticket.handler_id or ticket.author_id)
            )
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
            detail=(
                "提问者确认 AI 回答已解决，闭环归档"
                if was_ai_answered
                else "提问者确认已解决，已生成问答草稿（不含原图，发布前请人工检查文字敏感信息）"
            ),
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
    attachment_ids: list[str] | None = None,
    expected_version: int | None = None,
) -> dict:
    """Reopen a ``pending_confirm`` ticket, binding any attached screenshots atomically (review #06)."""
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

    msg_text = note.strip() or ("问题还没有解决，请查看补充截图。" if attachment_ids else "问题还没有解决，请帮我继续排查。")
    seq = await _next_seq_no(db, ticket.id)
    msg = TicketMessage(
        ticket_id=ticket.id,
        seq_no=seq,
        author_id=actor.id,
        content=msg_text,
        is_human_answer=False,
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

    db.add(
        TicketAssignmentLog(
            ticket_id=ticket.id,
            round_no=ticket.round_no,
            action="reopened",
            actor_id=actor.id,
            detail=f"提问者反馈仍未解决，回到处理中：{msg_text[:80]}",
            created_at=now,
        )
    )
    await emit_event(
        db,
        ticket=ticket,
        event_type=f"ticket_reopened_v{ticket.version}",
        recipient_id=ticket.handler_id,
        title=f"{ticket.id} 提问者反馈仍未解决",
        body=msg_text[:120],
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def _assign_ticket_impl(
    db: AsyncSession,
    ticket_id: str,
    *,
    actor: User,
    module_id: str | None = None,
    target_user_ref: str | None = None,
    note: str = "",
    expected_version: int | None = None,
    require_pending_accept: bool = False,
) -> Ticket:
    """Validate EVERYTHING before mutating any column (review #05)."""
    ticket = await _get_ticket_for_update(db, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _check_expected_version(ticket, expected_version)
    if ticket.status == "resolved":
        raise HTTPException(status_code=409, detail="已解决工单不可改派")
    if require_pending_accept and ticket.status != "pending_accept":
        raise HTTPException(
            status_code=409,
            detail=f"批量改派仅支持待接单 (pending_accept) 工单，当前状态：{ticket.status}",
        )

    allowed = actor.is_admin or actor.id in {ticket.duty_user_id, ticket.handler_id}
    if not allowed:
        raise HTTPException(status_code=403, detail="仅管理员、值班人或当前处理人可指定责任田/改派")

    # Resolve & validate module BEFORE mutation
    mod: ResponsibilityModule | None = None
    if module_id is not None:
        mod = await db.get(ResponsibilityModule, module_id)
        if mod is None:
            raise HTTPException(status_code=404, detail=f"责任田模块不存在：{module_id}")
    elif ticket.module_id:
        mod = await db.get(ResponsibilityModule, ticket.module_id)

    settings = await get_settings_row(db)
    # Resolve & validate target handler BEFORE mutation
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

    # All validations passed — now apply mutations atomically!
    now = utcnow()
    await _cancel_pending_transfers(db, ticket.id, now)
    prev_handler = ticket.handler_id
    if module_id is not None:
        ticket.module_id = mod.id if mod else None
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
    return ticket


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
    ticket = await _assign_ticket_impl(
        db,
        ticket_id,
        actor=actor,
        module_id=module_id,
        target_user_ref=target_user_ref,
        note=note,
        expected_version=expected_version,
        require_pending_accept=False,
    )
    await db.commit()
    return await serialize_ticket(db, ticket, viewer=actor)


async def batch_assign_tickets(
    db: AsyncSession,
    *,
    admin: User,
    ticket_ids: list[str],
    items: list[dict] | None = None,
    module_id: str | None = None,
    target_user_ref: str | None = None,
    note: str = "",
) -> dict:
    """Batch assign using per-item savepoints so skipped tickets are 100% untouched (review #05)."""
    updated: list[dict] = []
    skipped: list[dict] = []

    work_items: list[tuple[str, int | None]] = (
        [(it["ticket_id"], it.get("expected_version")) for it in items]
        if items
        else [(tid, None) for tid in ticket_ids]
    )

    for tid, exp_ver in work_items:
        try:
            async with db.begin_nested():
                t = await _assign_ticket_impl(
                    db,
                    tid,
                    actor=admin,
                    module_id=module_id,
                    target_user_ref=target_user_ref,
                    note=note or "管理员批量手工分派",
                    expected_version=exp_ver,
                    require_pending_accept=True,
                )
            updated.append({"id": t.id, "handler_id": t.handler_id, "module_id": t.module_id, "version": t.version})
        except HTTPException as exc:
            skipped.append({"id": tid, "reason": exc.detail})
    await db.commit()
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
    ticket = await _get_ticket_for_update(db, ticket_id)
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
    action: str,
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
        raise HTTPException(status_code=409, detail=f"该交接请求已失效（状态：{trf.status}），无法执行 {action}")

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
