import pytest

from src.services import ai, rate_limit
from tests.conftest import CHOICE, EXAM, SELECT, WRITTEN

MISSING = "00000000-0000-0000-0000-000000000000"


def test_health(anonymous):
    assert anonymous("GET", "/health")["status"] == "healthy"
    assert anonymous("GET", "/health/ready") == {"status": "ready"}


def test_exam_lifecycle(teacher, student, make_exam):
    exam = make_exam(CHOICE, WRITTEN, publish=False)
    path = f"/exams/{exam['id']}"
    assert student("GET", "/exams") == []
    student("GET", path, 404)

    updated = teacher("PUT", path, json=EXAM | {"title": "Algebra II"})
    assert updated["title"] == "Algebra II"
    assert (updated["question_count"], updated["total_marks"]) == (2, 5)

    teacher("POST", f"{path}/publish")
    [visible] = student("GET", "/exams")
    assert visible["teacher_name"] == "Teacher"
    assert visible["submission_count"] is None

    teacher("POST", f"{path}/unpublish")
    teacher("DELETE", path, 204)
    teacher("GET", path, 404)


def test_published_exams_are_locked(teacher, make_exam):
    exam = make_exam(CHOICE)
    path = f"/exams/{exam['id']}"
    [question] = teacher("GET", f"{path}/questions")

    teacher("PUT", path, 409, json=EXAM)
    teacher("POST", f"{path}/questions", 409, json=CHOICE)
    teacher("PUT", f"{path}/questions/{question['id']}", 409, json=CHOICE)
    teacher("DELETE", f"{path}/questions/{question['id']}", 409)
    teacher("POST", f"{path}/publish", 409)


def test_empty_exam_cannot_be_published(teacher, make_exam):
    exam = make_exam(publish=False)
    teacher("POST", f"/exams/{exam['id']}/publish", 409)


def test_exam_with_attempts_cannot_be_removed(teacher, student, make_exam):
    exam = make_exam(CHOICE)
    student("POST", f"/exams/{exam['id']}/start")
    teacher("POST", f"/exams/{exam['id']}/unpublish", 409)
    teacher("DELETE", f"/exams/{exam['id']}", 409)


def test_roles_and_ownership(anonymous, teacher, student, sign_up, make_exam):
    exam = make_exam(CHOICE, publish=False)
    path = f"/exams/{exam['id']}"
    other = sign_up("other", "teacher")

    anonymous("GET", "/exams", 401)
    student("POST", "/exams", 403, json=EXAM)
    student("GET", f"{path}/questions", 403)
    teacher("POST", f"{path}/start", 403)

    assert other("GET", "/exams") == []
    for method, suffix, body in (
        ("GET", "", None),
        ("PUT", "", EXAM),
        ("DELETE", "", None),
        ("POST", "/publish", None),
        ("GET", "/questions", None),
        ("POST", "/questions", CHOICE),
    ):
        other(method, path + suffix, 404, json=body)


def test_ids_are_validated(teacher):
    teacher("GET", f"/exams/{MISSING}", 404)
    teacher("GET", "/exams/not-a-uuid", 422)


def test_question_editing(teacher, make_exam):
    exam = make_exam(CHOICE, WRITTEN, publish=False)
    path = f"/exams/{exam['id']}/questions"
    first, second = teacher("GET", path)
    assert second["options"] is None

    teacher("PUT", f"{path}/{first['id']}", json=CHOICE | {"marks": 5})
    teacher("DELETE", f"{path}/{second['id']}", 204)
    third = teacher(
        "POST",
        path,
        201,
        json={
            "question_text": "Sky is blue",
            "question_type": "true_false",
            "correct_answer": "True",
            "marks": 1,
        },
    )
    assert third["options"] == ["True", "False"]
    assert [q["marks"] for q in teacher("GET", path)] == [5, 1]
    teacher("DELETE", f"{path}/{MISSING}", 404)


@pytest.mark.parametrize(
    "change",
    [
        {"correct_answer": "43"},
        {"options": ["42"]},
        {"options": ["42", "42"]},
        {"options": None},
        {"marks": 0},
        {"question_type": "poem"},
    ],
)
def test_invalid_questions_are_rejected(teacher, make_exam, change):
    exam = make_exam(publish=False)
    teacher("POST", f"/exams/{exam['id']}/questions", 422, json=CHOICE | change)


GENERATE = {
    "topic": "Multiplication",
    "num_questions": 2,
    "question_type": "multiple_choice",
    "difficulty": "easy",
    "marks": 3,
}


def test_generated_questions_are_saved(teacher, make_exam, monkeypatch):
    exam = make_exam(CHOICE, publish=False)
    path = f"/exams/{exam['id']}/questions"
    received = {}

    def generate(**kwargs):
        received.update(kwargs)
        return [
            ai.GeneratedQuestion(
                question_text=text, options=["1", "4"], correct_answer="4"
            )
            for text in ("2 x 2?", "1 x 4?")
        ]

    monkeypatch.setattr(ai, "generate_questions", generate)
    assert len(teacher("POST", f"{path}/generate", 201, json=GENERATE)) == 2

    assert received["existing"] == ["What is 6 x 7?"]
    saved = teacher("GET", path)
    assert [q["question_order"] for q in saved] == [1, 2, 3]
    assert saved[2]["marks"] == 3


def test_generation_errors_and_limits(teacher, make_exam, monkeypatch):
    exam = make_exam(publish=False)
    path = f"/exams/{exam['id']}/questions/generate"

    # No API key is configured in tests.
    teacher("POST", path, 503, json=GENERATE)
    teacher("POST", path, 422, json=GENERATE | {"num_questions": 26})

    for _ in range(rate_limit.question_generation.limit - 1):
        teacher("POST", path, 503, json=GENERATE)
    teacher("POST", path, 429, json=GENERATE)


def test_several_correct_options_are_checked(teacher, make_exam):
    exam = make_exam(publish=False)
    path = f"/exams/{exam['id']}/questions"
    saved = teacher("POST", path, 201, json=SELECT | {"correct_answer": '["4", "2"]'})
    assert saved["correct_answer"] == '["2", "4"]'  # in the order of the options
    for wrong in ("2", "[]", '["5"]', '["2", "5"]', "{}", "[2]"):
        teacher("POST", path, 422, json=SELECT | {"correct_answer": wrong})
