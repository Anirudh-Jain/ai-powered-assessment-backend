import os
import tempfile
from pathlib import Path

# Settings are read at import time, so this must run before importing src.
_database = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", f"sqlite:///{_database.as_posix()}"
)
os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-characters"
os.environ["AI_API_KEY"] = ""
os.environ["EMBEDDING_API_KEY"] = ""

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from src.db.base import Base
from src.db.session import get_engine, get_session_factory
from src.main import app
from src.services import ai, rate_limit


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    yield
    get_engine().dispose()


@pytest.fixture(autouse=True)
def clean_state(migrated_database):
    yield
    with get_engine().begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    for limiter in (
        rate_limit.login_failures,
        rate_limit.registrations,
        rate_limit.demo_sessions,
        rate_limit.question_generation,
        rate_limit.source_reads,
    ):
        limiter.reset()


@pytest.fixture
def db():
    with get_session_factory()() as session:
        yield session


class Api:
    """Test client bound to one signed-in user."""

    def __init__(self, token: str | None = None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._client = TestClient(app, headers=headers)

    def __call__(self, method: str, path: str, expect: int = 200, **kwargs):
        response = self._client.request(method, path, **kwargs)
        assert response.status_code == expect, response.text
        return response.json() if response.content else None


@pytest.fixture
def anonymous():
    return Api()


@pytest.fixture
def sign_up(anonymous):
    def register(name: str, role: str) -> Api:
        data = anonymous(
            "POST",
            "/auth/register",
            201,
            json={
                "email": f"{name}@example.com",
                "password": "correct-horse",
                "full_name": name.title(),
                "role": role,
            },
        )
        return Api(data["access_token"])

    return register


@pytest.fixture
def teacher(sign_up):
    return sign_up("teacher", "teacher")


@pytest.fixture
def student(sign_up):
    return sign_up("student", "student")


EXAM = {
    "title": "Algebra",
    "description": "Linear equations",
    "duration_minutes": 30,
    "pass_percentage": 60,
}
CHOICE = {
    "question_text": "What is 6 x 7?",
    "question_type": "multiple_choice",
    "options": ["36", "42"],
    "correct_answer": "42",
    "marks": 2,
}
SELECT = {
    "question_text": "Which numbers are even?",
    "question_type": "multiple_select",
    "options": ["1", "2", "3", "4"],
    "correct_answer": '["2", "4"]',
    "marks": 3,
}
WRITTEN = {
    "question_text": "Define a variable.",
    "question_type": "short_answer",
    "correct_answer": "A symbol for an unknown value.",
    "marks": 3,
}


@pytest.fixture
def make_exam(teacher):
    def make(*questions: dict, publish: bool = True) -> dict:
        exam = teacher("POST", "/exams", 201, json=EXAM)
        for question in questions:
            teacher("POST", f"/exams/{exam['id']}/questions", 201, json=question)
        if publish:
            exam = teacher("POST", f"/exams/{exam['id']}/publish")
        return exam

    return make


@pytest.fixture
def fake_grader(monkeypatch):
    """Replace AI grading. Set .error to make it fail; .calls records input."""

    class Grader:
        error: Exception | None = None
        marks = 2.5

        def __init__(self):
            self.calls = []

        def __call__(self, answers):
            self.calls.append(answers)
            if self.error:
                raise self.error
            return [(self.marks, "Good.") for _ in answers]

    grader = Grader()
    monkeypatch.setattr(ai, "grade_answers", grader)
    return grader
