"""Password hashing and access tokens."""

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from src.config import settings

BCRYPT_MAX_BYTES = 72

# Compared against when the email is unknown, so both failures take equal time.
_DUMMY_HASH = bcrypt.hashpw(b"unused", bcrypt.gensalt()).decode()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str | None) -> bool:
    encoded = password.encode()
    if len(encoded) > BCRYPT_MAX_BYTES:
        return False
    try:
        matches = bcrypt.checkpw(encoded, (password_hash or _DUMMY_HASH).encode())
    except ValueError:  # e.g. demo accounts, which have no usable password
        return False
    return matches and password_hash is not None


def create_access_token(user_id: str) -> str:
    expires = datetime.now(UTC) + timedelta(hours=settings.JWT_EXPIRATION_HOURS)
    return jwt.encode(
        {"sub": user_id, "exp": expires},
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )


def read_access_token(token: str) -> str | None:
    """Return the user id, or None if the token is invalid or expired."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
    except jwt.InvalidTokenError:
        return None
    return payload["sub"]
