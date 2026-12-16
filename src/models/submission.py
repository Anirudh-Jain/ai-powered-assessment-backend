from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base

if TYPE_CHECKING:
    from src.models.exam import Exam
    from src.models.question import Question
    from src.models.user import User


IN_PROGRESS = "in_progress"
GRADING = "grading"
GRADED = "graded"
GRADING_FAILED = "grading_failed"

AWAY = "away"
PASTE = "paste"
FULL_SCREEN_EXIT = "full_screen_exit"
NO_FULL_SCREEN = "no_full_screen"  # the device does not support it


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = (
        CheckConstraint(
            "final_score IS NULL OR final_score >= 0",
            name="ck_submissions_score_nonnegative",
        ),
        CheckConstraint(
            "status IN ('in_progress', 'grading', 'graded', 'grading_failed')",
            name="ck_submissions_status",
        ),
        UniqueConstraint("student_id", "exam_id", name="uq_submissions_student_exam"),
    )

    id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    student_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    exam_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), ForeignKey("exams.id", ondelete="RESTRICT"), index=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    final_score: Mapped[float | None] = mapped_column(Numeric(7, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default=IN_PROGRESS)

    student: Mapped["User"] = relationship(back_populates="submissions")
    exam: Mapped["Exam"] = relationship(back_populates="submissions")
    answers: Mapped[list["SubmissionAnswer"]] = relationship(
        back_populates="submission",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    activity: Mapped[list["ActivityEvent"]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ActivityEvent.recorded_at",
    )


class SubmissionAnswer(Base):
    __tablename__ = "submission_answers"
    __table_args__ = (
        CheckConstraint(
            "marks_obtained IS NULL OR marks_obtained >= 0",
            name="ck_answers_marks_nonnegative",
        ),
        UniqueConstraint(
            "submission_id", "question_id", name="uq_answers_submission_question"
        ),
    )

    id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    submission_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("submissions.id", ondelete="CASCADE"),
        index=True,
    )
    question_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), ForeignKey("questions.id", ondelete="RESTRICT"), index=True
    )
    answer: Mapped[str] = mapped_column(Text)
    marks_obtained: Mapped[float | None] = mapped_column(Numeric(7, 2), nullable=True)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    graded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    submission: Mapped["Submission"] = relationship(back_populates="answers")
    question: Mapped["Question"] = relationship(back_populates="answers")


class ActivityEvent(Base):
    """Something that may be worth a look when reviewing an attempt.

    The participant's browser reports these, so they are hints and never proof.
    """

    __tablename__ = "activity_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('away', 'paste', 'full_screen_exit', 'no_full_screen')",
            name="ck_activity_kind",
        ),
        CheckConstraint("amount >= 0", name="ck_activity_amount_nonnegative"),
    )

    submission_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("submissions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # Chosen by the browser, so a repeated or updated report changes one row.
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    # Seconds away or out of full screen, or characters pasted.
    amount: Mapped[int] = mapped_column(Integer)
    question_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("questions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
