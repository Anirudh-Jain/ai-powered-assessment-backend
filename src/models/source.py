from datetime import datetime
from uuid import uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base

EMBEDDING_DIMENSIONS = 768


class Source(Base):
    """Material a teacher added, which AI questions can be written from."""

    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint("kind IN ('file', 'text', 'link')", name="ck_sources_kind"),
    )

    id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    owner_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10))
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the text was last read, so a refreshed link gets a new time.
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    passages: Mapped[list["Passage"]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Passage.position",
    )


class Passage(Base):
    __tablename__ = "passages"
    __table_args__ = (
        UniqueConstraint("source_id", "position", name="uq_passages_source_position"),
    )

    id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    source_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), ForeignKey("sources.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    # Where the passage is in the source, such as "Page 3" or a heading.
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    # NULL only for the demo's sample, which is found by its keywords instead.
    # No index: a search covers one teacher's passages, so an exact scan is fast.
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS).with_variant(JSON(none_as_null=True), "sqlite"),
        nullable=True,
    )
