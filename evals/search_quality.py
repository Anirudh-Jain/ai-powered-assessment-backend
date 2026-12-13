"""Measures how often search finds the right passage for a question.

    uv run python -m evals.search_quality

Needs a migrated PostgreSQL in DATABASE_URL; nothing is saved there. Without
EMBEDDING_API_KEY only keyword search is measured.
"""

from uuid import uuid4

from src.db.session import get_session_factory
from src.models import Passage, Source, User
from src.services import embeddings, search

TOP = 3

# (passage, topic). Topics avoid the passage's own words, which is the hard case.
CASES = [
    ("The fire assembly point is the car park behind Building C.", "where to gather after an evacuation"),
    ("Lift with your knees bent and your back straight, keeping the load close.", "moving heavy boxes safely"),
    ("Report a near miss within 24 hours, even when nobody was hurt.", "telling someone about a close call"),
    ("Ear protection is required above 85 decibels.", "noise limits"),
    ("Spilled acid is neutralised with sodium bicarbonate before mopping.", "cleaning up chemicals"),
    ("Forklift drivers renew their licence every three years.", "certification for operating vehicles"),
    ("Employees accrue two days of paid leave each month.", "holiday allowance"),
    ("Unused leave of up to five days moves into the next year.", "carrying over vacation"),
    ("A doctor's note is needed for sick leave longer than three days.", "proof of illness"),
    ("Expenses are repaid within ten working days of approval.", "getting money back for travel"),
    ("Meals are covered up to 40 euros per day on business trips.", "food budget while travelling"),
    ("Remote work is allowed up to three days a week.", "working from home policy"),
    ("Passwords must have at least 14 characters and are never shared.", "account login rules"),
    ("Lock your screen whenever you leave your desk.", "stepping away from the computer"),
    ("Suspicious emails go to the security team; do not open attachments.", "phishing"),
    ("Customer records are deleted two years after the last purchase.", "data retention"),
    ("Backups run nightly and are tested on the first Monday of each month.", "recovering lost files"),
    ("Visitors sign in at reception and wear a badge at all times.", "guests in the office"),
    ("Refunds over 500 euros need a manager's approval.", "large repayments to customers"),
    ("Complaints receive a first reply within one business day.", "how fast to answer unhappy clients"),
    ("New staff complete onboarding training in their first two weeks.", "what happens when someone joins"),
    ("Performance reviews take place every June and December.", "when feedback is given to staff"),
    ("Overtime is paid at one and a half times the hourly rate.", "extra hours pay"),
    ("The notice period after probation is one month for both sides.", "quitting the job"),
]  # fmt: skip


def main() -> None:
    passages = [passage for passage, _ in CASES]
    topics = [topic for _, topic in CASES]
    with_meaning = embeddings.is_enabled()
    vectors = [None] * len(CASES)
    if with_meaning:
        vectors = embeddings.embed_passages("Staff handbook", passages)

    hits = {"keywords": 0, "meaning": 0, "both": 0}
    with get_session_factory()() as db:
        owner = User(
            id=str(uuid4()),
            email=f"eval-{uuid4().hex}@example.com",
            password_hash="!",
            full_name="Eval",
            role="teacher",
        )
        db.add(owner)
        db.flush()
        rows = [
            Passage(position=position, text=text, embedding=vector)
            for position, (text, vector) in enumerate(
                zip(passages, vectors, strict=True), start=1
            )
        ]
        source = Source(
            owner_id=owner.id, title="Staff handbook", kind="text", passages=rows
        )
        db.add(source)
        db.flush()

        for row, topic in zip(rows, topics, strict=True):
            vector = embeddings.embed_query(topic) if with_meaning else None
            by_keywords = search.by_keywords(db, [source.id], topic)
            by_meaning = search.by_meaning(db, [source.id], vector)
            both = search.fuse(by_meaning, by_keywords)
            hits["keywords"] += row.id in by_keywords[:TOP]
            hits["meaning"] += row.id in by_meaning[:TOP]
            hits["both"] += row.id in both[:TOP]
        db.rollback()

    print(f"Right passage in the top {TOP}, out of {len(CASES)} topics:")
    for name, count in hits.items():
        if name == "keywords" or with_meaning:
            print(f"  {name:<9} {count:>3}  ({count / len(CASES):.0%})")


if __name__ == "__main__":
    main()
