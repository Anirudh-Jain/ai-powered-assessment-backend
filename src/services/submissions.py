"""Exam attempts: deadlines, saving answers and submitting."""

import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.config import settings
from src.models import (
    ActivityEvent,
    Exam,
    Question,
    Submission,
    SubmissionAnswer,
    User,
)
from src.models.submission import (
    AWAY,
    FULL_SCREEN_EXIT,
    GRADED,
    GRADING,
    IN_PROGRESS,
    NO_FULL_SCREEN,
    PASTE,
)
from src.schemas.submissions import (
    ActivityIn,
    ActivityOut,
    AnswerIn,
    SubmissionDetail,
    SubmissionItem,
    SubmissionSummary,
)
from src.services.grading import grade_submission

MAX_ACTIVITY_EVENTS = 200
# Options that only make sense in their original order, such as "All of the above".
_FIXED_ORDER = re.compile(
    r"\b(above|below|both|neither|all of|none of|[a-d] (and|or|&) [a-d])\b",
    re.IGNORECASE,
)


def _as_utc(value: datetime) -> datetime:
    # SQLite, used in tests, returns naive datetimes.
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def deadline(submission: Submission) -> datetime:
    return _as_utc(submission.started_at) + timedelta(
        minutes=submission.exam.duration_minutes
    )


def is_expired(submission: Submission) -> bool:
    grace = timedelta(seconds=settings.SUBMIT_GRACE_SECONDS)
    return datetime.now(UTC) > deadline(submission) + grace


def lock_attempt(db: Session, submission: Submission) -> bool:
    """Lock the attempt until commit; return whether it can still be changed.

    Autosaves, submits and expiry checks can overlap, so each one locks the row
    and then reloads the parts another request may have changed.
    """
    db.execute(
        select(Submission.id).where(Submission.id == submission.id).with_for_update()
    )
    db.refresh(submission, ["status", "submitted_at", "answers"])
    return submission.status == IN_PROGRESS


def store_answers(submission: Submission, answers: list[AnswerIn]) -> None:
    question_ids = {question.id for question in submission.exam.questions}
    saved = {answer.question_id: answer for answer in submission.answers}
    for item in answers:
        if item.question_id not in question_ids:
            raise HTTPException(
                422, "An answer refers to a question not in this assessment"
            )
        if item.question_id not in saved:
            saved[item.question_id] = SubmissionAnswer(question_id=item.question_id)
            submission.answers.append(saved[item.question_id])
        saved[item.question_id].answer = item.answer


def _recorded_kinds(exam: Exam) -> set[str]:
    """The kinds of activity that participants were told about."""
    kinds = set()
    if exam.record_activity:
        kinds |= {AWAY, PASTE}
    if exam.full_screen:
        kinds |= {FULL_SCREEN_EXIT, NO_FULL_SCREEN}
    return kinds


def store_activity(submission: Submission, reports: list[ActivityIn]) -> None:
    """Keep what the browser reported, if this exam records it.

    An absence is reported once when it starts and again when it ends, so a known
    id updates its event.
    """
    kinds = _recorded_kinds(submission.exam)
    now = datetime.now(UTC)
    elapsed = max(0, int((now - _as_utc(submission.started_at)).total_seconds()))
    question_ids = {question.id for question in submission.exam.questions}
    saved = {event.id: event for event in submission.activity}
    for report in reports:
        if report.kind not in kinds:
            continue
        amount = report.amount if report.kind == PASTE else min(report.amount, elapsed)
        if report.id in saved:
            saved[report.id].amount = max(saved[report.id].amount, amount)
        elif len(saved) < MAX_ACTIVITY_EVENTS:
            known = report.question_id in question_ids
            saved[report.id] = ActivityEvent(
                id=report.id,
                kind=report.kind,
                amount=amount,
                question_id=report.question_id if known else None,
                recorded_at=now,
            )
            submission.activity.append(saved[report.id])


