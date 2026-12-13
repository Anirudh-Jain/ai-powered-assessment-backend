from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from src.models import Submission
from src.models.submission import GRADING
from src.services import ai, grading
from tests.conftest import CHOICE, SELECT, WRITTEN


def start(student, exam):
    return student("POST", f"/exams/{exam['id']}/start")


def answers(attempt, *values):
    items = attempt["items"]
    return {
        "answers": [
            {"question_id": item["question_id"], "answer": value}
            for item, value in zip(items, values, strict=False)
        ]
    }


def age(db, attempt, minutes):
    """Pretend the attempt was started some time ago."""
    db.execute(
        update(Submission)
        .where(Submission.id == attempt["id"])
        .values(started_at=datetime.now(UTC) - timedelta(minutes=minutes))
    )
    db.commit()


def test_take_exam_and_get_graded(student, teacher, make_exam, fake_grader):
    exam = make_exam(CHOICE, WRITTEN)
    attempt = start(student, exam)
    path = f"/submissions/{attempt['id']}"
    assert attempt["status"] == "in_progress"
    assert 1700 < attempt["seconds_remaining"] <= 1800

    submitted = student(
        "POST", f"{path}/submit", json=answers(attempt, "42", "A placeholder")
    )
    assert submitted["status"] == "grading"

    result = student("GET", path)
    assert (result["status"], result["final_score"]) == ("graded", 4.5)
    assert result["passed"] is True
    assert result["items"][0]["correct_answer"] == "42"
    assert result["items"][1]["feedback"] == "Good."

    # Only the written answer is sent to the AI provider.
    [[sent]] = fake_grader.calls
    assert (sent.participant_answer, sent.max_marks) == ("A placeholder", 3)

    [summary] = teacher("GET", "/submissions", params={"exam_id": exam["id"]})
    assert (summary["student_name"], summary["final_score"]) == ("Student", 4.5)
    [listed] = student("GET", "/exams")
    assert listed["submission_status"] == "graded"


def test_objective_exam_needs_no_ai(student, make_exam, fake_grader):
    attempt = start(student, make_exam(CHOICE, WRITTEN))
    path = f"/submissions/{attempt['id']}"
    student("POST", f"{path}/submit", json=answers(attempt, "36", "   "))

    result = student("GET", path)
    assert (result["final_score"], result["passed"]) == (0, False)
    assert result["items"][1]["feedback"] == "No answer was given."
    assert fake_grader.calls == []


def test_answer_key_is_hidden_until_graded(student, make_exam, fake_grader):
    fake_grader.error = ai.AIProviderError("quota")
    attempt = start(student, make_exam(CHOICE, WRITTEN))
    path = f"/submissions/{attempt['id']}"
    student("POST", f"{path}/submit", json=answers(attempt, "42", "x"))
    failed = student("GET", path)
    assert failed["status"] == "grading_failed"
    for view in (attempt, failed):
        for item in view["items"]:
            assert item["correct_answer"] is None
            assert item["marks_obtained"] is None


def test_one_attempt_per_student(student, make_exam, fake_grader):
    exam = make_exam(CHOICE)
    attempt = start(student, exam)
    assert start(student, exam)["id"] == attempt["id"]

    path = f"/submissions/{attempt['id']}"
    student("POST", f"{path}/submit", json=answers(attempt, "42"))
    student("POST", f"{path}/submit", 409, json=answers(attempt, "36"))
    student("PUT", f"{path}/answers", 409, json=answers(attempt, "36"))
    assert start(student, exam)["status"] == "graded"


def test_questions_are_grouped_by_marks_and_shuffled(
    student, teacher, sign_up, make_exam
):
    marks = [5, 1, 1, 5, 1, 1, 1, 1, 1, 1]
    exam = make_exam(*(CHOICE | {"marks": value} for value in marks))
    attempt = start(student, exam)
    assert [item["marks"] for item in attempt["items"]] == sorted(marks)

    def order(view):
        return [item["question_id"] for item in view["items"]]

    # Reopening the exam, or a teacher reviewing it, shows the same order.
    path = f"/submissions/{attempt['id']}"
    assert order(start(student, exam)) == order(attempt)
    assert order(student("GET", path)) == order(teacher("GET", path)) == order(attempt)

    # Five students sharing one of 80,640 possible orders is effectively impossible.
    orders = {
        tuple(order(start(sign_up(f"student-{n}", "student"), exam))) for n in range(5)
    }
    assert len(orders) > 1


