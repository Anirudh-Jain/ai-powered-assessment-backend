from uuid import uuid4

import pytest

from src.models import Exam
from src.services import submissions as service
from tests.conftest import CHOICE, EXAM, WRITTEN, Api
from tests.test_submissions import age, answers, start


@pytest.fixture
def recorded_exam(teacher, make_exam):
    exam = make_exam(CHOICE, WRITTEN, publish=False)
    path = f"/exams/{exam['id']}"
    teacher("PUT", path, json={**EXAM, "record_activity": True, "block_paste": True})
    return teacher("POST", f"{path}/publish")


def report(kind, amount, question_id=None, event_id=None):
    return {
        "id": event_id or str(uuid4()),
        "kind": kind,
        "amount": amount,
        "question_id": question_id,
    }


def save(student, attempt, *activity, expect=204):
    body = {"answers": [], "activity": list(activity)}
    student("PUT", f"/submissions/{attempt['id']}/answers", expect, json=body)


def seen_by(user, attempt):
    return user("GET", f"/submissions/{attempt['id']}")["activity"]


def test_creator_sees_activity_and_participant_does_not(
    db, student, teacher, recorded_exam, fake_grader
):
    assert (recorded_exam["record_activity"], recorded_exam["block_paste"]) == (
        True,
        True,
    )
    attempt = start(student, recorded_exam)
    assert (attempt["record_activity"], attempt["block_paste"]) == (True, True)
    age(db, attempt, 10)
    question = attempt["items"][1]["question_id"]
    away = str(uuid4())

    save(student, attempt, report("away", 0, question, away))
    save(student, attempt, report("away", 42, question, away))  # the end of it
    save(student, attempt, report("away", 42, question, away))  # a repeated request
    submit = {
        **answers(attempt, "42", "x"),
        "activity": [report("paste", 300, str(uuid4()))],
    }
    student("POST", f"/submissions/{attempt['id']}/submit", json=submit)

    events = seen_by(teacher, attempt)
    assert [(e["kind"], e["amount"], e["question_id"]) for e in events] == [
        ("away", 42, question),
        ("paste", 300, None),  # not a question of this exam
    ]
    assert seen_by(student, attempt) is None


def test_nothing_is_recorded_unless_the_creator_asks(student, teacher, make_exam, db):
    attempt = start(student, make_exam(CHOICE))
    save(student, attempt, report("away", 5))
    assert seen_by(teacher, attempt) is None
    db.query(Exam).update({"record_activity": True})
    db.commit()
    assert seen_by(teacher, attempt) == []


def test_activity_limits(student, teacher, recorded_exam, monkeypatch):
    monkeypatch.setattr(service, "MAX_ACTIVITY_EVENTS", 2)
    attempt = start(student, recorded_exam)
    # Nobody can be away for longer than the attempt has lasted.
    save(student, attempt, report("away", 9000), report("paste", 60))
    save(student, attempt, report("paste", 70))
    events = seen_by(teacher, attempt)
    assert len(events) == 2
    assert next(e for e in events if e["kind"] == "away")["amount"] < 60

    save(student, attempt, report("away", -1), expect=422)
    save(student, attempt, report("other", 1), expect=422)


def test_same_event_id_in_two_attempts(sign_up, teacher, recorded_exam):
    event = report("paste", 80)
    for name in ("one", "two"):
        student = sign_up(name, "student")
        attempt = start(student, recorded_exam)
        save(student, attempt, event)
        assert len(seen_by(teacher, attempt)) == 1


def test_demo_shows_activity(anonymous):
    demo = anonymous("POST", "/auth/demo", 201)
    teacher = Api(demo["teacher"]["access_token"])
    newest, second = teacher("GET", "/submissions")[:2]
    assert seen_by(teacher, newest) == []
    assert [e["kind"] for e in seen_by(teacher, second)] == ["away", "away", "paste"]


def test_full_screen_is_recorded_on_its_own(db, student, teacher, make_exam):
    exam = make_exam(CHOICE, publish=False)
    path = f"/exams/{exam['id']}"
    assert exam["full_screen"] is False
    teacher("PUT", path, json={**EXAM, "full_screen": True})
    attempt = start(student, teacher("POST", f"{path}/publish"))
    assert attempt["full_screen"] is True
    age(db, attempt, 1)

    save(
        student,
        attempt,
        report("full_screen_exit", 9000),
        report("no_full_screen", 0),
        report("away", 30),  # participants were not told about these two
        report("paste", 300),
    )
    events = {e["kind"]: e["amount"] for e in seen_by(teacher, attempt)}
    assert events.keys() == {"full_screen_exit", "no_full_screen"}
    assert 60 <= events["full_screen_exit"] < 90


def test_full_screen_events_need_the_setting(student, teacher, recorded_exam):
    attempt = start(student, recorded_exam)
    save(student, attempt, report("full_screen_exit", 5))
    assert seen_by(teacher, attempt) == []
