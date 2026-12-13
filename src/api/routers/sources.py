from datetime import UTC, datetime
from pathlib import PurePath
from typing import Annotated
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, File, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.api.deps import DbSession, Teacher
from src.models import Passage, Source, User
from src.schemas.common import Id
from src.schemas.sources import (
    PassageOut,
    SourceDetail,
    SourceLink,
    SourceOut,
    SourceText,
)
from src.services import embeddings, extraction, rate_limit, web
from src.services.ai import AIProviderError
from src.services.extraction import ExtractionError, Section

router = APIRouter(prefix="/sources", tags=["sources"])

MAX_SOURCES = 20
MAX_FILE_BYTES = 4 * 1024 * 1024


def _get_own_source(db: Session, teacher: User, source_id: str) -> Source:
    source = db.get(Source, source_id)
    if source is None or source.owner_id != teacher.id:
        raise HTTPException(404, "Source not found")
    return source


def _check_room(db: Session, teacher: User) -> None:
    owned = db.scalar(
        select(func.count()).select_from(Source).where(Source.owner_id == teacher.id)
    )
    if owned >= MAX_SOURCES:
        raise HTTPException(
            409, f"You can have at most {MAX_SOURCES} sources. Delete one first"
        )


def _start_reading(db: Session, teacher: User) -> None:
    """Refuse early, and free the connection, before downloads and AI calls."""
    if not embeddings.is_enabled():
        raise HTTPException(503, "Adding sources is not set up on this server")
    rate_limit.source_reads.hit(teacher.id)
    db.commit()


def _build_passages(title: str, sections: list[Section]) -> list[Passage]:
    try:
        pieces = extraction.split_passages(sections)
        vectors = embeddings.embed_passages(title, [piece.text for piece in pieces])
    except ExtractionError as exc:
        raise HTTPException(422, str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return [
        Passage(
            position=position,
            location=piece.location,
            text=piece.text,
            embedding=vector,
        )
        for position, (piece, vector) in enumerate(
            zip(pieces, vectors, strict=True), start=1
        )
    ]


def _add_source(
    db: Session,
    teacher: User,
    kind: str,
    title: str,
    sections: list[Section],
    url: str | None = None,
) -> SourceOut:
    passages = _build_passages(title, sections)
    _check_room(db, teacher)
    source = Source(
        owner_id=teacher.id, kind=kind, title=title, url=url, passages=passages
    )
    db.add(source)
    db.commit()
    return _to_out(source, len(passages))


def _read_link(url: str) -> tuple[str, list[Section]]:
    try:
        media_type, content = web.fetch(url)
        title = None
        if media_type in ("text/html", "application/xhtml+xml"):
            title, sections = extraction.read_web_page(content)
            if not any(section.text.strip() for section in sections):
                raise ExtractionError(
                    "No readable text was found. The page may need a login or "
                    "JavaScript, so paste its text instead"
                )
        elif media_type == "application/pdf":
            sections = extraction.read_file("link.pdf", content)
        elif media_type in ("text/plain", "text/markdown"):
            sections = extraction.read_file("link.md", content)
        else:
            raise ExtractionError("This link is not a web page, PDF or text file")
    except (web.FetchError, ExtractionError) as exc:
        raise HTTPException(422, str(exc)) from exc
    parts = urlsplit(url)
    file_name = PurePath(unquote(parts.path)).name
    return _clean_title(title, file_name, parts.netloc), sections


def _clean_title(*choices: str | None) -> str:
    """Return the first choice that is not blank, made safe to store."""
    for choice in choices:
        title = "".join(c if c.isprintable() else " " for c in choice or "")
        if title := " ".join(title.split())[:200]:
            return title
    return "Untitled"


def _to_out(source: Source, passage_count: int) -> SourceOut:
    return SourceOut(
        id=source.id,
        title=source.title,
        kind=source.kind,
        url=source.url,
        added_at=source.added_at,
        passage_count=passage_count,
    )


def _to_detail(source: Source) -> SourceDetail:
    return SourceDetail(
        **_to_out(source, len(source.passages)).model_dump(),
        passages=[PassageOut.model_validate(passage) for passage in source.passages],
    )


@router.get("", response_model=list[SourceOut])
def list_sources(db: DbSession, teacher: Teacher):
    rows = db.execute(
        select(Source, func.count(Passage.id))
        .outerjoin(Source.passages)
        .where(Source.owner_id == teacher.id)
        .group_by(Source.id)
        .order_by(Source.added_at.desc(), Source.id)
    )
    return [_to_out(source, count) for source, count in rows]


@router.post("/file", response_model=SourceOut, status_code=201)
def add_file(file: Annotated[UploadFile, File()], db: DbSession, teacher: Teacher):
    _check_room(db, teacher)
    _start_reading(db, teacher)
    content = file.file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, "Use a file of at most 4 MB")
    filename = file.filename or ""
    try:
        sections = extraction.read_file(filename, content)
    except ExtractionError as exc:
        raise HTTPException(422, str(exc)) from exc
    title = _clean_title(PurePath(filename).stem)
    return _add_source(db, teacher, "file", title, sections)


@router.post("/text", response_model=SourceOut, status_code=201)
def add_text(data: SourceText, db: DbSession, teacher: Teacher):
    _check_room(db, teacher)
    _start_reading(db, teacher)
    sections = extraction.read_markdown(data.text)
    return _add_source(db, teacher, "text", _clean_title(data.title), sections)


@router.post("/link", response_model=SourceOut, status_code=201)
def add_link(data: SourceLink, db: DbSession, teacher: Teacher):
    _check_room(db, teacher)
    _start_reading(db, teacher)
    title, sections = _read_link(data.url)
    return _add_source(db, teacher, "link", title, sections, url=data.url)


@router.get("/{source_id}", response_model=SourceDetail)
def get_source(source_id: Id, db: DbSession, teacher: Teacher):
    return _to_detail(_get_own_source(db, teacher, source_id))


@router.post("/{source_id}/refresh", response_model=SourceDetail)
def refresh_link(source_id: Id, db: DbSession, teacher: Teacher):
    """Read a linked page again and replace its saved copy."""
    url = _get_own_source(db, teacher, source_id).url
    if url is None:
        raise HTTPException(409, "Only links can be refreshed")
    _start_reading(db, teacher)
    title, sections = _read_link(url)
    passages = _build_passages(title, sections)

    source = db.scalar(
        select(Source)
        .where(Source.id == source_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if source is None:
        raise HTTPException(404, "Source not found")
    source.title = title
    source.added_at = datetime.now(UTC)
    source.passages.clear()
    db.flush()  # frees the positions before the new passages take them
    source.passages.extend(passages)
    db.commit()
    return _to_detail(source)


@router.delete("/{source_id}", status_code=204)
def delete_source(source_id: Id, db: DbSession, teacher: Teacher):
    db.delete(_get_own_source(db, teacher, source_id))
    db.commit()
