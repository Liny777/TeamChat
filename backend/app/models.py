"""SQLAlchemy 2.0 ORM models with PGlite-verified constraints and partial indexes."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:16]
    return f"{prefix}{raw}" if prefix else raw


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    role_label: Mapped[str] = mapped_column(String(128), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_user_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    base_answers: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    base_manuals: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ResponsibilityGroup(Base):
    __tablename__ = "responsibility_groups"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    topics_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    color: Mapped[str] = mapped_column(String(32), default="#2867fc", nullable=False)
    sort_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    layer: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    modules: Mapped[list["ResponsibilityModule"]] = relationship(
        back_populates="group",
        order_by="ResponsibilityModule.id",
    )


class ResponsibilityModule(Base):
    __tablename__ = "responsibility_modules"
    __table_args__ = (
        CheckConstraint("owner_id <> backup_id", name="ck_module_owner_ne_backup"),
        UniqueConstraint("group_id", "title_key", name="uq_module_group_title"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    group_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("responsibility_groups.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    title_key: Mapped[str] = mapped_column(String(128), nullable=False)
    count_label: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    owner_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    backup_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    repo_mapping_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    group: Mapped[ResponsibilityGroup] = relationship(back_populates="modules")


class SystemSetting(Base):
    """Singleton operational config. Note: NO mutable point columns (review #6)."""

    __tablename__ = "system_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_settings_singleton"),
        CheckConstraint("overload_threshold >= 1", name="ck_settings_overload_pos"),
        CheckConstraint("escalate_minutes >= 1", name="ck_settings_escalate_pos"),
        CheckConstraint(
            "ai_degrade_mode IN ('auto', 'force_manual')",
            name="ck_settings_ai_degrade_mode",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    duty_user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    escalation_owner_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    escalation_backup_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    overload_threshold: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    escalate_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    ai_degrade_mode: Mapped[str] = mapped_column(String(32), default="auto", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("author_id", "client_request_id", name="uq_ticket_author_req"),
        CheckConstraint(
            "status IN ('pending_accept', 'in_progress', 'pending_confirm', 'resolved')",
            name="ck_ticket_status",
        ),
        CheckConstraint(
            "receiver_role IN ('primary', 'backup', 'duty', 'admin_triage', 'escalation_final')",
            name="ck_ticket_receiver_role",
        ),
        CheckConstraint(
            "routing_source IN ('user_selected', 'ai_classified', 'fallback_manual', 'admin_assigned', 'unknown_duty')",
            name="ck_ticket_routing_source",
        ),
        CheckConstraint(
            "ai_status IN ('none', 'pending', 'completed', 'failed', 'skipped', 'degraded')",
            name="ck_ticket_ai_status",
        ),
        Index(
            "idx_ticket_due",
            "due_at",
            sqlite_where=text("status = 'pending_accept'"),
            postgresql_where=text("status = 'pending_accept'"),
        ),
        Index(
            "idx_ticket_triage",
            "created_at",
            sqlite_where=text("module_id IS NULL AND status = 'pending_accept'"),
            postgresql_where=text("module_id IS NULL AND status = 'pending_accept'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    client_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    module_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("responsibility_modules.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    author_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    handler_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    duty_user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending_accept", nullable=False)
    receiver_role: Mapped[str] = mapped_column(String(32), default="primary", nullable=False)
    routing_source: Mapped[str] = mapped_column(String(32), default="ai_classified", nullable=False)
    next_action: Mapped[str] = mapped_column(String(64), default="escalate_backup", nullable=False)
    ai_status: Mapped[str] = mapped_column(String(32), default="none", nullable=False)
    round_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_seed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TicketHelper(Base):
    __tablename__ = "ticket_helpers"
    __table_args__ = (
        UniqueConstraint("ticket_id", "user_id", name="uq_ticket_helper"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("hlp_"))
    ticket_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    invited_by_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AIGeneration(Base):
    """Independent AI answer run so client disconnects never lose or duplicate tickets."""

    __tablename__ = "ai_generations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'completed', 'failed', 'skipped', 'superseded')",
            name="ck_ai_gen_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("aig_"))
    ticket_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    predicted_module_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confidence: Mapped[str] = mapped_column(String(32), default="none", nullable=False)
    answer_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    citations_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    sandbox_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TicketMessage(Base):
    __tablename__ = "ticket_messages"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("msg_"))
    ticket_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("users.id"), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_human_answer: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_ai: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ai_generation_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("ai_generations.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Attachment(Base):
    """Confidential screenshot staging & message binding (never enters drafts or AI RAG)."""

    __tablename__ = "attachments"
    __table_args__ = (
        Index(
            "idx_att_orphan",
            "expires_at",
            sqlite_where=text("message_id IS NULL"),
            postgresql_where=text("message_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("att_"))
    ticket_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=True
    )
    message_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("ticket_messages.id", ondelete="CASCADE"), nullable=True
    )
    uploader_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    filename: Mapped[str] = mapped_column(String(256), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TicketTransfer(Base):
    """Each handoff request carries its own ``id`` (transfer_id) to prevent stale accepts."""

    __tablename__ = "ticket_transfers"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'cancelled')",
            name="ck_transfer_status",
        ),
        Index(
            "uq_active_transfer",
            "ticket_id",
            unique=True,
            sqlite_where=text("status = 'pending'"),
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("trf_"))
    ticket_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    from_user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    to_user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TicketAssignmentLog(Base):
    __tablename__ = "ticket_assignment_logs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("log_"))
    ticket_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    round_no: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("users.id"), nullable=True)
    from_user_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("users.id"), nullable=True)
    to_user_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("users.id"), nullable=True)
    receiver_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class KnowledgeDoc(Base):
    """Manuals (Wiki links only) and sanitized Q&As derived from resolved tickets."""

    __tablename__ = "knowledge_docs"
    __table_args__ = (
        CheckConstraint("doc_type IN ('manual', 'qa')", name="ck_doc_type"),
        CheckConstraint(
            "doc_type <> 'manual' OR (wiki_key IS NOT NULL AND wiki_url IS NOT NULL)",
            name="ck_doc_manual_wiki_required",
        ),
        Index(
            "uq_wiki_key",
            "wiki_key",
            unique=True,
            sqlite_where=text("doc_type = 'manual'"),
            postgresql_where=text("doc_type = 'manual'"),
        ),
        Index(
            "uq_wiki_title",
            "module_id",
            "title_key",
            unique=True,
            sqlite_where=text("doc_type = 'manual'"),
            postgresql_where=text("doc_type = 'manual'"),
        ),
        Index(
            "uq_docs_source_ticket",
            "source_ticket_id",
            unique=True,
            sqlite_where=text("source_ticket_id IS NOT NULL"),
            postgresql_where=text("source_ticket_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    module_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("responsibility_modules.id"), nullable=True
    )
    doc_type: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    title_key: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    wiki_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    wiki_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    author_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    published_by_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("users.id"), nullable=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    first_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    doc_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source_ticket_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    source_acl_json: Mapped[str] = mapped_column(Text, default='{"scope": "public"}', nullable=False)
    permission_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_seed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class PointLedger(Base):
    """Append-only points ledger with DB-enforced uniqueness & type-score pairing."""

    __tablename__ = "point_ledger"
    __table_args__ = (
        CheckConstraint(
            "(ref_type = 'answer' AND score = 1) OR (ref_type = 'manual' AND score = 3)",
            name="ck_points",
        ),
        Index(
            "uq_answer",
            "ref_id",
            "user_id",
            unique=True,
            sqlite_where=text("ref_type = 'answer'"),
            postgresql_where=text("ref_type = 'answer'"),
        ),
        Index(
            "uq_manual",
            "ref_id",
            unique=True,
            sqlite_where=text("ref_type = 'manual'"),
            postgresql_where=text("ref_type = 'manual'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("pts_"))
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    ref_type: Mapped[str] = mapped_column(String(16), nullable=False)
    ref_id: Mapped[str] = mapped_column(String(64), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class OutboxEvent(Base):
    """Transactional outbox for reliable external notifications (review #3)."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint(
            "ticket_id",
            "round_no",
            "event_type",
            "recipient_id",
            name="uq_outbox_event_dedup",
        ),
        CheckConstraint(
            "status IN ('pending', 'sent', 'skipped', 'failed')",
            name="ck_outbox_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("obx_"))
    ticket_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    round_no: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Notification(Base):
    """In-app TODO/inbox notification committed atomically with ticket state."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "ticket_id",
            "round_no",
            "event_type",
            "recipient_id",
            name="uq_notification_dedup",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("ntf_"))
    ticket_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    round_no: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