def test_autosave(student, make_exam):
    attempt = start(student, make_exam(CHOICE, WRITTEN))
    path = f"/submissions/{attempt['id']}"
    student("PUT", f"{path}/answers", 204, json=answers(attempt, "36"))
    student("PUT", f"{path}/answers", 204, json=answers(attempt, "42", "draft"))
    assert [i["answer"] for i in student("GET", path)["items"]] == ["42", "draft"]


def test_answers_must_belong_to_the_exam(student, make_exam):
    attempt = start(student, make_exam(CHOICE))
    other = {"question_id": attempt["id"], "answer": "x"}
    student(
        "PUT",
        f"/submissions/{attempt['id']}/answers",
        422,
        json={"answers": [other]},
    )


def test_late_submit_counts_only_saved_answers(student, make_exam, db):
    attempt = start(student, make_exam(CHOICE, CHOICE))
    path = f"/submissions/{attempt['id']}"
    student("PUT", f"{path}/answers", 204, json=answers(attempt, "42"))
    age(db, attempt, minutes=31)

    student("POST", f"{path}/submit", json=answers(attempt, "42", "42"))
    result = student("GET", path)
    assert result["final_score"] == 2
    taken = datetime.fromisoformat(result["submitted_at"]) - datetime.fromisoformat(
        result["started_at"]
    )
    assert taken == timedelta(minutes=30)


def test_submit_within_grace_period_is_accepted(student, make_exam, db):
    attempt = start(student, make_exam(CHOICE))
    age(db, attempt, minutes=30.2)
    path = f"/submissions/{attempt['id']}"
    student("POST", f"{path}/submit", json=answers(attempt, "42"))
    assert student("GET", path)["final_score"] == 2


def test_abandoned_attempt_is_closed_when_viewed(student, teacher, make_exam, db):
    attempt = start(student, make_exam(CHOICE))
    age(db, attempt, minutes=60)
    assert teacher("GET", "/submissions")[0]["status"] == "grading"
    assert teacher("GET", "/submissions")[0]["status"] == "graded"


def test_failed_grading_can_be_retried(student, teacher, make_exam, fake_grader):
    fake_grader.error = ai.AIProviderError("quota")
    attempt = start(student, make_exam(CHOICE, WRITTEN))
    path = f"/submissions/{attempt['id']}"
    student("POST", f"{path}/submit", json=answers(attempt, "42", "x"))

    partial = teacher("GET", path)
    assert partial["status"] == "grading_failed"
    assert [i["marks_obtained"] for i in partial["items"]] == [2, None]

    fake_grader.error = None
    student("POST", f"{path}/regrade", 403)
    teacher("POST", f"{path}/regrade")
    assert teacher("GET", path)["final_score"] == 4.5
    teacher("POST", f"{path}/regrade", 409)


def test_unexpected_errors_do_not_leave_grading_stuck(
    student, teacher, make_exam, fake_grader
):
    fake_grader.error = RuntimeError("bug")
    attempt = start(student, make_exam(WRITTEN))
    path = f"/submissions/{attempt['id']}"
    student("POST", f"{path}/submit", json=answers(attempt, "x"))
    assert teacher("GET", path)["status"] == "grading_failed"


def test_teacher_can_override_marks(student, teacher, sign_up, make_exam, fake_grader):
    fake_grader.error = ai.AIProviderError("quota")
    attempt = start(student, make_exam(CHOICE, WRITTEN))
    path = f"/submissions/{attempt['id']}"
    marks = f"{path}/answers/{attempt['items'][1]['question_id']}/marks"
    teacher("PUT", marks, 409, json={"marks_obtained": 1})
    student("POST", f"{path}/submit", json=answers(attempt, "42", "x"))

    teacher("PUT", marks, 422, json={"marks_obtained": 3.5})
    student("PUT", marks, 403, json={"marks_obtained": 3})
    sign_up("other", "teacher")("PUT", marks, 404, json={"marks_obtained": 3})
    result = teacher("PUT", marks, json={"marks_obtained": 3, "feedback": "Fine"})
    assert (result["status"], result["final_score"]) == ("graded", 5)


