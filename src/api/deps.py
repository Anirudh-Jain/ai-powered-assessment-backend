"""Shared request dependencies."""

from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from src.db.session import get_db
from src.models import User
from src.services.security import read_access_token

DbSession = Annotated[Session, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    user_id = read_access_token(credentials.credentials) if credentials else None
    user = db.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_teacher(user: CurrentUser) -> User:
    if user.role != "teacher":
        raise HTTPException(status_code=403, detail="Only creators can do this")
    return user


def require_student(user: CurrentUser) -> User:
    if user.role != "student":
        raise HTTPException(status_code=403, detail="Only participants can do this")
    return user


Teacher = Annotated[User, Depends(require_teacher)]
Student = Annotated[User, Depends(require_student)]
