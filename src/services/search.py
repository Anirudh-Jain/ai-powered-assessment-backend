"""Finds the passages that best match a topic, by meaning and by keywords."""

import logging

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY
from sqlalchemy.orm import Session

from src.models import Passage
from src.services import embeddings
from src.services.ai import AIProviderError

logger = logging.getLogger(__name__)

RESULTS = 8
CANDIDATES = 30
# The usual constant for reciprocal rank fusion; it softens the lead of rank 1.
RANK_OFFSET = 60


def find_passages(db: Session, source_ids: list[str], topic: str) -> list[Passage]:
    """Return up to RESULTS passages from these sources, best first."""
    ranked = list(
        db.scalars(
            select(Passage.id)
            .where(Passage.source_id.in_(source_ids))
            .order_by(Passage.source_id, Passage.position)
            .limit(RESULTS + 1)
        )
    )
    if len(ranked) > RESULTS:  # otherwise everything fits, so there is no choice
        db.commit()  # release the connection during the embedding call
        ranked = fuse(
            by_meaning(db, source_ids, _embed(topic)),
            by_keywords(db, source_ids, topic),
        )[:RESULTS]
    found = db.scalars(select(Passage).where(Passage.id.in_(ranked)))
    return sorted(found, key=lambda passage: ranked.index(passage.id))


def _embed(topic: str) -> list[float] | None:
    try:
        return embeddings.embed_query(topic)
    except AIProviderError as exc:
        logger.warning("Searching by keywords only: %s", exc)
        return None


def by_meaning(
    db: Session, source_ids: list[str], vector: list[float] | None
) -> list[str]:
    if vector is None:
        return []
    return list(
        db.scalars(
            select(Passage.id)
            .where(Passage.source_id.in_(source_ids), Passage.embedding.is_not(None))
            .order_by(Passage.embedding.cosine_distance(vector))
            .limit(CANDIDATES)
        )
    )


def by_keywords(db: Session, source_ids: list[str], topic: str) -> list[str]:
    english = cast("english", REGCONFIG)
    # plainto_tsquery requires every word, but a topic should match on any of them.
    all_words = cast(func.plainto_tsquery(english, topic), Text)
    any_word = cast(func.replace(all_words, "&", "|"), TSQUERY)
    words = func.to_tsvector(english, Passage.text)
    return list(
        db.scalars(
            select(Passage.id)
            .where(Passage.source_id.in_(source_ids), words.op("@@")(any_word))
            .order_by(func.ts_rank(words, any_word).desc(), Passage.position)
            .limit(CANDIDATES)
        )
    )


def fuse(*rankings: list[str]) -> list[str]:
    """Merge rankings so that passages near the top of several lists win."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, passage_id in enumerate(ranking, start=1):
            scores[passage_id] = scores.get(passage_id, 0) + 1 / (RANK_OFFSET + rank)
    return sorted(scores, key=scores.__getitem__, reverse=True)
