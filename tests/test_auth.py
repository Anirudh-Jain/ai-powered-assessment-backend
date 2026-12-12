from jose import jwt

from src.config import settings
from src.services import rate_limit

USER = {
    "email": "Ada@Example.com",
    "password": "correct-horse",
    "full_name": "Ada",
    "role": "teacher",
}


def test_register_login_and_me(anonymous):
    created = anonymous("POST", "/auth/register", 201, json=USER)
    assert created["user"]["email"] == "ada@example.com"
    assert "password" not in str(created)

    logged_in = anonymous(
        "POST",
        "/auth/login",
        json={"email": "ADA@example.com", "password": "correct-horse"},
    )
    me = anonymous(
        "GET",
        "/auth/me",
        headers={"Authorization": f"Bearer {logged_in['access_token']}"},
    )
    assert me == created["user"]


def test_duplicate_email_is_rejected(anonymous):
    anonymous("POST", "/auth/register", 201, json=USER)
    anonymous("POST", "/auth/register", 409, json=USER)


def test_registration_validation(anonymous):
    for change in (
        {"email": "nope"},
        {"password": "short"},
        {"password": "é" * 40},  # 80 bytes, more than bcrypt can hash
        {"role": "admin"},
        {"full_name": "  "},
    ):
        anonymous("POST", "/auth/register", 422, json=USER | change)


def test_bad_credentials_look_the_same(anonymous):
    anonymous("POST", "/auth/register", 201, json=USER)
    wrong = {"email": USER["email"], "password": "wrong"}
    unknown = {"email": "nobody@example.com", "password": "wrong"}
    assert anonymous("POST", "/auth/login", 401, json=wrong) == anonymous(
        "POST", "/auth/login", 401, json=unknown
    )


def test_repeated_login_failures_are_limited(anonymous):
    wrong = {"email": USER["email"], "password": "wrong"}
    for _ in range(rate_limit.login_failures.limit):
        anonymous("POST", "/auth/login", 401, json=wrong)
    anonymous("POST", "/auth/login", 429, json=wrong)


def test_invalid_tokens_are_rejected(anonymous):
    expired = jwt.encode({"sub": "x", "exp": 1}, settings.JWT_SECRET, "HS256")
    forged = jwt.encode({"sub": "x"}, "another-secret", "HS256")
    anonymous("GET", "/auth/me", 401)
    for token in ("garbage", expired, forged):
        anonymous("GET", "/auth/me", 401, headers={"Authorization": f"Bearer {token}"})


def test_demo_workspaces_are_isolated(anonymous, student):
    def bearer(session, role):
        return {"headers": {"Authorization": f"Bearer {session[role]['access_token']}"}}

    first = anonymous("POST", "/auth/demo", 201)
    second = anonymous("POST", "/auth/demo", 201)

    [exam] = anonymous("GET", "/exams", **bearer(first, "student"))
    [own] = anonymous("GET", "/exams", **bearer(first, "teacher"))
    assert exam["id"] == own["id"]
    assert own["submission_count"] == 1
    anonymous("GET", f"/exams/{exam['id']}", 404, **bearer(second, "student"))
    assert student("GET", "/exams") == []

    [sample] = anonymous("GET", "/submissions", **bearer(first, "teacher"))
    assert (sample["status"], sample["final_score"]) == ("graded", 4)

    login = {"email": first["teacher"]["user"]["email"], "password": "!"}
    anonymous("POST", "/auth/login", 401, json=login)
