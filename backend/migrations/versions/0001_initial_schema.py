"""Initial TeamChat v2 schema migration (PostgreSQL 16 & SQLite compatible).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-20
"""
from __future__ import annotations

from alembic import op
from app.core.database import Base, ensure_postgres_extensions_and_sequences_sync
from app import models  # noqa: F401

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    ensure_postgres_extensions_and_sequences_sync(bind)
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
