from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from src.api.deps import CurrentUser, DbSession, Student, Teacher
from src.api.routers.exams import get_visible_exam
from src.models import Exam, Submission, User
from src.models.submission import GRADING, GRADING_FAILED, IN_PROGRESS
from src.schemas.common import Id
from src.schemas.submissions import (
    AnswersIn,
    MarksOverride,
    SubmissionDetail,
    SubmissionSummary,
)
from src.services import submissions as service
from src.services.grading import finish_if_fully_graded, grade_submission

router = APIRouter(tags=["submissions"])


def _visible_submissions(user: User):
    query = select(Submission).options(
        joinedload(Submission.exam).selectinload(Exam.questions),
        joinedload(Submission.student),
        selectinload(Submission.answers),
    )
    if user.role == "teacher":
        return query.where(Submission.exam.has(Exam.created_by == user.id))
    return query.where(Submission.student_id == user.id)


def _get_submission(db: Session, user: User, submission_id: str) -> Submission:
    submission = db.scalar(
        _visible_submissions(user).where(Submission.id == submission_id)
    )
    if submission is None:
        raise HTTPException(404, "Attempt not found")
    return submission


def _write_answers(
    db: Session, student: User, submission_id: str, data: AnswersIn
) -> Submission:
    """Lock the attempt and apply answers, unless time has run out."""
    submission = _get_submission(db, student, submission_id)
    if not service.lock_attempt(db, submission):
        raise HTTPException(409, "This assessment has already been submitted")
    if not service.is_expired(submission):
        service.store_answers(submission, data.answers)
    service.store_activity(submission, data.activity)
    return submission


@router.post("/exams/{exam_id}/start", response_model=SubmissionDetail)
def start_exam(
    exam_id: Id, db: DbSession, student: Student, background: BackgroundTasks
):
    """Start the exam, or return the existing attempt (one per student)."""
    get_visible_exam(db, student, exam_id)
    own_attempt = select(Submission.id).where(
        Submission.exam_id == exam_id, Submission.student_id == student.id
    )
    submission_id = db.scalar(own_attempt)
    if submission_id is None:
        # Shared lock: the exam cannot be unpublished while the attempt is created.
        published = select(Exam.id).where(Exam.id == exam_id, Exam.is_published)
        if db.scalar(published.with_for_update(read=True)) is None:
            raise HTTPException(404, "Assessment not found")
        attempt = Submission(
            exam_id=exam_id, student_id=student.id, started_at=datetime.now(UTC)
        )
        db.add(attempt)
        try:
            db.commit()
        except IntegrityError:  # a simultaneous request started it
            db.rollback()
        submission_id = db.scalar(own_attempt)

    submission = _get_submission(db, student, submission_id)
    service.close_if_expired(db, submission, background)
    return service.to_detail(submission, student)


@router.put("/submissions/{submission_id}/answers", status_code=204)
def save_answers(
    submission_id: Id,
    data: AnswersIn,
    db: DbSession,
    student: Student,
    background: BackgroundTasks,
):
    """Autosave, so answers survive a lost connection or closed tab."""
    submission = _write_answers(db, student, submission_id, data)
    db.commit()
    service.close_if_expired(db, submission, background)


@router.post("/submissions/{submission_id}/submit", response_model=SubmissionDetail)
def submit_exam(
    submission_id: Id,
    data: AnswersIn,
    db: DbSession,
    student: Student,
    background: BackgroundTasks,
):
    """Submit final answers. After the deadline only autosaved answers count."""
    submission = _write_answers(db, student, submission_id, data)
    service.submit(db, submission, background)
    return service.to_detail(submission, student)


@router.get("/submissions", response_model=list[SubmissionSummary])
def list_submissions(
    db: DbSession,
    user: CurrentUser,
    background: BackgroundTasks,
    exam_id: Id | None = None,
):
    query = _visible_submissions(user).order_by(Submission.started_at.desc())
    if exam_id:
        query = query.where(Submission.exam_id == exam_id)
    submissions = db.scalars(query).all()
    for submission in submissions:
        service.close_if_expired(db, submission, background)
    return [service.to_summary(submission) for submission in submissions]


@router.get("/submissions/{submission_id}", response_model=SubmissionDetail)
def get_submission(
    submission_id: Id, db: DbSession, user: CurrentUser, background: BackgroundTasks
):
    submission = _get_submission(db, user, submission_id)
    service.close_if_expired(db, submission, background)
    return service.to_detail(submission, user)


@router.post("/submissions/{submission_id}/regrade", response_model=SubmissionDetail)
def regrade(
    submission_id: Id, db: DbSession, teacher: Teacher, background: BackgroundTasks
):
    """Retry failed grading. Answers that already have marks are kept."""
    submission = _get_submission(db, teacher, submission_id)
    service.lock_attempt(db, submission)
    if submission.status != GRADING_FAILED:
        raise HTTPException(409, "Only attempts whose scoring failed can be retried")
    submission.status = GRADING
    db.commit()
    background.add_task(grade_submission, submission.id)
    return service.to_detail(submission, teacher)


@router.put(
    "/submissions/{submission_id}/answers/{question_id}/marks",
    response_model=SubmissionDetail,
)
def override_marks(
    submission_id: Id,
    question_id: Id,
    data: MarksOverride,
    db: DbSession,
    teacher: Teacher,
):
    submission = _get_submission(db, teacher, submission_id)
    service.lock_attempt(db, submission)
    if submission.status in (IN_PROGRESS, GRADING):
        raise HTTPException(409, "Wait until scoring has finished")
    answer = next((a for a in submission.answers if a.question_id == question_id), None)
    if answer is None:
        raise HTTPException(404, "Answer not found")
    if data.marks_obtained > answer.question.marks:
        raise HTTPException(422, f"Points cannot exceed {answer.question.marks}")

    answer.marks_obtained = data.marks_obtained
    if data.feedback is not None:
        answer.feedback = data.feedback
    answer.graded_at = datetime.now(UTC)
    finish_if_fully_graded(submission)
    db.commit()
    return service.to_detail(submission, teacher)
