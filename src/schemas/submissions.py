from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from src.schemas.common import Id
from src.schemas.questions import QuestionType

SubmissionStatus = Literal["in_progress", "grading", "graded", "grading_failed"]


class AnswerIn(BaseModel):
    question_id: Id
    answer: str = Field(max_length=10_000)


class AnswersIn(BaseModel):
    answers: list[AnswerIn] = Field(max_length=500)


class MarksOverride(BaseModel):
    marks_obtained: float = Field(ge=0, allow_inf_nan=False)
    feedback: str | None = Field(default=None, max_length=5000)


class SubmissionSummary(BaseModel):
    id: str
    exam_id: str
    exam_title: str
    student_name: str
    student_email: str
    status: SubmissionStatus
    started_at: datetime
    submitted_at: datetime | None
    final_score: float | None
    total_marks: int
    pass_percentage: float
    passed: bool | None


class SubmissionItem(BaseModel):
    question_id: str
    question_text: str
    question_type: QuestionType
    options: list[str] | None
    marks: int
    answer: str
    # None for students until the submission is graded.
    correct_answer: str | None = None
    marks_obtained: float | None = None
    feedback: str | None = None


class SubmissionDetail(SubmissionSummary):
    # Seconds rather than a clock time, so a wrong device clock does not matter.
    seconds_remaining: int | None
    items: list[SubmissionItem]
