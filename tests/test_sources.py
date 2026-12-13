import io

import pytest
from docx import Document
from sqlalchemy import select

from src.config import settings
from src.db.session import get_engine
from src.models import Passage
from src.models.source import EMBEDDING_DIMENSIONS
from src.services import ai, embeddings, search, web

needs_postgres = pytest.mark.skipif(
    get_engine().dialect.name != "postgresql", reason="Search needs PostgreSQL"
)

WORDS = ["volcano", "banana", "orbit"]


def fake_vector(text: str) -> list[float]:
    """Point each known word along its own axis, so similarity is predictable."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for axis, word in enumerate(WORDS):
        vector[axis] = float(text.lower().count(word))
    vector[-1] = 0.01  # a cosine distance needs a non-zero vector
    return vector


@pytest.fixture(autouse=True)
def fake_embeddings(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "test")
    calls = []

    def embed(prompts, attempts):
        calls.append(prompts)
        return [fake_vector(prompt) for prompt in prompts]

    monkeypatch.setattr(embeddings, "_embed", embed)
    return calls


@pytest.fixture
def add_text(teacher):
    def add(
        title="Notes", text="# Intro\nVolcanoes erupt.\n# Fruit\nBananas are sweet."
    ):
        return teacher(
            "POST", "/sources/text", 201, json={"title": title, "text": text}
        )

    return add


def generate_request(**changes):
    return {
        "topic": "volcano",
        "num_questions": 1,
        "question_type": "short_answer",
        "difficulty": "easy",
        **changes,
    }


@pytest.fixture
def fake_writer(monkeypatch):
    """Replace AI question writing with one question about the first passage."""
    calls = []

    def write(**kwargs):
        calls.append(kwargs)
        fields = {"question_text": "Why?", "options": [], "correct_answer": "Because."}
        if kwargs["passages"]:
            return [ai.SourcedQuestion(**fields, passage_number=1)]
        return [ai.GeneratedQuestion(**fields)]

    monkeypatch.setattr(ai, "generate_questions", write)
    return calls


def test_text_source_lifecycle(teacher, add_text, fake_embeddings):
    source = add_text()
    assert source["kind"] == "text"
    assert source["passage_count"] == 2
    assert fake_embeddings == [
        [
            "title: Notes | text: Volcanoes erupt.",
            "title: Notes | text: Bananas are sweet.",
        ]
    ]
    assert teacher("GET", "/sources") == [source]

    detail = teacher("GET", f"/sources/{source['id']}")
    assert detail["passages"] == [
        {"location": "Intro", "text": "Volcanoes erupt."},
        {"location": "Fruit", "text": "Bananas are sweet."},
    ]

    teacher("DELETE", f"/sources/{source['id']}", 204)
    assert teacher("GET", "/sources") == []


def test_sources_are_private(teacher, student, sign_up, add_text, make_exam):
    source = add_text()
    other = sign_up("other", "teacher")
    assert other("GET", "/sources") == []
    other("GET", f"/sources/{source['id']}", 404)
    other("DELETE", f"/sources/{source['id']}", 404)
    other("POST", f"/sources/{source['id']}/refresh", 404)
    student("GET", "/sources", 403)

    exam = other("POST", "/exams", 201, json={"title": "A", "duration_minutes": 5, "pass_percentage": 50, "description": ""})  # fmt: skip
    other(
        "POST",
        f"/exams/{exam['id']}/questions/generate",
        404,
        json=generate_request(source_ids=[source["id"]]),
    )


def test_word_file_source(teacher):
    document = Document()
    document.add_heading("Volcanoes", level=1)
    document.add_paragraph("They erupt.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Etna"
    table.cell(0, 1).text = "Italy"
    file = io.BytesIO()
    document.save(file)

    source = teacher(
        "POST", "/sources/file", 201, files={"file": ("Earth.docx", file.getvalue())}
    )
    assert source["title"] == "Earth"
    [passage] = teacher("GET", f"/sources/{source['id']}")["passages"]
    assert passage == {"location": "Volcanoes", "text": "They erupt.\n\nEtna | Italy"}


@pytest.mark.parametrize(
    ("name", "content", "status"),
    [
        ("photo.png", b"\x89PNG", 422),
        ("broken.pdf", b"not a pdf", 422),
        ("broken.docx", b"not a zip", 422),
        ("empty.txt", b"  \n ", 422),
        ("long.txt", b"word " * 21_000, 422),
        ("big.txt", b"a" * (4 * 1024 * 1024 + 1), 413),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_unusable_files_are_rejected(teacher, name, content, status):
    teacher("POST", "/sources/file", status, files={"file": (name, content)})
    assert teacher("GET", "/sources") == []


def test_link_source_and_refresh(teacher, monkeypatch):
    paragraph = "<p>" + "Volcanoes erupt when pressure builds under the crust. " * 6
    page = f"<html><head><title>Lava</title></head><body><article><h1>Lava</h1>{paragraph}</p></article></body></html>"
    monkeypatch.setattr(web, "fetch", lambda url: ("text/html", page.encode()))
    source = teacher(
        "POST", "/sources/link", 201, json={"url": "https://example.com/lava"}
    )
    assert (source["title"], source["kind"]) == ("Lava", "link")
    assert source["url"] == "https://example.com/lava"

    monkeypatch.setattr(web, "fetch", lambda url: ("text/plain", b"New text."))
    refreshed = teacher("POST", f"/sources/{source['id']}/refresh")
    assert refreshed["id"] == source["id"]
    assert [passage["text"] for passage in refreshed["passages"]] == ["New text."]

    def fail(url):
        raise web.FetchError("The page could not be opened")

    monkeypatch.setattr(web, "fetch", fail)
    teacher("POST", f"/sources/{source['id']}/refresh", 422)
    kept = teacher("GET", f"/sources/{source['id']}")
    assert kept["passages"] == refreshed["passages"]


def test_only_links_can_be_refreshed(teacher, add_text):
    teacher("POST", f"/sources/{add_text()['id']}/refresh", 409)


def test_source_limit(teacher, add_text, monkeypatch):
    monkeypatch.setattr("src.api.routers.sources.MAX_SOURCES", 1)
    add_text()
    teacher("POST", "/sources/text", 409, json={"title": "More", "text": "More"})


def test_adding_needs_an_embedding_key(teacher, monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "")
    teacher("POST", "/sources/text", 503, json={"title": "A", "text": "B"})
    assert teacher("GET", "/sources") == []


def test_questions_cite_their_passage(teacher, add_text, make_exam, fake_writer):
    source = add_text()
    exam = make_exam(publish=False)
    [question] = teacher(
        "POST",
        f"/exams/{exam['id']}/questions/generate",
        201,
        json=generate_request(source_ids=[source["id"]]),
    )
    citation = {
        "title": "Notes",
        "location": "Intro",
        "url": None,
        "text": "Volcanoes erupt.",
    }
    assert question["citation"] == citation
    assert fake_writer[0]["passages"] == ["Volcanoes erupt.", "Bananas are sweet."]

    teacher("DELETE", f"/sources/{source['id']}", 204)
    [kept] = teacher("GET", f"/exams/{exam['id']}/questions")
    assert kept["citation"] == citation


def test_questions_without_sources_have_no_citation(teacher, make_exam, fake_writer):
    exam = make_exam(publish=False)
    path = f"/exams/{exam['id']}/questions/generate"
    [question] = teacher("POST", path, 201, json=generate_request())
    assert question["citation"] is None
    assert fake_writer[0]["passages"] == []


@pytest.fixture
def long_source(add_text):
    """One section each for the words, then filler that matches nothing."""
    sections = [f"# {word}\nFacts on the {word} here." for word in WORDS]
    filler = [f"# Filler {n}\nNothing of interest, part {n}." for n in range(12)]
    return add_text("Mixed", "\n".join([*filler[:6], *sections, *filler[6:]]))


@needs_postgres
def test_search_puts_the_best_match_first(db, long_source):
    found = search.find_passages(db, [long_source["id"]], "banana")
    assert len(found) == search.RESULTS
    assert found[0].location == "banana"


@needs_postgres
def test_search_falls_back_to_keywords(db, long_source, monkeypatch):
    def fail(*args, **kwargs):
        raise ai.AIProviderError("down")

    monkeypatch.setattr(embeddings, "_embed", fail)
    found = search.find_passages(db, [long_source["id"]], "facts about an orbit")
    assert found[0].location == "orbit"
    assert {passage.location for passage in found} == set(WORDS)
    assert search.find_passages(db, [long_source["id"]], "zzz & (") == []


@needs_postgres
def test_search_stays_inside_the_chosen_sources(db, add_text, long_source):
    other = add_text("Other", "Banana banana banana.")
    ids = set(db.scalars(select(Passage.id).where(Passage.source_id == other["id"])))
    found = search.find_passages(db, [long_source["id"]], "banana")
    assert not ids & {passage.id for passage in found}


def test_fuse_prefers_agreement():
    assert search.fuse(["a", "b", "c"], ["b", "d"])[0] == "b"
    assert search.fuse([], ["x", "y"]) == ["x", "y"]
