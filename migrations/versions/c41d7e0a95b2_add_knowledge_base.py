"""add the knowledge base

Revision ID: c41d7e0a95b2
Revises: 8f3b2c6d9a41
Create Date: 2026-12-13 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "c41d7e0a95b2"
down_revision: str | Sequence[str] | None = "8f3b2c6d9a41"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "sources",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('file', 'text', 'link')", name="ck_sources_kind"),
    )
    op.create_index(op.f("ix_sources_owner_id"), "sources", ["owner_id"])
    op.create_table(
        "passages",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column(
            "source_id",
            sa.Uuid(as_uuid=False),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("location", sa.String(200), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "embedding", Vector(768).with_variant(sa.JSON(), "sqlite"), nullable=True
        ),
        sa.UniqueConstraint(
            "source_id", "position", name="uq_passages_source_position"
        ),
    )
    op.add_column("questions", sa.Column("citation", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema. The vector extension stays, as others may use it."""
    with op.batch_alter_table("questions") as batch:
        batch.drop_column("citation")
    op.drop_table("passages")
    op.drop_index(op.f("ix_sources_owner_id"), table_name="sources")
    op.drop_table("sources")
