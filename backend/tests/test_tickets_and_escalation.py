"""Tests for idempotent creation, load split, escalation matrix, non-retroactive config, and outbox."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OutboxEvent, Ticket
from app.workers.tasks import process_outbox_batch, run_escalation_tick


@pytest.mark.asyncio
async def test_idempotent_ticket_creation(client: AsyncClient):
    headers = {"X-Demo-User": "u_fang", "Idempotency-Key": "req-idem-001"}
    payload = {"title": "桌面端 DSH 启动失败", "content": "点击图标无响应"}

    r1 = await client.post("/api/tickets", json=payload, headers=headers)
    r2 = await client.post("/api/tickets", json=payload, headers=headers)

    assert r1.status_code == 201
    assert r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
    assert r1.json()["module_id"] == "R3.1"
    assert r1.json()["routing_source"] == "ai_classified"


@pytest.mark.asyncio
async def test_load_split_routes_to_backup_at_threshold(client: AsyncClient):
    # R4.1 has owner=陆辰 (u_lu) and backup=沈嘉 (u_shen). Seed already has Q1026 (pending_accept) on 陆辰.
    created_handlers = []
    for i in range(3):
        r = await client.post(
            "/api/tickets",
            json={"title": f"R4.1 负载测试 {i}", "module_id": "R4.1"},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": f"load-{i}"},
        )
        assert r.status_code == 201
        created_handlers.append((r.json()["handler_name"], r.json()["receiver_role"]))

    # Q1026=1, load-0 -> 陆辰(2), load-1 -> 陆辰(3), load-2 -> threshold reached (3>=3) -> 沈嘉(backup)
    assert created_handlers[0] == ("陆辰", "primary")
    assert created_handlers[1] == ("陆辰", "primary")
    assert created_handlers[2] == ("沈嘉", "backup")


@pytest.mark.asyncio
async def test_self_assign_blocked_routes_to_backup(client: AsyncClient):
    # 陆辰 asks a question in his own module R4.1 -> must route to backup 沈嘉
    r = await client.post(
        "/api/tickets",
        json={"title": "我自己模块的疑问", "module_id": "R4.1"},
        headers={"X-Demo-User": "u_lu", "Idempotency-Key": "self-001"},
    )
    assert r.status_code == 201
    assert r.json()["handler_name"] == "沈嘉"
    assert r.json()["receiver_role"] == "backup"
    assert r.json()["next_action"] == "escalate_owner"


@pytest.mark.asyncio
async def test_full_escalation_matrix_and_no_infinite_loop(
    client: AsyncClient,
    db_session: AsyncSession,
):
    # 1. Create a primary ticket in R3.1 (owner=周宇, backup=苏晓)
    r_prim = await client.post(
        "/api/tickets",
        json={"title": "升级矩阵-主责首接", "module_id": "R3.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "esc-prim"},
    )
    tid_prim = r_prim.json()["id"]
    assert r_prim.json()["receiver_role"] == "primary"

    # 2. Create a direct-backup ticket (asked by owner 周宇 -> direct to backup 苏晓)
    r_back = await client.post(
        "/api/tickets",
        json={"title": "升级矩阵-直派备份", "module_id": "R3.1"},
        headers={"X-Demo-User": "u_zhou", "Idempotency-Key": "esc-back"},
    )
    tid_back = r_back.json()["id"]
    assert r_back.json()["receiver_role"] == "backup"

    # 3. Create an unknown-module duty ticket
    r_duty = await client.post(
        "/api/tickets",
        json={"title": "这里有一个完全无法分类的杂项问题", "ask_ai": False},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "esc-duty"},
    )
    tid_duty = r_duty.json()["id"]
    assert r_duty.json()["receiver_role"] == "duty"

    # 4. Create an in_progress ticket -> must NEVER auto-escalate
    r_prog = await client.post(
        "/api/tickets",
        json={"title": "已接单排查中不升级", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "esc-prog"},
    )
    tid_prog = r_prog.json()["id"]
    acc = await client.post(
        f"/api/tickets/{tid_prog}/accept",
        json={"expected_version": 1},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert acc.status_code == 200

    # Tick +35 min:
    future_1 = datetime.now(timezone.utc) + timedelta(minutes=35)
    res1 = await run_escalation_tick(db_session, now=future_1)
    assert res1["escalated"]

    t_prim = await db_session.get(Ticket, tid_prim)
    t_back = await db_session.get(Ticket, tid_back)
    t_duty = await db_session.get(Ticket, tid_duty)
    t_prog = await db_session.get(Ticket, tid_prog)
    assert t_prim.receiver_role == "backup" and t_prim.handler_id == "u_su"
    assert t_back.receiver_role == "escalation_final" and t_back.handler_id == "u_lin"
    assert t_duty.receiver_role == "escalation_final" and t_duty.handler_id == "u_lin"
    assert t_prog.status == "in_progress" and t_prog.handler_id == "u_zhao"

    # Tick +70 min: primary(now backup) -> escalation_final; previous escalation_final -> reminded only & due_at cleared
    future_2 = future_1 + timedelta(minutes=35)
    res2 = await run_escalation_tick(db_session, now=future_2)
    await db_session.refresh(t_prim)
    await db_session.refresh(t_back)
    assert t_prim.receiver_role == "escalation_final" and t_prim.handler_id == "u_lin"
    assert t_back.receiver_role == "escalation_final" and t_back.due_at is None
    assert tid_back in res2["reminded"]


@pytest.mark.asyncio
async def test_settings_change_is_non_retroactive(client: AsyncClient):
    r = await client.post(
        "/api/tickets",
        json={"title": "配置变更不追溯测试", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "non-retro"},
    )
    tid = r.json()["id"]
    orig_due = r.json()["due_at"]
    orig_duty = r.json()["duty_user_id"]

    # Admin updates duty & escalate_minutes
    upd = await client.patch(
        "/api/admin/settings",
        json={"duty_user_id": "周宇", "escalate_minutes": 10},
        headers={"X-Demo-User": "u_lin"},
    )
    assert upd.status_code == 200
    assert upd.json()["retroactive"] is False

    # Existing ticket retains original due_at & duty
    detail = (await client.get(f"/api/tickets/{tid}", headers={"X-Demo-User": "u_fang"})).json()
    assert detail["due_at"] == orig_due
    assert detail["duty_user_id"] == orig_duty

    # Newly created ticket uses updated settings
    r2 = await client.post(
        "/api/tickets",
        json={"title": "新工单使用新配置", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "new-cfg"},
    )
    assert r2.json()["duty_user_id"] == "u_zhou"


@pytest.mark.asyncio
async def test_outbox_skips_stale_round_events(
    client: AsyncClient,
    db_session: AsyncSession,
):
    r = await client.post(
        "/api/tickets",
        json={"title": "Outbox 过期轮次跳过测试", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "obx-001"},
    )
    tid = r.json()["id"]

    # Handler accepts ticket (now in_progress) before outbox worker sends round-1 assignment notice
    acc = await client.post(
        f"/api/tickets/{tid}/accept",
        json={"expected_version": 1},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert acc.status_code == 200

    delivered = []

    async def fake_sender(ev: OutboxEvent):
        delivered.append((ev.ticket_id, ev.round_no, ev.event_type))

    out = await process_outbox_batch(db_session, sender=fake_sender)
    # Round-1 ticket_assigned must be skipped because ticket is already in_progress
    ev_r1 = (
        await db_session.execute(
            select(OutboxEvent).where(
                OutboxEvent.ticket_id == tid,
                OutboxEvent.event_type == "ticket_assigned",
            )
        )
    ).scalar_one()
    assert ev_r1.status == "skipped"
    assert ev_r1.id in out["skipped"]
    assert (tid, 1, "ticket_assigned") not in delivered


@pytest.mark.asyncio
async def test_list_tickets_include_details_and_demo_reset(client: AsyncClient):
    r_create = await client.post(
        "/api/tickets",
        json={"title": "详情列表与重置测试", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "inc-det-001"},
    )
    assert r_create.status_code == 201
    tid = r_create.json()["id"]

    listing = await client.get(
        "/api/tickets?include_details=true",
        headers={"X-Demo-User": "u_lin"},
    )
    assert listing.status_code == 200
    item = next(t for t in listing.json()["items"] if t["id"] == tid)
    assert isinstance(item["messages"], list) and len(item["messages"]) >= 1
    assert isinstance(item["logs"], list) and len(item["logs"]) >= 1

    reset = await client.post("/api/demo/reset")
    assert reset.status_code == 200
    assert reset.json()["status"] == "ok"

    after = await client.get("/api/tickets", headers={"X-Demo-User": "u_lin"})
    assert after.status_code == 200
    assert all(t["id"] != tid for t in after.json()["items"])
    assert len(after.json()["items"]) == 6
