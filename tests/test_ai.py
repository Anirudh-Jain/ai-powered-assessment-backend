import json

import httpx2
import openai
import pytest

from src.config import settings
from src.services import ai


class FakeProvider:
    """An HTTP-level fake, so the real SDK builds and parses every request."""

    def __init__(self):
        self.replies = []
        self.requests = []

    def __call__(self, request):
        self.requests.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, int):
            return httpx2.Response(reply, json={"error": {"message": "no"}})
        return httpx2.Response(
            200,
            json={
                "id": "1",
                "object": "chat.completion",
                "created": 1,
                "model": "m",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": reply
                            if isinstance(reply, str)
                            else json.dumps(reply),
                        },
                    }
                ],
            },
        )


@pytest.fixture
def provider(monkeypatch):
    fake = FakeProvider()
    client = openai.OpenAI(
        api_key="test",
        base_url="https://ai.test/v1",
        http_client=httpx2.Client(transport=httpx2.MockTransport(fake)),
    )
    # Keeps retries out of these tests; the SDK owns that behaviour.
    monkeypatch.setattr(client, "with_options", lambda **_: client)
    client.max_retries = 0
    monkeypatch.setattr(ai, "get_client", lambda: client)
    return fake


def question(text, options=("4", "5"), answer="4"):
    return {
        "question_text": text,
        "options": list(options),
        "correct_answer": answer,
    }


def generate(count=1, question_type="multiple_choice", **kwargs):
    return ai.generate_questions(
        topic="sums",
        count=count,
        question_type=question_type,
        difficulty="easy",
        **kwargs,
    )


def test_generation_uses_strict_schema(provider):
    provider.replies = [{"questions": [question("2+2?", answer=" 4 ")]}]
    [result] = generate()
    assert result.correct_answer == "4"

    [request] = provider.requests
    assert request["model"] == settings.AI_MODEL
    schema = request["response_format"]["json_schema"]
    assert schema["strict"] is True
    for part in (schema["schema"], *schema["schema"]["$defs"].values()):
        assert part["additionalProperties"] is False
        assert set(part["required"]) == set(part["properties"])


def test_unusable_questions_are_replaced(provider):
    provider.replies = [
        {
            "questions": [
                question("2+2?"),
                question("2+2?"),
                question("Wrong key", answer="9"),
                question("Same options", options=("4", "4")),
                question("Already in exam"),
            ]
        },
        {"questions": [question("3+1?")]},
    ]
    result = generate(2, existing=["already in exam"])
    assert [q.question_text for q in result] == ["2+2?", "3+1?"]


def test_large_requests_are_batched(provider):
    provider.replies = [
        {"questions": [question(f"{batch}-{i}") for i in range(size)]}
        for batch, size in enumerate((10, 10, 5))
    ]
    assert len(generate(25)) == 25
    assert len(provider.requests) == 3


def test_partial_results_survive_a_later_failure(provider):
    provider.replies = [{"questions": [question("2+2?")]}, 429]
    assert len(generate(2)) == 1


def test_true_false_is_normalised(provider):
    provider.replies = [{"questions": [question("Sky is blue", (), "true")]}]
    [result] = generate(question_type="true_false")
    assert (result.options, result.correct_answer) == (["True", "False"], "True")


def test_falls_back_to_json_mode(provider):
    provider.replies = [400, {"questions": [question("2+2?")]}]
    assert len(generate()) == 1
    fallback = provider.requests[1]
    assert fallback["response_format"] == {"type": "json_object"}
    assert "correct_answer" in fallback["messages"][0]["content"]


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        (401, 502),
        (404, 502),
        (429, 503),
        (500, 503),
        (httpx2.ReadTimeout("slow"), 504),
        (httpx2.ConnectError("down"), 502),
        ("not json", 502),
        ("", 502),
        ({"questions": []}, 502),
    ],
)
def test_provider_failures(provider, reply, status):
    provider.replies = [reply, reply]
    with pytest.raises(ai.AIProviderError) as error:
        generate()
    assert error.value.status_code == status


def test_missing_api_key():
    ai.get_client.cache_clear()
    with pytest.raises(ai.AIProviderError, match="AI_API_KEY"):
        generate()


def answer(text="x", max_marks=3):
    return ai.AnswerToGrade(
        question_text="Q",
        question_type="essay",
        reference_answer="R",
        max_marks=max_marks,
        participant_answer=text,
    )


def grade(number, marks):
    return {"answer_number": number, "marks": marks, "feedback": "ok"}


def test_grades_are_matched_by_number_and_clamped(provider):
    provider.replies = [{"grades": [grade(3, -1), grade(1, 99), grade(2, 1.5)]}]
    result = ai.grade_answers([answer(), answer(), answer()])
    assert [marks for marks, _ in result] == [3, 1.5, 0]


def test_incomplete_grading_is_an_error(provider):
    provider.replies = [{"grades": [grade(1, 1)]}]
    with pytest.raises(ai.AIProviderError, match="every answer"):
        ai.grade_answers([answer(), answer()])


def test_answers_are_batched_by_size():
    long = answer("x" * 7000)
    assert ai.batch_answers([]) == []
    assert ai.batch_answers([answer(), answer()]) == [[0, 1]]
    assert ai.batch_answers([long, long, answer()]) == [[0], [1, 2]]


def test_generation_from_passages(provider):
    def sourced(text, passage_number):
        return {**question(text), "passage_number": passage_number}

    provider.replies = [
        {"questions": [sourced("A?", 2), sourced("B?", 3), sourced("C?", 0)]},
        {"questions": []},
    ]
    [result] = generate(count=3, passages=["First.", "Second."])
    assert (result.question_text, result.passage_number) == ("A?", 2)

    system, user = (message["content"] for message in provider.requests[0]["messages"])
    assert "only on the numbered passages" in system
    assert json.loads(user)["passages"] == [
        {"passage_number": 1, "text": "First."},
        {"passage_number": 2, "text": "Second."},
    ]


def test_uncovered_topic_is_reported(provider):
    provider.replies = [{"questions": []}]
    with pytest.raises(ai.AIProviderError, match="do not cover") as error:
        generate(passages=["Unrelated."])
    assert error.value.status_code == 422


def test_several_correct_options(provider):
    options = ("1", "Two", "3", "4")
    provider.replies = [
        {
            "questions": [
                question("Good", options, "4\n two "),
                question("One correct", options, "Two"),
                question("All correct", options, "1\nTwo\n3\n4"),
                question("Unknown", options, "Two\n9"),
            ]
        },
        {"questions": []},
    ]
    [result] = generate(4, question_type="multiple_select")
    assert result.correct_answer == '["Two", "4"]'
