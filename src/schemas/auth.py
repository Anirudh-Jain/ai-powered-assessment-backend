from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
)

from src.services.security import BCRYPT_MAX_BYTES

Role = Literal["student", "teacher"]
Email = Annotated[EmailStr, AfterValidator(str.lower)]


def _fits_bcrypt(password: str) -> str:
    if len(password.encode()) > BCRYPT_MAX_BYTES:
        raise ValueError(f"Password must be at most {BCRYPT_MAX_BYTES} bytes")
    return password


class UserRegister(BaseModel):
    email: Email
    password: Annotated[str, Field(min_length=8), AfterValidator(_fits_bcrypt)]
    full_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    role: Role


class UserLogin(BaseModel):
    email: Email
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: str
    role: Role


class AuthResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class DemoSession(BaseModel):
    teacher: AuthResponse
    student: AuthResponse
