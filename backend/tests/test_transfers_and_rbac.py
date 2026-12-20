"""Tests for transfer versioning, strict answer state, RBAC, attachments, and sanitized drafts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Attachment, KnowledgeDoc
from app.workers.tasks import cleanup_orphan_attachments

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.mark.asyncio
async def test_t1_cancel_t2_prevents_stale_t1_accept(client: AsyncClient):
    # Create & accept ticket on 赵凯 (R6.1)
    r = await client.post(
        "/api/tickets",
        json={"title": "交接版本隔离测试", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "trf-ver"},
    )
    tid = r.json()["id"]
    acc = await client.post(
        f"/api/tickets/{tid}/accept",
        json={"expected_version": 1},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert acc.status_code == 200
    v = acc.json()["version"]

    # Create T1 -> 陈默
    t1_res = await client.post(
        f"/api/tickets/{tid}/transfers",
        json={"to_user_id": "陈默", "note": "T1", "expected_version": v},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert t1_res.status_code == 200
    t1_id = t1_res.json()["pending_transfer"]["id"]
    v = t1_res.json()["version"]

    # Cancel T1
    c_res = await client.post(
        f"/api/tickets/{tid}/transfers/{t1_id}/cancel",
        json={"expected_version": v},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert c_res.status_code == 200
    assert c_res.json()["pending_transfer"] is None
    v = c_res.json()["version"]

    # Create T2 -> 陈默
    t2_res = await client.post(
        f"/api/tickets/{tid}/transfers",
        json={"to_user_id": "陈默", "note": "T2", "expected_version": v},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert t2_res.status_code == 200
    t2_id = t2_res.json()["pending_transfer"]["id"]
    v_t2 = t2_res.json()["version"]
    assert t1_id != t2_id

    # Stale accept on T1 must fail with 409 and NOT affect T2
    stale = await client.post(
        f"/api/tickets/{tid}/transfers/{t1_id}/accept",
        json={"expected_version": v_t2},
        headers={"X-Demo-User": "u_chen"},
    )
    assert stale.status_code == 409

    detail = (await client.get(f"/api/tickets/{tid}", headers={"X-Demo-User": "u_chen"})).json()
    assert detail["handler_name"] == "赵凯"
    assert detail["pending_transfer"]["id"] == t2_id

    # Accepting T2 succeeds
    ok = await client.post(
        f"/api/tickets/{tid}/transfers/{t2_id}/accept",
        json={"expected_version": v_t2},
        headers={"X-Demo-User": "u_chen"},
    )
    assert ok.status_code == 200
    assert ok.json()["handler_name"] == "陈默"


@pytest.mark.asyncio
async def test_formal_answer_only_in_progress_and_cancels_pending_transfer(client: AsyncClient):
    r = await client.post(
        "/api/tickets",
        json={"title": "正式答复状态机校验", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "ans-state"},
    )
    tid = r.json()["id"]

    # Formal answer while pending_accept -> 409
    bad_ans = await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "未接单直接回答", "is_human_answer": True},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert bad_ans.status_code == 409

    # Accept -> in_progress
    acc = await client.post(
        f"/api/tickets/{tid}/accept",
        json={"expected_version": 1},
        headers={"X-Demo-User": "u_zhao"},
    )
    v = acc.json()["version"]

    # Start a pending transfer to 周宇
    trf = await client.post(
        f"/api/tickets/{tid}/transfers",
        json={"to_user_id": "周宇", "expected_version": v},
        headers={"X-Demo-User": "u_zhao"},
    )
    trf_id = trf.json()["pending_transfer"]["id"]
    v = trf.json()["version"]

    # Formal answer while in_progress succeeds and atomically cancels pending transfer
    ok_ans = await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "请检查环境筛选项", "is_human_answer": True, "expected_version": v},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert ok_ans.status_code == 200
    assert ok_ans.json()["status"] == "pending_confirm"
    assert ok_ans.json()["pending_transfer"] is None
    assert ok_ans.json()["points_awarded"] == 1

    # Accepting the now-cancelled transfer must fail 409
    late = await client.post(
        f"/api/tickets/{tid}/transfers/{trf_id}/accept",
        headers={"X-Demo-User": "u_zhou"},
    )
    assert late.status_code == 409

    # Formal answer while pending_confirm must fail 409
    bad_ans2 = await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "待确认期间再答复", "is_human_answer": True},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert bad_ans2.status_code == 409

    # Stale expected_version returns 409
    stale_resolve = await client.post(
        f"/api/tickets/{tid}/resolve",
        json={"expected_version": 1},
        headers={"X-Demo-User": "u_fang"},
    )
    assert stale_resolve.status_code == 409


@pytest.mark.asyncio
async def test_admin_only_endpoints_enforce_403(client: AsyncClient):
    r1 = await client.post(
        "/api/admin/domains",
        json={"group_title": "非法新增域", "title": "子模块", "owner_id": "陈默", "backup_id": "苏晓"},
        headers={"X-Demo-User": "u_chen"},
    )
    assert r1.status_code == 403

    r2 = await client.patch(
        "/api/admin/settings",
        json={"ai_degrade_mode": "force_manual"},
        headers={"X-Demo-User": "u_chen"},
    )
    assert r2.status_code == 403

    r3 = await client.post(
        "/api/admin/tickets/batch-assign",
        json={"ticket_ids": ["Q1026"], "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang"},
    )
    assert r3.status_code == 403


@pytest.mark.asyncio
async def test_attachment_magic_bytes_auth_gc_and_sanitized_draft(
    client: AsyncClient,
    db_session: AsyncSession,
):
    # Fake PNG rejected via Magic Bytes check
    bad = await client.post(
        "/api/attachments/stage",
        files={"file": ("fake.png", b"not-a-real-image", "image/png")},
        headers={"X-Demo-User": "u_fang"},
    )
    assert bad.status_code == 415

    # Valid PNG staged
    stg = await client.post(
        "/api/attachments/stage",
        files={"file": ("shot.png", TINY_PNG, "image/png")},
        headers={"X-Demo-User": "u_fang"},
    )
    assert stg.status_code == 201
    att_id = stg.json()["id"]

    # Bind to ticket in R6.1 (owner=赵凯, backup=陈默)
    r = await client.post(
        "/api/tickets",
        json={"title": "带截图工单测试", "module_id": "R6.1", "attachment_ids": [att_id]},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "att-ticket"},
    )
    assert r.status_code == 201
    tid = r.json()["id"]

    # Policy ①: asker, handler, backup, duty, admin CAN view; unrelated dev 李欣 CANNOT (403)
    for allowed_user in ("u_fang", "u_zhao", "u_chen", "u_lin"):
        resp = await client.get(f"/api/attachments/{att_id}", headers={"X-Demo-User": allowed_user})
        assert resp.status_code == 200, f"{allowed_user} should view screenshot"
        assert resp.headers["content-type"] == "image/png"
    denied = await client.get(f"/api/attachments/{att_id}", headers={"X-Demo-User": "u_li"})
    assert denied.status_code == 403

    # Also ensure ticket detail hides attachment URLs from unrelated viewer
    unrel_detail = (await client.get(f"/api/tickets/{tid}", headers={"X-Demo-User": "u_li"})).json()
    assert unrel_detail["messages"][0]["attachments"] == []

    # Accept -> answer -> resolve -> QA draft MUST NOT contain screenshot ID or URL
    await client.post(f"/api/tickets/{tid}/accept", headers={"X-Demo-User": "u_zhao"})
    await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "已修复配置问题", "is_human_answer": True},
        headers={"X-Demo-User": "u_zhao"},
    )
    res = await client.post(f"/api/tickets/{tid}/resolve", headers={"X-Demo-User": "u_fang"})
    draft_id = res.json()["qa_draft_id"]
    assert draft_id is not None

    draft = await db_session.get(KnowledgeDoc, draft_id)
    assert draft is not None
    assert draft.is_published is False
    assert att_id not in draft.body
    assert "/api/attachments/" not in draft.body

    # Orphan GC removes expired staging attachment
    orphan = await client.post(
        "/api/attachments/stage",
        files={"file": ("orphan.png", TINY_PNG, "image/png")},
        headers={"X-Demo-User": "u_fang"},
    )
    orphan_id = orphan.json()["id"]
    row = await db_session.get(Attachment, orphan_id)
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.commit()

    gc = await cleanup_orphan_attachments(db_session)
    assert orphan_id in gc["removed"]
