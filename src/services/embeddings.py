"""Text embeddings from the Gemini API.

This uses Gemini's own endpoint because its OpenAI-compatible one does not document
batches or the number of dimensions.
"""

import logging
import time

import httpx2

from src.config import settings
from src.models.source import EMBEDDING_DIMENSIONS
from src.services.ai import AIProviderError

logger = logging.getLogger(__name__)

API_URL = "https://generativelanguage.googleapis.com/v1beta/models"
BATCH_SIZE = 100


def is_enabled() -> bool:
    return bool(settings.EMBEDDING_API_KEY)


def embed_passages(title: str, texts: list[str]) -> list[list[float]]:
    prompts = [f"title: {title} | text: {text}" for text in texts]
    vectors: list[list[float]] = []
    for start in range(0, len(prompts), BATCH_SIZE):
        vectors += _embed(prompts[start : start + BATCH_SIZE], attempts=3)
    return vectors


def embed_query(text: str) -> list[float]:
    # One attempt, because search still works on keywords without it.
    return _embed([f"task: search result | query: {text}"], attempts=1)[0]


def _embed(prompts: list[str], attempts: int) -> list[list[float]]:
    if not is_enabled():
        raise AIProviderError("Set EMBEDDING_API_KEY to enable embeddings", 503)
    model = f"models/{settings.EMBEDDING_MODEL}"
    response = _post(
        {
            "requests": [
                {
                    "model": model,
                    "content": {"parts": [{"text": prompt}]},
                    "embedContentConfig": {
                        "outputDimensionality": EMBEDDING_DIMENSIONS
                    },
                }
                for prompt in prompts
            ]
        },
        attempts,
    )
    try:
        vectors = [item["values"] for item in response.json()["embeddings"]]
    except (ValueError, KeyError, TypeError) as exc:
        raise AIProviderError("The embedding service sent an invalid reply") from exc
    if [len(vector) for vector in vectors] != [EMBEDDING_DIMENSIONS] * len(prompts):
        raise AIProviderError("The embedding service sent an invalid reply")
    return vectors


def _post(payload: dict, attempts: int) -> httpx2.Response:
    url = f"{API_URL}/{settings.EMBEDDING_MODEL}:batchEmbedContents"
    with _client() as client:
        for attempt in range(1, attempts + 1):
            try:
                response = client.post(url, json=payload)
            except httpx2.HTTPError as exc:
                if attempt == attempts:
                    raise AIProviderError(
                        "Could not reach the embedding service"
                    ) from exc
            else:
                if response.status_code == 200:
                    return response
                logger.warning(
                    "Embedding service returned HTTP %s", response.status_code
                )
                if response.status_code != 429 and response.status_code < 500:
                    raise AIProviderError("The embedding service rejected the request")
            if attempt < attempts:
                time.sleep(2 * attempt)
    raise AIProviderError(
        "The embedding service is busy or its free quota is used up; try again later",
        503,
    )


def _client() -> httpx2.Client:
    return httpx2.Client(
        timeout=30, headers={"x-goog-api-key": settings.EMBEDDING_API_KEY}
    )
