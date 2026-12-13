from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from src.schemas.common import Id

QuestionType = Literal["multiple_choice", "true_false", "short_answer", "essay"]
OBJECTIVE_TYPES = {"multiple_choice", "true_false"}

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
]
Option = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class QuestionWrite(BaseModel):
    question_text: Text
    question_type: QuestionType
    options: list[Option] | None = Field(default=None, max_length=10)
    correct_answer: Text
    marks: int = Field(ge=1, le=100)

    @model_validator(mode="after")
    def check_options(self):
        if self.question_type == "true_false":
            self.options = ["True", "False"]
        elif self.question_type == "multiple_choice":
            if not self.options or len(self.options) < 2:
                raise ValueError("Multiple choice questions need at least 2 options")
            if len({o.casefold() for o in self.options}) != len(self.options):
                raise ValueError("Options must be different from each other")
        else:
            self.options = None
        if self.options and self.correct_answer not in self.options:
            raise ValueError("The correct answer must be one of the options")
        return self


class Citation(BaseModel):
    """The passage a question was written from."""

    title: str
    location: str | None
    url: str | None
    text: str


class QuestionOut(BaseModel):
    """Teacher view. Never return this to a student: it holds the answer key."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    exam_id: str
    question_text: str
    question_type: QuestionType
    options: list[str] | None
    correct_answer: str | None
    marks: int
    question_order: int
    citation: Citation | None


class QuestionStats(BaseModel):
    question_id: str
    question_text: str
    question_type: QuestionType
    marks: int
    average_marks: float


class QuestionGenerateRequest(BaseModel):
    topic: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    num_questions: int = Field(ge=1, le=25)
    question_type: QuestionType
    difficulty: Literal["easy", "medium", "hard"]
    marks: int = Field(default=1, ge=1, le=100)
    # Write questions from these instead of from general knowledge.
    source_ids: list[Id] = Field(default=[], max_length=20)
