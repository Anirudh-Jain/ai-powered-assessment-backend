"""Background grading of submitted exams."""

import logging
from datetime import UTC, datetime
from threading import Thread

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from src.db.session import get_session_factory
from src.models import Submission, SubmissionAnswer
from src.models.submission import GRADED, GRADING, GRADING_FAILED
from src.schemas.questions import OBJECTIVE_TYPES, parse_selection
from src.services import ai

logger = logging.getLogger(__name__)


def _set_marks(answer: SubmissionAnswer, marks: float, feedback: str) -> None:
    answer.marks_obtained = marks
    answer.feedback = feedback
    answer.graded_at = datetime.now(UTC)


def _grade_selection(answer: SubmissionAnswer) -> None:
    """Give a share of the marks per correct option and take one per wrong option.

    Without the deduction, selecting every option would earn full marks.
    """
    question = answer.question
    correct = set(parse_selection(question.correct_answer))
    chosen = set(parse_selection(answer.answer))
    if not chosen:
        _set_marks(answer, 0, "No answer was given.")
    elif chosen == correct:
        _set_marks(answer, question.marks, "Correct.")
    else:
        right, wrong = len(chosen & correct), len(chosen - correct)
        marks = round(question.marks * max(0, right - wrong) / len(correct), 2)
        feedback = f"You selected {right} of {len(correct)} correct options"
        _set_marks(answer, marks, f"{feedback} and {wrong} wrong.")


def grade_without_ai(answer: SubmissionAnswer) -> bool:
    """Grade an empty or objective answer. Returns False if it needs the AI."""
    question = answer.question
    if not answer.answer.strip():
        _set_marks(answer, 0, "No answer was given.")
    elif question.question_type == "multiple_select":
        _grade_selection(answer)
    elif question.question_type in OBJECTIVE_TYPES:
        if answer.answer == question.correct_answer:
            _set_marks(answer, question.marks, "Correct.")
        else:
            _set_marks(answer, 0, "Incorrect.")
    else:
        return False
    return True


def finish_if_fully_graded(submission: Submission) -> None:
    """Set the final score once every answer has marks."""
    marks = [answer.marks_obtained for answer in submission.answers]
    if all(mark is not None for mark in marks):
        submission.final_score = sum(float(mark) for mark in marks)
        submission.status = GRADED


def _grade(db: Session, submission: Submission) -> None:
    # Only ungraded answers are touched, so a retry resumes where it stopped and
    # never overwrites marks a teacher set by hand.
    pending = [
        answer
        for answer in submission.answers
        if answer.marks_obtained is None and not grade_without_ai(answer)
    ]
    to_grade = [
        ai.AnswerToGrade(
            question_text=answer.question.question_text,
            question_type=answer.question.question_type,
            reference_answer=answer.question.correct_answer,
            max_marks=answer.question.marks,
            participant_answer=answer.answer,
        )
        for answer in pending
    ]
    for batch in ai.batch_answers(to_grade):
        # Saves progress and frees the connection while waiting for the provider.
        db.commit()
        results = ai.grade_answers([to_grade[index] for index in batch])
        for index, (marks, feedback) in zip(batch, results, strict=True):
            _set_marks(pending[index], marks, feedback)

    finish_if_fully_graded(submission)
    db.commit()


def grade_submission(submission_id: str) -> None:
    """Grade one submission. Never raises: failures are stored as a status."""
    with get_session_factory()() as db:
        submission = db.scalar(
            select(Submission)
            .where(Submission.id == submission_id, Submission.status == GRADING)
            .options(
                selectinload(Submission.answers).joinedload(SubmissionAnswer.question)
            )
        )
        if submission is None:
            return
        try:
            _grade(db, submission)
        except Exception as exc:
            if isinstance(exc, ai.AIProviderError):
                logger.warning("Grading %s failed: %s", submission_id, exc)
            else:
                logger.exception("Grading %s failed unexpectedly", submission_id)
            db.rollback()
            submission.status = GRADING_FAILED
            db.commit()


def _grade_interrupted() -> None:
    try:
        with get_session_factory()() as db:
            ids = db.scalars(
                select(Submission.id).where(Submission.status == GRADING)
            ).all()
        for submission_id in ids:
            grade_submission(submission_id)
    except Exception:
        logger.exception("Could not resume interrupted grading")


def resume_interrupted_grading() -> None:
    """Re-run grading that a restart cut short, without delaying startup."""
    Thread(target=_grade_interrupted, name="resume-grading", daemon=True).start()
