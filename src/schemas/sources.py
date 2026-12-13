from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from src.services.extraction import MAX_SOURCE_CHARS


class SourceText(BaseModel):
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    text: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_SOURCE_CHARS
        ),
    ]


class SourceLink(BaseModel):
    url: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]


class SourceOut(BaseModel):
    id: str
    title: str
    kind: Literal["file", "text", "link"]
    url: str | None
    added_at: datetime
    passage_count: int


class PassageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    location: str | None
    text: str


class SourceDetail(SourceOut):
    passages: list[PassageOut]
