"""Tests for Wiki dedup, immutable author +3, DB constraints, multi-answer +1, and AI outage fallback."""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PointLedger
from app.modules.ai import service as ai_service


@pytest.mark.asyncio
async def test_wiki_dedup_and_immutable_author_scoring(client: AsyncClient):
    # 周宇 creates a manual (Wiki link only)
    c = await client.post(
        "/api/docs",
        json={
            "module_id": "R3.1",
            "title": "DSH 自动更新排查指南",
            "doc_type": "manual",
            "wiki_url": "https://wiki.openops.internal/pages/viewpage.action?pageId=998877&utm_source=chat",
        },
        headers={"X-Demo-User": "u_zhou"},
    )
    assert c.status_code == 201
    doc_id = c.json()["id"]
    assert c.json()["author_name"] == "周宇"

    # Duplicate wiki_key (same pageId, different title) rejected 409
    dup_url = await client.post(
        "/api/docs",
        json={
            "module_id": "R3.1",
            "title": "另一个标题但同页面 ID",
            "doc_type": "manual",
            "wiki_url": "https://wiki.openops.internal/pages/viewpage.action?pageId=998877",
        },
        headers={"X-Demo-User": "u_su"},
    )
    assert dup_url.status_code == 409

    # Duplicate title in same module rejected 409
    dup_title = await client.post(
        "/api/docs",
        json={
            "module_id": "R3.1",
            "title": "dsh 自动更新排查指南",
            "doc_type": "manual",
            "wiki_url": "https://wiki.openops.internal/docs/different-url",
        },
        headers={"X-Demo-User": "u_su"},
    )
    assert dup_title.status_code == 409

    # Admin 林知远 publishes 周宇's manual -> +3 goes to immutable author 周宇 (u_zhou), NOT 林知远!
    p1 = await client.post(f"/api/docs/{doc_id}/publish", headers={"X-Demo-User": "u_lin"})
    assert p1.status_code == 200
    assert p1.json()["points_awarded"] == 3
    assert p1.json()["points_recipient_id"] == "u_zhou"
    assert p1.json()["published_by_name"] == "林知远"

    # Re-publish awards 0
    p2 = await client.post(f"/api/docs/{doc_id}/publish", headers={"X-Demo-User": "u_lin"})
    assert p2.status_code == 200
    assert p2.json()["points_awarded"] == 0


@pytest.mark.asyncio
async def test_db_enforces_ck_points_and_uq_manual(db_session: AsyncSession):
    # Invalid ref_type/score pairing (answer with score=3) rejected by CHECK constraint
    db_session.add(
        PointLedger(
            user_id="u_chen",
            ref_type="answer",
            ref_id="Q9999",
            score=3,
            reason="invalid score test",
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Two accounts awarded +3 for same manual D120 -> second rejected by uq_manual
    db_session.add(
        PointLedger(
            user_id="u_chen",
            ref_type="manual",
            ref_id="D120",
            score=3,
            reason="first award",
        )
    )
    await db_session.commit()

    db_session.add(
        PointLedger(
            user_id="u_su",
            ref_type="manual",
            ref_id="D120",
            score=3,
            reason="duplicate manual award",
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_two_answerers_each_get_one_point_and_qa_publish_zero(client: AsyncClient):
    r = await client.post(
        "/api/tickets",
        json={"title": "多人协查计分测试", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "multi-ans"},
    )
    tid = r.json()["id"]
    await client.post(f"/api/tickets/{tid}/accept", headers={"X-Demo-User": "u_zhao"})

    # Invite helper 陈默
    await client.post(
        f"/api/tickets/{tid}/helpers",
        json={"user_id": "陈默"},
        headers={"X-Demo-User": "u_zhao"},
    )

    # First answerer 赵凯 -> +1
    a1 = await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "初步排查结论", "is_human_answer": True},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert a1.json()["points_awarded"] == 1

    # User reopens -> back to in_progress
    ro = await client.post(
        f"/api/tickets/{tid}/reopen",
        json={"note": "还需要补充命令"},
        headers={"X-Demo-User": "u_fang"},
    )
    assert ro.json()["status"] == "in_progress"

    # Second answerer (helper 陈默) -> +1
    a2 = await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "补充日志检索命令", "is_human_answer": True},
        headers={"X-Demo-User": "u_chen"},
    )
    assert a2.json()["points_awarded"] == 1

    # Same person re-answering after reopen -> 0 extra points
    await client.post(f"/api/tickets/{tid}/reopen", headers={"X-Demo-User": "u_fang"})
    a3 = await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "再次补充说明", "is_human_answer": True},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert a3.json()["points_awarded"] == 0

    # Resolve -> auto QA draft -> publish QA awards 0 points
    res = await client.post(f"/api/tickets/{tid}/resolve", headers={"X-Demo-User": "u_fang"})
    draft_id = res.json()["qa_draft_id"]
    pub = await client.post(f"/api/docs/{draft_id}/publish", headers={"X-Demo-User": "u_zhao"})
    assert pub.status_code == 200
    assert pub.json()["points_awarded"] == 0