def test_question_stats_cover_graded_submissions(
    student, teacher, sign_up, make_exam, fake_grader
):
    exam = make_exam(CHOICE, WRITTEN)
    path = f"/exams/{exam['id']}/questions/stats"
    assert teacher("GET", path) == []

    others = [sign_up(f"student-{n}", "student") for n in range(3)]
    for client, choice in zip([student, *others], ["42", "36", "36", "42"]):
        if client is others[2]:  # not fully graded, so not counted
            fake_grader.error = ai.AIProviderError("quota")
        attempt = start(client, exam)
        body = answers(attempt, choice, "x")
        client("POST", f"/submissions/{attempt['id']}/submit", json=body)

    hardest, easiest = teacher("GET", path)
    assert hardest["question_text"] == CHOICE["question_text"]
    assert hardest["average_marks"] == pytest.approx(2 / 3)
    assert (easiest["average_marks"], easiest["marks"]) == (2.5, 3)

    student("GET", path, 403)
    sign_up("other", "teacher")("GET", path, 404)


def test_submissions_are_private(student, sign_up, make_exam):
    attempt = start(student, make_exam(CHOICE))
    path = f"/submissions/{attempt['id']}"
    for role in ("student", "teacher"):
        other = sign_up(f"other-{role}", role)
        other("GET", path, 404)
        assert other("GET", "/submissions") == []
    sign_up("third", "student")("POST", f"{path}/submit", 404, json=answers(attempt))


def test_interrupted_grading_resumes(student, make_exam, fake_grader, db):
    attempt = start(student, make_exam(WRITTEN))
    path = f"/submissions/{attempt['id']}"
    student("PUT", f"{path}/answers", 204, json=answers(attempt, "x"))
    db.execute(update(Submission).values(status=GRADING))
    db.commit()

    grading._grade_interrupted()
    assert student("GET", path)["final_score"] == 2.5


def test_options_are_shuffled_per_participant(sign_up, make_exam):
    options = [f"Option {number}" for number in range(8)]
    exam = make_exam(
        {**CHOICE, "options": options, "correct_answer": options[0]},
        {
            **CHOICE,
            "options": ["One", "Two", "All of the above"],
            "correct_answer": "One",
        },
        {
            **CHOICE,
            "question_type": "true_false",
            "options": ["True", "False"],
            "correct_answer": "True",
        },
    )
    orders = set()
    for name in ("one", "two", "three"):
        student = sign_up(name, "student")
        items = start(student, exam)["items"]
        assert items == start(student, exam)["items"]  # stable when reopened
        shown = {len(item["options"]): item["options"] for item in items}
        assert sorted(shown[8]) == options
        assert shown[3] == ["One", "Two", "All of the above"]
        assert shown[2] == ["True", "False"]
        orders.add(tuple(shown[8]))
    assert len(orders) == 3


@pytest.mark.parametrize(
    ("chosen", "marks", "feedback"),
    [
        ('["4", "2"]', 3, "Correct."),
        ('["2"]', 1.5, "You selected 1 of 2 correct options and 0 wrong."),
        ('["2", "4", "1"]', 1.5, "You selected 2 of 2 correct options and 1 wrong."),
        ('["1", "2", "3", "4"]', 0, "You selected 2 of 2 correct options and 2 wrong."),
        ('["2", "2"]', 1.5, "You selected 1 of 2 correct options and 0 wrong."),
        ('["1"]', 0, "You selected 0 of 2 correct options and 1 wrong."),
        ("[]", 0, "No answer was given."),
        ("", 0, "No answer was given."),
        ("not a list", 0, "No answer was given."),
    ],
)
def test_several_correct_options(
    student, make_exam, fake_grader, chosen, marks, feedback
):
    attempt = start(student, make_exam(SELECT))
    path = f"/submissions/{attempt['id']}"
    student("POST", f"{path}/submit", json=answers(attempt, chosen))
    result = student("GET", path)
    assert result["status"] == "graded"
    [item] = result["items"]
    assert (item["marks_obtained"], item["feedback"]) == (marks, feedback)
    assert fake_grader.calls == []
