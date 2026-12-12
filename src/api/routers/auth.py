from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.api.deps import CurrentUser, DbSession
from src.models import User
from src.schemas.auth import (
    AuthResponse,
    DemoSession,
    UserLogin,
    UserOut,
    UserRegister,
)
from src.services import rate_limit
from src.services.demo import create_demo_workspace
from src.services.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


def _auth_response(user: User) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user.id), user=UserOut.model_validate(user)
    )


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(data: UserRegister, db: DbSession):
    rate_limit.registrations.hit()
    user = User(
        email=data.email,
        password_hash=hash_password(data.password),
        full_name=data.full_name,
        role=data.role,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists") from exc
    return _auth_response(user)


@router.post("/login", response_model=AuthResponse)
def login(credentials: UserLogin, db: DbSession):
    rate_limit.login_failures.check(credentials.email)
    user = db.scalar(select(User).where(User.email == credentials.email))
    if not verify_password(credentials.password, user.password_hash if user else None):
        rate_limit.login_failures.record(credentials.email)
        raise HTTPException(401, "Incorrect email or password")
    return _auth_response(user)


@router.post("/demo", response_model=DemoSession, status_code=201)
def start_demo(db: DbSession):
    rate_limit.demo_sessions.hit()
    teacher, student = create_demo_workspace(db)
    return DemoSession(teacher=_auth_response(teacher), student=_auth_response(student))


@router.get("/me", response_model=UserOut)
def get_me(user: CurrentUser):
    return user
