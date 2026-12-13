from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.api.deps import DbSession, Teacher
from src.api.routers.exams import get_visible_exam, lock_draft_exam
from src.models import Exam, Question, Source, Submission, SubmissionAnswer, User
from src.models.submission import GRADED
from src.schemas.common import Id
from src.schemas.questions import (
    QuestionGenerateRequest,
    QuestionOut,
    QuestionStats,
    QuestionWrite,
)
from src.services import ai, rate_limit, search

router = APIRouter(prefix="/exams/{exam_id}/questions", tags=["questions"])

MAX_QUESTIONS = 100


def _next_order(exam: Exam, adding: int = 1) -> int:
    if len(exam.questions) + adding > MAX_QUESTIONS:
        raise HTTPException(
            409, f"An assessment can have at most {MAX_QUESTIONS} questions"
        )
    return max((q.question_order for q in exam.questions), default=0) + 1


def _draft_question(
    db: Session, teacher: User, exam_id: str, question_id: str
) -> Question:
    exam = lock_draft_exam(db, teacher, exam_id)
    for question in exam.questions:
        if question.id == question_id:
            return question
    raise HTTPException(404, "Question not found")


def _find_material(
    db: Session, teacher: User, source_ids: list[str], topic: str
) -> list[dict]:
    """Return the passages to write from, in the form saved as a citation."""
    owned = select(Source).where(
        Source.id.in_(source_ids), Source.owner_id == teacher.id
    )
    sources = {source.id: source for source in db.scalars(owned)}
    if len(sources) != len(set(source_ids)):
        raise HTTPException(404, "Source not found")
    passages = search.find_passages(db, list(sources), topic)
    if not passages:
        raise HTTPException(422, ai.NOT_COVERED)
    return [
        {
            "title": sources[passage.source_id].title,
            "location": passage.location,
            "url": sources[passage.source_id].url,
            "text": passage.text,
        }
        for passage in passages
    ]


@router.get("", response_model=list[QuestionOut])
def list_questions(exam_id: Id, db: DbSession, teacher: Teacher):
    return get_visible_exam(db, teacher, exam_id).questions


@router.get("/stats", response_model=list[QuestionStats])
def question_stats(exam_id: Id, db: DbSession, teacher: Teacher):
    """Average marks per question over graded submissions, hardest first."""
    exam = get_visible_exam(db, teacher, exam_id)
    rows = db.execute(
        select(SubmissionAnswer.question_id, func.avg(SubmissionAnswer.marks_obtained))
        .join(SubmissionAnswer.submission)
        .where(Submission.exam_id == exam.id, Submission.status == GRADED)
        .group_by(SubmissionAnswer.question_id)
    )
    averages = {question_id: float(average) for question_id, average in rows}
    stats = [
        QuestionStats(
            question_id=question.id,
            question_text=question.question_text,
            question_type=question.question_type,
            marks=question.marks,
            average_marks=averages[question.id],
        )
        for question in exam.questions
        if question.id in averages
    ]
    return sorted(stats, key=lambda stat: stat.average_marks / stat.marks)


@router.post("", response_model=QuestionOut, status_code=201)
def create_question(exam_id: Id, data: QuestionWrite, db: DbSession, teacher: Teacher):
    exam = lock_draft_exam(db, teacher, exam_id)
    question = Question(**data.model_dump(), question_order=_next_order(exam))
    exam.questions.append(question)
    db.commit()
    return question


@router.post("/generate", response_model=list[QuestionOut], status_code=201)
def generate_questions(
    exam_id: Id, params: QuestionGenerateRequest, db: DbSession, teacher: Teacher
):
    exam = lock_draft_exam(db, teacher, exam_id)
    _next_order(exam, params.num_questions)
    existing = [question.question_text for question in exam.questions]
    db.commit()  # release the lock

    rate_limit.question_generation.hit(teacher.id)
    material = (
        _find_material(db, teacher, params.source_ids, params.topic)
        if params.source_ids
        else []
    )
    db.commit()  # release the connection during the AI call
    try:
        generated = ai.generate_questions(
            topic=params.topic,
            count=params.num_questions,
            question_type=params.question_type,
            difficulty=params.difficulty,
            existing=existing,
            passages=[passage["text"] for passage in material],
        )
    except ai.AIProviderError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc

    exam = lock_draft_exam(db, teacher, exam_id)  # may have changed meanwhile
    first_order = _next_order(exam, len(generated))
    questions = [
        Question(
            question_text=item.question_text,
            question_type=params.question_type,
            options=item.options or None,
            correct_answer=item.correct_answer,
            marks=params.marks,
            question_order=order,
            citation=material[item.passage_number - 1] if material else None,
        )
        for order, item in enumerate(generated, start=first_order)
    ]
    exam.questions.extend(questions)
    db.commit()
    return questions


@router.put("/{question_id}", response_model=QuestionOut)
def update_question(
    exam_id: Id,
    question_id: Id,
    data: QuestionWrite,
    db: DbSession,
    teacher: Teacher,
):
    question = _draft_question(db, teacher, exam_id, question_id)
    for field, value in data.model_dump().items():
        setattr(question, field, value)
    db.commit()
    return question


@router.delete("/{question_id}", status_code=204)
def delete_question(exam_id: Id, question_id: Id, db: DbSession, teacher: Teacher):
    db.delete(_draft_question(db, teacher, exam_id, question_id))
    db.commit()