@pytest.mark.asyncio
async def test_ai_outage_circuit_breaker_and_admin_batch_assign(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    ai_service.circuit_breaker.reset()

    async def boom(_q: str):
        raise RuntimeError("LLM gateway 503 timeout")

    monkeypatch.setattr(ai_service, "_simulate_model_call", boom)

    # 3 consecutive failures trip the 60s circuit breaker; each routes 0s to admin_triage
    triage_ids = []
    for i in range(3):
        r = await client.post(
            "/api/tickets",
            json={"title": f"AI 故障降级测试 {i}"},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": f"ai-down-{i}"},
        )
        assert r.status_code == 201
        data = r.json()
        assert data["module_id"] is None
        assert data["routing_source"] == "fallback_manual"
        assert data["receiver_role"] == "admin_triage"
        assert data["ai_status"] == "degraded"
        assert data["handler_name"] == "林知远"
        triage_ids.append(data["id"])

    assert ai_service.circuit_breaker.is_open() is True

    # Duty officer (陈默) received degraded fallback notification
    ntfs = (await client.get("/api/notifications", headers={"X-Demo-User": "u_chen"})).json()["items"]
    assert any(n["event_type"] == "admin_triage_duty_notice" and n["ticket_id"] == triage_ids[0] for n in ntfs)

    # User-selected module still bypasses AI classifier circuit breaker cleanly and routes to R6.1 owner
    bypass = await client.post(
        "/api/tickets",
        json={"title": "自选模块绕过 AI", "module_id": "R6.1"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "ai-bypass"},
    )
    assert bypass.status_code == 201
    assert bypass.json()["routing_source"] == "user_selected"
    assert bypass.json()["ai_status"] == "completed"
    assert bypass.json()["handler_name"] == "赵凯"

    # Admin batch-assigns the 3 fallback tickets to R8.1
    batch = await client.post(
        "/api/admin/tickets/batch-assign",
        json={"ticket_ids": triage_ids, "module_id": "R8.1"},
        headers={"X-Demo-User": "u_lin"},
    )
    assert batch.status_code == 200
    assert len(batch.json()["updated"]) == 3
    assert batch.json()["skipped"] == []

    # Toggle force_manual mode -> unselected ticket goes directly to admin_triage even if AI works
    ai_service.circuit_breaker.reset()
    upd = await client.patch(
        "/api/admin/settings",
        json={"ai_degrade_mode": "force_manual"},
        headers={"X-Demo-User": "u_lin"},
    )
    assert upd.status_code == 200
    fm = await client.post(
        "/api/tickets",
        json={"title": "强制手工模式下提问 DSH 启动失败"},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "force-man-1"},
    )
    assert fm.status_code == 201
    assert fm.json()["routing_source"] == "fallback_manual"
    assert fm.json()["receiver_role"] == "admin_triage"