def submit(db: Session, submission: Submission, background: BackgroundTasks) -> None:
    """Close a locked attempt and queue grading."""
    answered = {answer.question_id for answer in submission.answers}
    for question in submission.exam.questions:
        if question.id not in answered:
            submission.answers.append(
                SubmissionAnswer(question_id=question.id, answer="")
            )
    submission.status = GRADING
    submission.submitted_at = min(datetime.now(UTC), deadline(submission))
    db.commit()
    background.add_task(grade_submission, submission.id)


def close_if_expired(
    db: Session, submission: Submission, background: BackgroundTasks
) -> None:
    """Submit the saved answers of an attempt whose time has run out."""
    if submission.status != IN_PROGRESS or not is_expired(submission):
        return
    if lock_attempt(db, submission):
        submit(db, submission, background)
    else:
        db.commit()


def total_marks(exam: Exam) -> int:
    return sum(question.marks for question in exam.questions)


def _summary_fields(submission: Submission) -> dict:
    exam = submission.exam
    total = total_marks(exam)
    score = (
        float(submission.final_score) if submission.final_score is not None else None
    )
    passed = None
    if score is not None:
        passed = score * 100 >= float(exam.pass_percentage) * total
    submitted_at = submission.submitted_at
    return {
        "id": submission.id,
        "exam_id": exam.id,
        "exam_title": exam.title,
        "student_name": submission.student.full_name,
        "student_email": submission.student.email,
        "status": submission.status,
        "started_at": _as_utc(submission.started_at),
        "submitted_at": _as_utc(submitted_at) if submitted_at else None,
        "final_score": score,
        "total_marks": total,
        "pass_percentage": float(exam.pass_percentage),
        "passed": passed,
    }


def to_summary(submission: Submission) -> SubmissionSummary:
    return SubmissionSummary(**_summary_fields(submission))


def _shuffled(submission: Submission, *key: str) -> str:
    """A sort key that looks random but is always the same for this attempt."""
    return sha256(":".join((submission.id, *key)).encode()).hexdigest()


def questions_in_order(submission: Submission) -> list[Question]:
    """The exam's questions from fewest to most marks, shuffled among equals.

    The shuffle depends only on the ids, so it differs between students but
    stays the same whenever an attempt is reopened, graded or reviewed.
    """

    def position(question: Question) -> tuple[int, str]:
        return question.marks, _shuffled(submission, question.id)

    return sorted(submission.exam.questions, key=position)


def options_in_order(submission: Submission, question: Question) -> list[str] | None:
    """Multiple-choice options, shuffled for each student unless order matters."""
    options = question.options
    if question.question_type == "true_false" or not options:
        return options
    if any(_FIXED_ORDER.search(option) for option in options):
        return options
    return sorted(
        options, key=lambda option: _shuffled(submission, question.id, option)
    )


def to_detail(submission: Submission, viewer: User) -> SubmissionDetail:
    show_grading = viewer.role == "teacher" or submission.status == GRADED
    answers = {answer.question_id: answer for answer in submission.answers}
    items = []
    for question in questions_in_order(submission):
        answer = answers.get(question.id)
        item = SubmissionItem(
            question_id=question.id,
            question_text=question.question_text,
            question_type=question.question_type,
            options=options_in_order(submission, question),
            marks=question.marks,
            answer=answer.answer if answer else "",
        )
        if show_grading:
            item.correct_answer = question.correct_answer
            if answer:
                item.marks_obtained = answer.marks_obtained
                item.feedback = answer.feedback
        items.append(item)

    remaining = None
    if submission.status == IN_PROGRESS:
        seconds = (deadline(submission) - datetime.now(UTC)).total_seconds()
        remaining = max(0, int(seconds))
    exam = submission.exam
    activity = None
    if viewer.role == "teacher" and _recorded_kinds(exam):
        activity = [ActivityOut.model_validate(event) for event in submission.activity]
    return SubmissionDetail(
        **_summary_fields(submission),
        seconds_remaining=remaining,
        record_activity=exam.record_activity,
        block_paste=exam.block_paste,
        full_screen=exam.full_screen,
        activity=activity,
        items=items,
    )
