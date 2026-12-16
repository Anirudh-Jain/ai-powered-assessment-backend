from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from src.api.deps import CurrentUser, DbSession, Teacher
from src.models import Exam, Submission, User
from src.schemas.common import Id
from src.schemas.exams import ExamOut, ExamWrite
from src.services.submissions import total_marks

router = APIRouter(prefix="/exams", tags=["exams"])


def visible_exams(user: User):
    """Select statement for the exams this user may see."""
    query = select(Exam).options(joinedload(Exam.creator), selectinload(Exam.questions))
    if user.role == "teacher":
        return query.where(Exam.created_by == user.id)
    return query.where(
        Exam.is_published,
        Exam.creator.has(User.workspace_id.is_not_distinct_from(user.workspace_id)),
    )


def get_visible_exam(db: Session, user: User, exam_id: str) -> Exam:
    exam = db.scalar(visible_exams(user).where(Exam.id == exam_id))
    if exam is None:
        raise HTTPException(404, "Assessment not found")
    return exam


def lock_own_exam(db: Session, teacher: User, exam_id: str) -> Exam:
    """Load an exam and lock it until commit, so edits cannot race a publish."""
    exam = db.scalar(
        select(Exam)
        .where(Exam.id == exam_id, Exam.created_by == teacher.id)
        .options(selectinload(Exam.questions))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if exam is None:
        raise HTTPException(404, "Assessment not found")
    return exam


def lock_draft_exam(db: Session, teacher: User, exam_id: str) -> Exam:
    exam = lock_own_exam(db, teacher, exam_id)
    if exam.is_published:
        raise HTTPException(409, "Unpublish this assessment before editing it")
    return exam


def _has_submissions(db: Session, exam: Exam) -> bool:
    query = select(Submission.id).where(Submission.exam_id == exam.id).limit(1)
    return db.scalar(query) is not None


def _to_out(db: Session, user: User, exams: list[Exam]) -> list[ExamOut]:
    ids = [exam.id for exam in exams]
    is_teacher = user.role == "teacher"
    counts: dict[str, int] = {}
    attempts: dict[str, Submission] = {}
    if is_teacher:
        rows = db.execute(
            select(Submission.exam_id, func.count())
            .where(Submission.exam_id.in_(ids))
            .group_by(Submission.exam_id)
        )
        counts = {exam_id: count for exam_id, count in rows}
    else:
        own = db.scalars(
            select(Submission).where(
                Submission.exam_id.in_(ids), Submission.student_id == user.id
            )
        )
        attempts = {submission.exam_id: submission for submission in own}

    result = []
    for exam in exams:
        attempt = attempts.get(exam.id)
        result.append(
            ExamOut(
                id=exam.id,
                title=exam.title,
                description=exam.description,
                duration_minutes=exam.duration_minutes,
                pass_percentage=float(exam.pass_percentage),
                is_published=exam.is_published,
                record_activity=exam.record_activity,
                block_paste=exam.block_paste,
                full_screen=exam.full_screen,
                created_at=exam.created_at,
                teacher_name=exam.creator.full_name,
                question_count=len(exam.questions),
                total_marks=total_marks(exam),
                submission_count=counts.get(exam.id, 0) if is_teacher else None,
                submission_id=attempt.id if attempt else None,
                submission_status=attempt.status if attempt else None,
            )
        )
    return result


@router.get("", response_model=list[ExamOut])
def list_exams(db: DbSession, user: CurrentUser):
    exams = db.scalars(visible_exams(user).order_by(Exam.created_at.desc())).all()
    return _to_out(db, user, list(exams))


@router.post("", response_model=ExamOut, status_code=201)
def create_exam(data: ExamWrite, db: DbSession, teacher: Teacher):
    exam = Exam(**data.model_dump(), created_by=teacher.id)
    db.add(exam)
    db.commit()
    return _to_out(db, teacher, [exam])[0]


@router.get("/{exam_id}", response_model=ExamOut)
def get_exam(exam_id: Id, db: DbSession, user: CurrentUser):
    return _to_out(db, user, [get_visible_exam(db, user, exam_id)])[0]


@router.put("/{exam_id}", response_model=ExamOut)
def update_exam(exam_id: Id, data: ExamWrite, db: DbSession, teacher: Teacher):
    exam = lock_draft_exam(db, teacher, exam_id)
    for field, value in data.model_dump().items():
        setattr(exam, field, value)
    db.commit()
    return _to_out(db, teacher, [exam])[0]


@router.delete("/{exam_id}", status_code=204)
def delete_exam(exam_id: Id, db: DbSession, teacher: Teacher):
    exam = lock_own_exam(db, teacher, exam_id)
    if _has_submissions(db, exam):
        raise HTTPException(409, "This assessment has attempts and cannot be deleted")
    db.delete(exam)
    db.commit()


@router.post("/{exam_id}/publish", response_model=ExamOut)
def publish_exam(exam_id: Id, db: DbSession, teacher: Teacher):
    exam = lock_draft_exam(db, teacher, exam_id)
    if not exam.questions:
        raise HTTPException(409, "Add at least one question before publishing")
    exam.is_published = True
    db.commit()
    return _to_out(db, teacher, [exam])[0]


@router.post("/{exam_id}/unpublish", response_model=ExamOut)
def unpublish_exam(exam_id: Id, db: DbSession, teacher: Teacher):
    exam = lock_own_exam(db, teacher, exam_id)
    if _has_submissions(db, exam):
        raise HTTPException(409, "Participants have already started this assessment")
    exam.is_published = False
    db.commit()
    return _to_out(db, teacher, [exam])[0]
