"""ask for full screen during attempts

Revision ID: e7a3c5d1f820
Revises: d52e9b1c6f37
Create Date: 2026-12-14 00:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7a3c5d1f820"
down_revision: str | Sequence[str] | None = "d52e9b1c6f37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = "kind IN ('away', 'paste')"
NEW_KINDS = "kind IN ('away', 'paste', 'full_screen_exit', 'no_full_screen')"


def _change_kinds(kinds: str, old_length: int, new_length: int) -> None:
    with op.batch_alter_table("activity_events") as batch:
        batch.drop_constraint("ck_activity_kind", type_="check")
        batch.alter_column(
            "kind",
            existing_type=sa.String(old_length),
            type_=sa.String(new_length),
            existing_nullable=False,
        )
        batch.create_check_constraint("ck_activity_kind", kinds)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "exams",
        sa.Column(
            "full_screen", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    _change_kinds(NEW_KINDS, 10, 20)


def downgrade() -> None:
    """Downgrade schema. Full-screen events are lost."""
    op.execute(
        "DELETE FROM activity_events "
        "WHERE kind IN ('full_screen_exit', 'no_full_screen')"
    )
    _change_kinds(OLD_KINDS, 20, 10)
    with op.batch_alter_table("exams") as batch:
        batch.drop_column("full_screen")
