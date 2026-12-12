"""Throwaway demo workspaces, so visitors can try the app without registering."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from src.models import Exam, Question, Submission, SubmissionAnswer, User
from src.models.submission import GRADED

NO_PASSWORD = "!"  # not a valid bcrypt hash, so password login always fails

# (question, sample answer) pairs
_SAMPLE = [
    (
        {
            "question_type": "multiple_choice",
            "question_text": "Which HTTP status code means a resource was created?",
            "options": ["200", "201", "204", "301"],
            "correct_answer": "201",
            "marks": 2,
        },
        {"answer": "201", "marks_obtained": 2, "feedback": "Correct."},
    ),
    (
        {
            "question_type": "true_false",
            "question_text": "HTTP is a stateless protocol.",
            "options": ["True", "False"],
            "correct_answer": "True",
            "marks": 1,
        },
        {"answer": "False", "marks_obtained": 0, "feedback": "Incorrect."},
    ),
    (
        {
            "question_type": "true_false",
            "question_text": "A GET request should not change data on the server.",
            "options": ["True", "False"],
            "correct_answer": "True",
            "marks": 1,
        },
        {"answer": "True", "marks_obtained": 1, "feedback": "Correct."},
    ),
    (
        {
            "question_type": "multiple_choice",
            "question_text": "Which HTML element creates a link to another page?",
            "options": ["<a>", "<link>", "<nav>", "<url>"],
            "correct_answer": "<a>",
            "marks": 1,
        },
        {"answer": "<a>", "marks_obtained": 1, "feedback": "Correct."},
    ),
    (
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
            "answer": "Page scripts reading it",
            "marks_obtained": 2,
            "feedback": "Correct.",
        },
    ),
    (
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
        {
            "answer": "Authentication checks your identity.",
            "marks_obtained": 2,
            "feedback": (
                "You explained authentication correctly. Add that authorization "
                "decides what an authenticated user may do."
            ),
        },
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


def create_demo_workspace(db: Session) -> tuple[User, User]:
    """Create a teacher, a student and a sample exam with one graded attempt."""
    workspace_id = str(uuid4())
    teacher = _demo_user("teacher", "Demo Teacher", workspace_id)
    student = _demo_user("student", "Demo Student", workspace_id)
    classmate = _demo_user("student", "Sample Classmate", workspace_id)
    now = datetime.now(UTC)

    exam = Exam(
        title="Web Fundamentals",
        description="A short sample exam mixing automatic and AI-graded questions.",
        duration_minutes=15,
        pass_percentage=60,
        is_published=True,
        creator=teacher,
    )
    submission = Submission(
        student=classmate,
        exam=exam,
        started_at=now - timedelta(minutes=9),
        submitted_at=now,
        status=GRADED,
        final_score=sum(answer["marks_obtained"] for _, answer in _SAMPLE),
    )
    for order, (question_fields, answer_fields) in enumerate(_SAMPLE, start=1):
        question = Question(**question_fields, question_order=order)
        exam.questions.append(question)
        submission.answers.append(
            SubmissionAnswer(question=question, graded_at=now, **answer_fields)
        )
    db.add_all([teacher, student, submission])
    db.commit()
    return teacher, student
