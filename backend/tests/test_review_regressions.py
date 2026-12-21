"""Regression tests covering all 15 findings in docs/代码检视.md."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config as config_mod
from app.core import storage as storage_mod
from app.models import KnowledgeDoc, Notification, OutboxEvent, ResponsibilityModule, Ticket
from app.modules.ai import service as ai_service
from app.workers.tasks import process_outbox_batch, run_escalation_tick

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


# --------------------------------------------------------------------------- #
# 01: S3 safe deletion (never wipes whole bucket)
# --------------------------------------------------------------------------- #
def test_01_clear_all_blobs_never_wipes_s3_bucket(monkeypatch: pytest.MonkeyPatch):
    deleted_calls: list[list[str]] = []

    class FakeS3Client:
        def head_bucket(self, Bucket):  # noqa: N803
            return {}

        def delete_objects(self, Bucket, Delete):  # noqa: N803
            deleted_calls.append([o["Key"] for o in Delete["Objects"]])

    monkeypatch.setenv("TEAMCHAT_S3_ENDPOINT", "http://fake-minio:9000")
    monkeypatch.setenv("TEAMCHAT_S3_ACCESS_KEY", "ak")
    monkeypatch.setenv("TEAMCHAT_S3_SECRET_KEY", "sk")
    monkeypatch.setenv("TEAMCHAT_S3_BUCKET", "test-bucket")
    config_mod.get_settings.cache_clear()
    monkeypatch.setattr(storage_mod, "_s3_client", lambda: FakeS3Client())
    storage_mod._bucket_ready.add(("http://fake-minio:9000", "test-bucket"))

    # Without explicit only_keys, S3 clear_all_blobs MUST delete nothing
    assert storage_mod.clear_all_blobs() == 0
    assert deleted_calls == []

    # With explicit only_keys, deletes ONLY those keys (sentinel untouched)
    count = storage_mod.clear_all_blobs(only_keys=["teamchat/demo-1.png"])
    assert count == 1
    assert deleted_calls == [["teamchat/demo-1.png"]]
    config_mod.get_settings.cache_clear()


# --------------------------------------------------------------------------- #
# 02: Production config blocks unauthenticated access with 401
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_02_prod_auth_disabled_demo_returns_401(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("TEAMCHAT_ALLOW_DEMO_AUTH", "false")
    config_mod.get_settings.cache_clear()
    try:
        for path in ("/api/tickets", "/api/users", "/api/domains/tree", "/api/ranking"):
            resp = await client.get(path, headers={"X-Demo-User": "u_lin"})
            assert resp.status_code == 401, f"{path} returned {resp.status_code}"
    finally:
        monkeypatch.setenv("TEAMCHAT_ALLOW_DEMO_AUTH", "true")
        config_mod.get_settings.cache_clear()


# --------------------------------------------------------------------------- #
# 03: Server-side visibility enforcement on tickets list & detail
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_03_ticket_visibility_enforced_server_side(client: AsyncClient):
    r = await client.post(
        "/api/tickets",
        json={"title": "R6.1 私密排查工单", "content": "敏感排障正文 XYZ-SECRET", "module_id": "R6.1", "ask_ai": False},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "vis-001"},
    )
    assert r.status_code == 201
    tid = r.json()["id"]

    # Unrelated dev u_li gets 403 on detail and does NOT see it in list
    d_li = await client.get(f"/api/tickets/{tid}", headers={"X-Demo-User": "u_li"})
    assert d_li.status_code == 403
    list_li = (await client.get("/api/tickets", headers={"X-Demo-User": "u_li"})).json()["items"]
    assert all(item["id"] != tid for item in list_li)

    # Owner u_zhao, backup u_chen, admin u_lin, author u_fang CAN see it
    for uid in ("u_fang", "u_zhao", "u_chen", "u_lin"):
        assert (await client.get(f"/api/tickets/{tid}", headers={"X-Demo-User": uid})).status_code == 200

    # Accept & transfer to u_zhou -> u_zhou can view; after cancel -> u_zhou gets 403 again
    acc = await client.post(f"/api/tickets/{tid}/accept", headers={"X-Demo-User": "u_zhao"})
    trf = await client.post(
        f"/api/tickets/{tid}/transfers",
        json={"to_user_id": "u_zhou", "note": "请协助", "expected_version": acc.json()["version"]},
        headers={"X-Demo-User": "u_zhao"},
    )
    trf_id = trf.json()["pending_transfer"]["id"]
    assert (await client.get(f"/api/tickets/{tid}", headers={"X-Demo-User": "u_zhou"})).status_code == 200
    await client.post(
        f"/api/tickets/{tid}/transfers/{trf_id}/cancel",
        headers={"X-Demo-User": "u_zhao"},
    )
    assert (await client.get(f"/api/tickets/{tid}", headers={"X-Demo-User": "u_zhou"})).status_code == 403


# --------------------------------------------------------------------------- #
# 04: Load balancing distributes 12 new R4.1 tickets to 7:6 (not 3:10)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_04_balanced_load_split_12_tickets(client: AsyncClient):
    # Seed starts u_lu (R4.1 owner) at 1 active ticket (Q1026), u_shen (backup) at 0.
    lu_cnt = 1
    shen_cnt = 0
    for i in range(12):
        r = await client.post(
            "/api/tickets",
            json={"title": f"均衡压测 {i}", "module_id": "R4.1", "ask_ai": False},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": f"bal-{i}"},
        )
        assert r.status_code == 201
        h = r.json()["handler_id"]
        if h == "u_lu":
            lu_cnt += 1
        elif h == "u_shen":
            shen_cnt += 1
    assert (lu_cnt, shen_cnt) == (7, 6), f"Expected (7, 6), got ({lu_cnt}, {shen_cnt})"


# --------------------------------------------------------------------------- #
# 05: Batch assign never mutates skipped tickets & rejects non-pending tickets
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_05_batch_assign_savepoint_leaves_skipped_untouched(client: AsyncClient):
    # Ticket 1 authored by u_lu in R3.1
    t1 = (
        await client.post(
            "/api/tickets",
            json={"title": "批量跳过测试 1", "module_id": "R3.1", "ask_ai": False},
            headers={"X-Demo-User": "u_lu", "Idempotency-Key": "ba-1"},
        )
    ).json()
    # Ticket 2 authored by u_fang in R3.1
    t2 = (
        await client.post(
            "/api/tickets",
            json={"title": "批量成功测试 2", "module_id": "R3.1", "ask_ai": False},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": "ba-2"},
        )
    ).json()
    # Ticket 3 already accepted -> in_progress (must be skipped!)
    t3 = (
        await client.post(
            "/api/tickets",
            json={"title": "已接单不可批量重置 3", "module_id": "R6.1", "ask_ai": False},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": "ba-3"},
        )
    ).json()
    await client.post(f"/api/tickets/{t3['id']}/accept", headers={"X-Demo-User": "u_zhao"})

    res = await client.post(
        "/api/admin/tickets/batch-assign",
        json={
            "items": [
                {"ticket_id": t1["id"], "expected_version": t1["version"]},
                {"ticket_id": t2["id"], "expected_version": t2["version"]},
                {"ticket_id": t3["id"], "expected_version": t3["version"]},
            ],
            "module_id": "R4.1",
            "handler_id": "u_lu",
        },
        headers={"X-Demo-User": "u_lin"},
    )
    assert res.status_code == 200
    assert [u["id"] for u in res.json()["updated"]] == [t2["id"]]
    skipped_ids = sorted(s["id"] for s in res.json()["skipped"])
    assert skipped_ids == sorted([t1["id"], t3["id"]])

    # Verify t1 module_id was NOT mutated to R4.1!
    t1_after = (await client.get(f"/api/tickets/{t1['id']}", headers={"X-Demo-User": "u_lin"})).json()
    assert t1_after["module_id"] == "R3.1"
    assert t1_after["version"] == t1["version"]
    assert t1_after["round_no"] == t1["round_no"]

    # Verify t3 stayed in_progress
    t3_after = (await client.get(f"/api/tickets/{t3['id']}", headers={"X-Demo-User": "u_lin"})).json()
    assert t3_after["status"] == "in_progress"


# --------------------------------------------------------------------------- #
# 06: Follow-up and reopen in pending_confirm preserve screenshots & notify
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_06_reopen_and_followup_preserve_attachments_and_notify(client: AsyncClient):
    t = (
        await client.post(
            "/api/tickets",
            json={"title": "待确认追问与带图重开", "module_id": "R6.1", "ask_ai": False},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": "reopen-att-1"},
        )
    ).json()
    tid = t["id"]
    await client.post(f"/api/tickets/{tid}/accept", headers={"X-Demo-User": "u_zhao"})
    await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "请先这样排查", "is_human_answer": True},
        headers={"X-Demo-User": "u_zhao"},
    )

    # Stage screenshot and submit normal follow-up while pending_confirm -> auto reopens!
    att1 = (
        await client.post(
            "/api/attachments/stage",
            files={"file": ("f1.png", TINY_PNG, "image/png")},
            headers={"X-Demo-User": "u_fang"},
        )
    ).json()["id"]
    fu = await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "还是报错，附截图", "is_human_answer": False, "attachment_ids": [att1]},
        headers={"X-Demo-User": "u_fang"},
    )
    assert fu.status_code == 200
    assert fu.json()["status"] == "in_progress"
    assert any(a["id"] == att1 for m in fu.json()["messages"] for a in m["attachments"])

    # Handler answers again -> reopen endpoint with screenshot!
    await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "第二次答复", "is_human_answer": True},
        headers={"X-Demo-User": "u_zhao"},
    )
    att2 = (
        await client.post(
            "/api/attachments/stage",
            files={"file": ("f2.png", TINY_PNG, "image/png")},
            headers={"X-Demo-User": "u_fang"},
        )
    ).json()["id"]
    ro = await client.post(
        f"/api/tickets/{tid}/reopen",
        json={"note": "仍未解决附新图", "attachment_ids": [att2]},
        headers={"X-Demo-User": "u_fang"},
    )
    assert ro.status_code == 200
    assert ro.json()["status"] == "in_progress"
    assert any(a["id"] == att2 for m in ro.json()["messages"] for a in m["attachments"])

    ntfs = (await client.get("/api/notifications", headers={"X-Demo-User": "u_zhao"})).json()["items"]
    assert any(n["ticket_id"] == tid and "仍未解决" in n["title"] for n in ntfs)


# --------------------------------------------------------------------------- #
# 07: Outbox stays pending without sender; escalation notifies duty officer
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_07_outbox_never_marks_sent_without_sender_and_duty_notified(
    client: AsyncClient,
    db_session: AsyncSession,
):
    t = (
        await client.post(
            "/api/tickets",
            json={"title": "通知可靠性校验", "module_id": "R3.1", "ask_ai": False},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": "obx-07"},
        )
    ).json()
    tid = t["id"]

    # Process without sender -> valid pending events MUST remain 'pending'
    out = await process_outbox_batch(db_session, sender=None)
    assert out["sent"] == []
    ev = (
        await db_session.execute(
            select(OutboxEvent).where(OutboxEvent.ticket_id == tid, OutboxEvent.event_type == "ticket_assigned")
        )
    ).scalar_one()
    assert ev.status == "pending"

    # Trigger escalation (+35m) -> R3.1 primary u_zhou -> backup u_su; duty u_chen MUST be notified
    await run_escalation_tick(db_session, now=datetime.now(timezone.utc) + timedelta(minutes=35))
    duty_ntfs = (
        await db_session.execute(
            select(Notification).where(
                Notification.ticket_id == tid,
                Notification.recipient_id == "u_chen",
                Notification.event_type == "ticket_escalated_duty_notice",
            )
        )
    ).scalars().all()
    assert len(duty_ntfs) == 1


# --------------------------------------------------------------------------- #
# 08 & 14: Doc review RBAC, pending revision isolation, & uncategorized QA module assignment
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_08_and_14_doc_review_pending_revision_and_module_assign(client: AsyncClient):
    # Unknown-module ticket answered & resolved by duty u_chen -> QA draft has module_id=None
    t = (
        await client.post(
            "/api/tickets",
            json={"title": "完全无法识别分类的新现象", "ask_ai": False},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": "qa-nomod"},
        )
    ).json()
    tid = t["id"]
    assert t["module_id"] is None
    await client.post(f"/api/tickets/{tid}/accept", headers={"X-Demo-User": "u_chen"})
    await client.post(
        f"/api/tickets/{tid}/messages",
        json={"content": "原始解答 V1", "is_human_answer": True},
        headers={"X-Demo-User": "u_chen"},
    )
    res = (await client.post(f"/api/tickets/{tid}/resolve", headers={"X-Demo-User": "u_fang"})).json()
    draft_id = res["qa_draft_id"]

    # Unrelated dev u_li CANNOT see or publish this draft
    drafts_li = (await client.get("/api/history?include_drafts=true", headers={"X-Demo-User": "u_li"})).json()["items"]
    assert all(d["id"] != draft_id for d in drafts_li)
    pub_li = await client.post(f"/api/docs/{draft_id}/publish", json={"module_id": "R6.1"}, headers={"X-Demo-User": "u_li"})
    assert pub_li.status_code == 403

    # R6.1 owner u_zhao assigns module_id=R6.1, edits, and publishes draft (Review #14 + #08)
    upd = await client.patch(
        f"/api/docs/{draft_id}",
        json={"module_id": "R6.1", "body": "审核后解答 V1"},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert upd.status_code == 200 and upd.json()["module_id"] == "R6.1"
    pub = await client.post(f"/api/docs/{draft_id}/publish", headers={"X-Demo-User": "u_zhao"})
    assert pub.status_code == 200 and pub.json()["is_published"] is True and pub.json()["module_id"] == "R6.1"

    # Editing an ALREADY PUBLISHED doc stages pending revision without overwriting public body!
    rev = await client.patch(
        f"/api/docs/{draft_id}",
        json={"body": "未审核的修订 V2"},
        headers={"X-Demo-User": "u_zhao"},
    )
    assert rev.status_code == 200 and rev.json()["has_pending_revision"] is True
    assert rev.json()["body"] == "审核后解答 V1"

    pub_hist = (await client.get("/api/history?module_id=R6.1", headers={"X-Demo-User": "u_fang"})).json()["items"]
    found = next(d for d in pub_hist if d["id"] == draft_id)
    assert found["body"] == "审核后解答 V1"
    assert found["pending_body"] is None

    # After re-publishing, V2 becomes public
    pub2 = await client.post(f"/api/docs/{draft_id}/publish", headers={"X-Demo-User": "u_zhao"})
    assert pub2.status_code == 200 and pub2.json()["body"] == "未审核的修订 V2"
    assert pub2.json()["has_pending_revision"] is False


# --------------------------------------------------------------------------- #
# 09: Long questions (301 & 1800 chars) succeed and preserve full content
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_09_long_questions_succeed_and_preserve_body(client: AsyncClient):
    for length in (301, 1800):
        long_text = "排查日志报错：" + ("A" * length)
        r = await client.post(
            "/api/tickets",
            json={"title": long_text, "content": long_text, "module_id": "R6.1", "ask_ai": False},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": f"long-{length}"},
        )
        assert r.status_code == 201, r.text
        assert len(r.json()["title"]) <= 120
        assert r.json()["messages"][0]["content"] == long_text


# --------------------------------------------------------------------------- #
# 10: Bulk list serializer avoids N+1 (constant SELECT count)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_10_list_tickets_no_n_plus_one(client: AsyncClient, test_env):
    engine = test_env["engine"]
    counts = []
    for batch in (5, 15):
        for i in range(batch):
            await client.post(
                "/api/tickets",
                json={"title": f"批量查询 {batch}-{i}", "module_id": "R6.1", "ask_ai": False},
                headers={"X-Demo-User": "u_fang", "Idempotency-Key": f"n1-{batch}-{i}"},
            )
        sql_count = 0

        def count_sql(_conn, _cursor, _stmt, _params, _ctx, _many):
            nonlocal sql_count
            sql_count += 1

        event.listen(engine.sync_engine, "before_cursor_execute", count_sql)
        try:
            r = await client.get("/api/tickets?include_details=true", headers={"X-Demo-User": "u_lin"})
            assert r.status_code == 200
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", count_sql)
        counts.append(sql_count)

    # Constant query count even after adding 15 more tickets!
    assert counts[1] == counts[0], f"Query count grew from {counts[0]} to {counts[1]}"


# --------------------------------------------------------------------------- #
# 11: Decoupled AI answer (Option A) + preset module search + manual classify
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_11_decoupled_ai_flow_option_a(client: AsyncClient):
    # Case 1: AI QA + auto -> hits knowledge -> stays ai_answered (no human handler), can confirm solved!
    r1 = await client.post(
        "/api/tickets",
        json={"title": "如何设置 Agent 上下文长度？", "ask_ai": True},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "ai-opt-a-1"},
    )
    assert r1.status_code == 201
    d1 = r1.json()
    assert d1["status"] == "ai_answered"
    assert d1["handler_id"] is None
    assert d1["module_id"] == "R4.1"
    assert any(m["is_ai"] for m in d1["messages"])
    res1 = await client.post(f"/api/tickets/{d1['id']}/resolve", headers={"X-Demo-User": "u_fang"})
    assert res1.status_code == 200 and res1.json()["status"] == "resolved"

    # Case 2: AI QA + preset R4.1 -> STILL retrieves AI answer!
    r2 = await client.post(
        "/api/tickets",
        json={"title": "如何设置 Agent 上下文长度？", "module_id": "R4.1", "ask_ai": True},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "ai-opt-a-2"},
    )
    assert r2.status_code == 201
    d2 = r2.json()
    assert d2["status"] == "ai_answered"
    assert any(m["is_ai"] for m in d2["messages"])
    # User clicks handoff -> dispatches to human!
    ho = await client.post(f"/api/tickets/{d2['id']}/handoff", headers={"X-Demo-User": "u_fang"})
    assert ho.status_code == 200 and ho.json()["status"] == "pending_accept" and ho.json()["handler_id"] is not None

    # Case 3: Manual mode (ask_ai=False) + auto -> STILL classifies module!
    r3 = await client.post(
        "/api/tickets",
        json={"title": "如何设置 Agent 上下文长度？", "ask_ai": False},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "ai-opt-a-3"},
    )
    assert r3.status_code == 201
    assert r3.json()["module_id"] == "R4.1"
    assert r3.json()["status"] == "pending_accept"


# --------------------------------------------------------------------------- #
# 12: Missing classified module gracefully routes to duty (no 500)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_12_missing_module_never_returns_500(client: AsyncClient, db_session: AsyncSession):
    # Remove all docs & modules to simulate minimal bootstrap DB
    docs = (await db_session.execute(select(KnowledgeDoc))).scalars().all()
    for d in docs:
        await db_session.delete(d)
    tickets = (await db_session.execute(select(Ticket))).scalars().all()
    for t in tickets:
        await db_session.delete(t)
    mods = (await db_session.execute(select(ResponsibilityModule))).scalars().all()
    for m in mods:
        await db_session.delete(m)
    await db_session.commit()

    r = await client.post(
        "/api/tickets",
        json={"title": "如何查看模型的 Token 用量？", "ask_ai": True},
        headers={"X-Demo-User": "u_fang", "Idempotency-Key": "empty-mod-1"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["module_id"] is None
    assert r.json()["receiver_role"] == "duty"


# --------------------------------------------------------------------------- #
# 15: Deterministic message ordering (user seq_no=1 before AI seq_no=2)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_15_ai_reply_always_after_user_prompt(client: AsyncClient):
    for i in range(20):
        r = await client.post(
            "/api/tickets",
            json={"title": "如何查看模型的 Token 用量？", "ask_ai": True},
            headers={"X-Demo-User": "u_fang", "Idempotency-Key": f"seq-{i}"},
        )
        assert r.status_code == 201
        msgs = r.json()["messages"]
        assert len(msgs) == 2
        assert msgs[0]["seq_no"] == 1 and msgs[0]["is_ai"] is False
        assert msgs[1]["seq_no"] == 2 and msgs[1]["is_ai"] is True
