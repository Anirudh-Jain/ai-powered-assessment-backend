"""Throwaway demo workspaces, so visitors can try the app without registering."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from src.models import Exam, Question, Submission, SubmissionAnswer, User
from src.models.submission import GRADED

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
    ("Sample Participant", ["201", "False", "True", "<a>", "Page scripts reading it"], _PARTIAL),
    ("Sample Participant 2", ["201", "True", "True", "<a>", "Page scripts reading it"], _FULL),
    ("Sample Participant 3", ["200", "True", "True", "<a>", "It expiring"], _PARTIAL),
    ("Sample Participant 4", ["201", "True", "True", "<a>", "The server reading it"], _FULL),
    ("Sample Participant 5", ["200", "False", "True", "<link>", "Page scripts reading it"], _WEAK),
    ("Sample Participant 6", ["200", "True", "True", "<a>", "It being sent over HTTPS"], _FULL),
]  # fmt: skip


def _demo_user(role: str, name: str, workspace_id: str) -> User:
    return User(
        email=f"demo-{uuid4().hex[:12]}@example.com",
        password_hash=NO_PASSWORD,
        full_name=name,
        role=role,
        workspace_id=workspace_id,
    )


def _graded_answers(
    questions: list[Question], choices: list[str], written: tuple[str, int, str]
) -> list[SubmissionAnswer]:
    *choice_questions, written_question = questions
    answers = []
    for question, choice in zip(choice_questions, choices, strict=True):
        correct = choice == question.correct_answer
        answers.append(
            SubmissionAnswer(
                question=question,
                answer=choice,
                marks_obtained=question.marks if correct else 0,
                feedback="Correct." if correct else "Incorrect.",
            )
        )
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
        creator=teacher,
        questions=questions,
    )
    db.add_all([teacher, student, exam])
    for index, (name, choices, written) in enumerate(_OTHER_PARTICIPANTS):
        submitted_at = now - timedelta(minutes=20 * index)
        answers = _graded_answers(questions, choices, written)
        for answer in answers:
            answer.graded_at = submitted_at
        db.add(
            Submission(
                student=_demo_user("student", name, workspace_id),
                exam=exam,
                started_at=submitted_at - timedelta(minutes=9),
                submitted_at=submitted_at,
                status=GRADED,
                final_score=sum(answer.marks_obtained for answer in answers),
                answers=answers,
            )
        )
    db.commit()
    return teacher, student
