"""record activity during attempts

Revision ID: d52e9b1c6f37
Revises: c41d7e0a95b2
Create Date: 2026-12-13 23:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d52e9b1c6f37"
down_revision: str | Sequence[str] | None = "c41d7e0a95b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    for name in ("record_activity", "block_paste"):
        op.add_column(
            "exams",
            sa.Column(
                name, sa.Boolean(), server_default=sa.text("false"), nullable=False
            ),
        )
    op.create_table(
        "activity_events",
        sa.Column(
            "submission_id",
            sa.Uuid(as_uuid=False),
            sa.ForeignKey("submissions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column(
            "question_id",
            sa.Uuid(as_uuid=False),
            sa.ForeignKey("questions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('away', 'paste')", name="ck_activity_kind"),
        sa.CheckConstraint("amount >= 0", name="ck_activity_amount_nonnegative"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("activity_events")
    with op.batch_alter_table("exams") as batch:
        batch.drop_column("block_paste")
        batch.drop_column("record_activity")
