"""add attempts, publishing and demo workspaces

Revision ID: 8f3b2c6d9a41
Revises: 12c5bb381112
Create Date: 2026-12-13 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8f3b2c6d9a41"
down_revision: str | Sequence[str] | None = "12c5bb381112"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("workspace_id", sa.Uuid(as_uuid=False), nullable=True)
        )
    op.create_index(op.f("ix_users_workspace_id"), "users", ["workspace_id"])

    with op.batch_alter_table("exams") as batch:
        batch.add_column(
            sa.Column(
                "is_published",
                sa.Boolean(),
                server_default=sa.text("false"),
                nullable=False,
            )
        )
        batch.drop_constraint("ck_exams_questions_positive", type_="check")
        batch.drop_column("total_questions")

    # The old API never saved submissions, so any existing row was a finished one.
    op.execute("UPDATE submissions SET status = 'graded'")
    with op.batch_alter_table("submissions") as batch:
        batch.add_column(
            sa.Column(
                "started_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=False,
            )
        )
        batch.alter_column(
            "submitted_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=True,
            server_default=None,
        )
        batch.create_check_constraint(
            "ck_submissions_status",
            "status IN ('in_progress', 'grading', 'graded', 'grading_failed')",
        )
        batch.create_unique_constraint(
            "uq_submissions_student_exam", ["student_id", "exam_id"]
        )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "UPDATE submissions SET submitted_at = started_at WHERE submitted_at IS NULL"
    )
    with op.batch_alter_table("submissions") as batch:
        batch.drop_constraint("uq_submissions_student_exam", type_="unique")
        batch.drop_constraint("ck_submissions_status", type_="check")
        batch.alter_column(
            "submitted_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
        )
        batch.drop_column("started_at")

    with op.batch_alter_table("exams") as batch:
        batch.add_column(
            sa.Column(
                "total_questions", sa.Integer(), server_default="1", nullable=False
            )
        )
        batch.create_check_constraint(
            "ck_exams_questions_positive", "total_questions > 0"
        )
        batch.drop_column("is_published")
    with op.batch_alter_table("exams") as batch:
        batch.alter_column(
            "total_questions", existing_type=sa.Integer(), server_default=None
        )

    op.drop_index(op.f("ix_users_workspace_id"), table_name="users")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("workspace_id")
