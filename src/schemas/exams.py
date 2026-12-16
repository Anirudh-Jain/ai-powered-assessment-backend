from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints


class ExamWrite(BaseModel):
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    description: str = Field(default="", max_length=5000)
    duration_minutes: int = Field(ge=1, le=600)
    pass_percentage: float = Field(ge=0, le=100)
    record_activity: bool = False
    block_paste: bool = False
    full_screen: bool = False


class ExamOut(BaseModel):
    id: str
    title: str
    description: str
    duration_minutes: int
    pass_percentage: float
    is_published: bool
    record_activity: bool
    block_paste: bool
    full_screen: bool
    created_at: datetime
    teacher_name: str
    question_count: int
    total_marks: int
    # Teachers only.
    submission_count: int | None = None
    # Students only: their own attempt, if any.
    submission_id: str | None = None
    submission_status: str | None = None
