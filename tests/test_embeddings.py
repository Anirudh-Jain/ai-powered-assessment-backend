import json

import httpx2
import pytest

from src.config import settings
from src.models.source import EMBEDDING_DIMENSIONS
from src.services import embeddings
from src.services.ai import AIProviderError


@pytest.fixture
def service(monkeypatch):
    """An HTTP-level fake. Queue status codes in .failures to make calls fail."""

    class Service:
        dimensions = EMBEDDING_DIMENSIONS

        def __init__(self):
            self.failures = []
            self.requests = []

        def __call__(self, request):
            self.requests.append(request)
            if self.failures:
                return httpx2.Response(self.failures.pop(0))
            count = len(json.loads(request.content)["requests"])
            vector = {"values": [0.1] * self.dimensions}
            return httpx2.Response(200, json={"embeddings": [vector] * count})

    fake = Service()
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "test")
    monkeypatch.setattr(embeddings.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        embeddings,
        "_client",
        lambda: httpx2.Client(transport=httpx2.MockTransport(fake)),
    )
    return fake


def test_passages_are_sent_in_batches(service):
    vectors = embeddings.embed_passages("Notes", ["text"] * 101)
    assert len(vectors) == 101
    bodies = [json.loads(request.content)["requests"] for request in service.requests]
    assert [len(body) for body in bodies] == [100, 1]
    assert bodies[1] == [
        {
            "model": "models/gemini-embedding-2",
            "content": {"parts": [{"text": "title: Notes | text: text"}]},
            "embedContentConfig": {"outputDimensionality": 768},
        }
    ]


def test_passages_are_retried_when_busy(service):
    service.failures = [429, 503]
    assert len(embeddings.embed_passages("Notes", ["text"])) == 1
    service.failures = [429, 429, 429]
    with pytest.raises(AIProviderError, match="quota") as error:
        embeddings.embed_passages("Notes", ["text"])
    assert error.value.status_code == 503


def test_rejected_requests_are_not_retried(service):
    service.failures = [400, 200]
    with pytest.raises(AIProviderError, match="rejected"):
        embeddings.embed_passages("Notes", ["text"])
    assert len(service.requests) == 1


def test_queries_get_one_attempt(service):
    service.failures = [503]
    with pytest.raises(AIProviderError):
        embeddings.embed_query("topic")
    assert len(service.requests) == 1


def test_wrong_size_is_rejected(service):
    service.dimensions = 3
    with pytest.raises(AIProviderError, match="invalid reply"):
        embeddings.embed_query("topic")
