"""Throwaway demo workspaces, so visitors can try the app without registering."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from src.models import (
    ActivityEvent,
    Exam,
    Passage,
    Question,
    Source,
    Submission,
    SubmissionAnswer,
    User,
)
from src.models.submission import AWAY, GRADED, PASTE
from src.schemas.questions import dump_selection
from src.services.grading import grade_without_ai

_ESCAPE = "Escaping user text before showing it"
_CSP = "A Content-Security-Policy header"

NO_PASSWORD = "!"  # not a valid bcrypt hash, so password login always fails

_QUESTIONS = [
    {
        "question_type": "multiple_choice",
        "question_text": "Which HTTP status code means a resource was created?",
        "options": ["200", "201", "204", "301"],
        "correct_answer": "201",
        "marks": 2,
    },
    {
        "question_type": "true_false",
        "question_text": "HTTP is a stateless protocol.",
        "options": ["True", "False"],
        "correct_answer": "True",
        "marks": 1,
    },
    {
        "question_type": "true_false",
        "question_text": "A GET request should not change data on the server.",
        "options": ["True", "False"],
        "correct_answer": "True",
        "marks": 1,
    },
    {
        "question_type": "multiple_choice",
        "question_text": "Which HTML element creates a link to another page?",
        "options": ["<a>", "<link>", "<nav>", "<url>"],
        "correct_answer": "<a>",
        "marks": 1,
    },
    {
        "question_type": "multiple_choice",
        "question_text": "What does an httpOnly cookie prevent?",
        "options": [
            "Page scripts reading it",
            "The server reading it",
            "It being sent over HTTPS",
            "It expiring",
        ],
        "correct_answer": "Page scripts reading it",
        "marks": 2,
    },
    {
        "question_type": "multiple_select",
        "question_text": "Which of these help prevent cross-site scripting?",
        "options": [_ESCAPE, "Longer passwords", _CSP, "A faster server"],
        "correct_answer": dump_selection([_ESCAPE, _CSP]),
        "marks": 2,
    },
    {
        "question_type": "short_answer",
        "question_text": (
            "What is the difference between authentication and authorization?"
        ),
        "correct_answer": (
            "Authentication verifies who a user is; authorization decides what "
            "that user is allowed to do."
        ),
        "marks": 4,
    },
]

# Written answers as (answer, marks, feedback).
_FULL = (
    "Authentication proves who you are. Authorization decides what you can access.",
    4,
    "Both terms are explained correctly and clearly distinguished.",
)
_PARTIAL = (
    "Authentication checks your identity.",
    2,
    (
        "You explained authentication correctly. Add that authorization decides what "
        "an authenticated user may do."
    ),
)
_WEAK = (
    "They are both about logging in.",
    0,
    (
        "This does not separate the two. Authentication confirms identity, while "
        "authorization controls what a user may do."
    ),
)

# (name, answers to the choice questions in order, written answer), newest first
_OTHER_PARTICIPANTS = [
    ("Sample Participant", ["201", "False", "True", "<a>", "Page scripts reading it", [_ESCAPE]], _PARTIAL),
    ("Sample Participant 2", ["201", "True", "True", "<a>", "Page scripts reading it", [_ESCAPE, _CSP]], _FULL),
    ("Sample Participant 3", ["200", "True", "True", "<a>", "It expiring", [_CSP, "Longer passwords"]], _PARTIAL),
    ("Sample Participant 4", ["201", "True", "True", "<a>", "The server reading it", [_ESCAPE, _CSP]], _FULL),
    ("Sample Participant 5", ["200", "False", "True", "<link>", "Page scripts reading it", ["Longer passwords"]], _WEAK),
    ("Sample Participant 6", ["200", "True", "True", "<a>", "It being sent over HTTPS", [_ESCAPE]], _FULL),
]  # fmt: skip

# The second sample attempt, as (kind, amount, question, minutes before submitting).
_ACTIVITY = [(AWAY, 14, 4, 6), (AWAY, 48, 7, 3), (PASTE, len(_FULL[0]), 7, 2)]


# Saved without embeddings, so a demo costs no AI quota: every passage fits in one
# request, which means search has nothing to choose between.
_SAMPLE_SOURCE = [
    (
        "Passwords",
        (
            "Store passwords only as salted hashes made with a slow algorithm such as "
            "bcrypt or Argon2. The salt is a random value kept beside each hash, so two "
            "people with the same password still get different hashes. A slow algorithm "
            "makes guessing expensive for an attacker who steals the database."
        ),
    ),
    (
        "Sessions and cookies",
        (
            "Keep the session token in a cookie marked httpOnly, so page scripts cannot "
            "read it, and Secure, so it is only sent over HTTPS. SameSite=Lax stops "
            "other sites from sending the cookie with form posts, which blocks most "
            "cross-site request forgery. Give sessions an end time and cancel them when "
            "a person logs out."
        ),
    ),
    (
        "Cross-site scripting",
        (
            "Cross-site scripting happens when text from a user is added to a page as "
            "code. Escape text when it is displayed, not when it is saved, because the "
            "right escaping depends on where it appears. A Content-Security-Policy "
            "header is a second layer that limits which scripts may run."
        ),
    ),
    (
        "SQL injection",
        (
            "Never build a query by joining strings with user input. Parameterised "
            "queries send the command and the values separately, so the database cannot "
            "mistake a value for a command. Give the application's database account only "
            "the permissions it needs, to limit the damage of a mistake."
        ),
    ),
    (
        "Access control",
        (
            "Check permissions on the server for every request. Hiding a button is not "
            "protection, because anyone can call the API directly. Confirm both that the "
            "person is signed in and that the record belongs to them. Answer with 404 "
            "instead of 403 when even the existence of a record should stay private."
        ),
    ),
]


def _demo_user(role: str, name: str, workspace_id: str) -> User:
    return User(
        email=f"demo-{uuid4().hex[:12]}@example.com",
        password_hash=NO_PASSWORD,
        full_name=name,
        role=role,
        workspace_id=workspace_id,
    )


def _graded_answers(
    questions: list[Question],
    choices: list[str | list[str]],
    written: tuple[str, int, str],
) -> list[SubmissionAnswer]:
    *choice_questions, written_question = questions
    answers = []
    for question, choice in zip(choice_questions, choices, strict=True):
        text = choice if isinstance(choice, str) else dump_selection(choice)
        answer = SubmissionAnswer(question=question, answer=text)
        grade_without_ai(answer)
        answers.append(answer)
    answer, marks, feedback = written
    answers.append(
        SubmissionAnswer(
            question=written_question,
            answer=answer,
            marks_obtained=marks,
            feedback=feedback,
        )
    )
    return answers


def create_demo_workspace(db: Session) -> tuple[User, User]:
    """Create a teacher, a student and a sample exam a small class has taken."""
    workspace_id = str(uuid4())
    teacher = _demo_user("teacher", "Demo Creator", workspace_id)
    student = _demo_user("student", "Demo Participant", workspace_id)
    now = datetime.now(UTC)

    questions = [
        Question(**fields, question_order=order)
        for order, fields in enumerate(_QUESTIONS, start=1)
    ]
    exam = Exam(
        title="Web Fundamentals",
        description="A short sample assessment mixing automatic and AI-scored questions.",
        duration_minutes=15,
        pass_percentage=60,
        is_published=True,
        record_activity=True,
        creator=teacher,
        questions=questions,
    )
    db.add_all([teacher, student, exam])
    db.flush()  # gives the teacher an id
    db.add(
        Source(
            owner_id=teacher.id,
            title="Web Security Basics",
            kind="text",
            passages=[
                Passage(position=position, location=heading, text=text)
                for position, (heading, text) in enumerate(_SAMPLE_SOURCE, start=1)
            ],
        )
    )
    for index, (name, choices, written) in enumerate(_OTHER_PARTICIPANTS):
        submitted_at = now - timedelta(minutes=20 * index)
        answers = _graded_answers(questions, choices, written)
        for answer in answers:
            answer.graded_at = submitted_at
        activity = [
            ActivityEvent(
                id=str(uuid4()),
                kind=kind,
                amount=amount,
                question_id=questions[order - 1].id,
                recorded_at=submitted_at - timedelta(minutes=minutes),
            )
            for kind, amount, order, minutes in (_ACTIVITY if index == 1 else [])
        ]
        db.add(
            Submission(
                student=_demo_user("student", name, workspace_id),
                exam=exam,
                started_at=submitted_at - timedelta(minutes=9),
                submitted_at=submitted_at,
                status=GRADED,
                final_score=sum(answer.marks_obtained for answer in answers),
                answers=answers,
                activity=activity,
            )
        )
    db.commit()
    return teacher, student
