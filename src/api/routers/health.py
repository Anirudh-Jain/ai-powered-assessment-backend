import logging

from fastapi import APIRouter, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from src.api.deps import DbSession

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
def health_check():
    """Liveness only. Platforms poll this, so it must not keep the DB awake."""
    return {"status": "healthy", "service": "backend"}


@router.get("/health/ready")
def readiness_check(db: DbSession):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("Readiness check failed: %s", type(exc).__name__)
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ready"}
